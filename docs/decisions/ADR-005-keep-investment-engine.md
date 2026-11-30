# ADR-005：保留现有回测引擎，财富域与投资域并行不互相依赖

- 状态：已接受（V1.0 设计基线）
- 日期：2026-11-30
- 相关：[代码盘点](../architecture/CODEBASE_ASSESSMENT.md)、[系统架构](../architecture/SYSTEM_ARCHITECTURE.md)、[模块边界](../architecture/MODULE_BOUNDARIES.md)

## 背景

现有 vlab 是一台回测机，已经积累了这些资产：

- 纯标准库的 Python 回测引擎（`engine.py`）+ 浏览器 JavaScript 双引擎（`sandbox.js`）。
- **286 个回归测试**、**6376 项前后端对拍断言**。
- 前视护栏（`guard.py`）、参数扫描与 walk-forward 验证（`validate.py`）。
- 行情获取与缓存（`datasource.py`）、代理拼接与验收（`proxy.py`）。
- 房产测算（`property.py`）、数据质量披露（`report.py`）、可交互面板（`web/index.html`）。

V1.0 要加的是财富账本。两条路的形状根本不同（盘点 §5 列了 14 条冲突），
最自然的诱惑就是"把回测引擎改造成通用财富引擎"。**这条路要明确否决。**

## 决策

1. **现有回测引擎原样保留**，继续对外发布、继续被测试钉住。
2. 财富域**不改造** `engine.py`/`metrics.py`/`strategies.py`/`validate.py`/`windows.py`/`guard.py`/`momentum.py`。
3. 两条线**互不依赖**：
   - 投资线不得 import 财富域的任何东西（尤其 UI / Web 接口）。
   - 财富域不得 import 投资线的策略与验证模块。
   - 唯一共享的是 `core/`（Money / 日期 / 溯源 / 错误）。
4. **不搬 `src/` 目录**（见盘点 §7 的三个重组卡口）。
   新代码就地新增在 `src/vlab/core|domains|engines|application|infrastructure|interfaces`，
   老模块留在 `src/vlab/` 顶层。目录搬家推迟到 V1.0 稳定后单独做。
5. 现有 CLI 子命令与 4 个 API 端点行为**不变**；新增走 `/api/v1`。
6. 现有站点（`docs/`）继续发布；财富页面作为**新页面**加入，不改现有面板语义。

## 理由

- **回测引擎已经是对的**。它的设计目标（策略 × 权重 × 行情 → 净值曲线）与账本的目标（人 × 持仓 × 估值 → 资产负债表）
  不是同一类问题。把前者改成后者，会同时破坏它的清晰性和它的测试基础。
- **对拍是稀缺资产**。6376 项断言保证 Python 与 JS 两个引擎结论一致。
  改引擎 = 重写对拍 = 在最忙的阶段引入最大风险。
- **用户已经在用**。现有站点、投放稿、README 都在讲回测结论。V1.0 不应该让这些停下来等财富功能。
- **两条线共享的东西真的很少**。行情管道（provider 函数）、清洗规则、前视纪律 —— 三样，
  都能以"复制规则、不共享实现"的方式处理，不制造耦合。

## 允许的复用与禁止的复用

| 允许 | 禁止 |
|---|---|
| `datasource.py` 的 provider 函数**搬到** `infrastructure/market_data/providers/`（原样搬，不改逻辑） | 财富域调用 `engine.backtest()` 来算净资产 |
| `engine._sanitize_rows` 的**规则**（非正价格 / ±65% 跳变）在财富域重新实现为"打标"语义 | 财富域直接 import `engine` 的清洗函数（会继承"删前缀"的动作） |
| `proxy.py` 的**阈值纪律**（漂移/接缝/重叠三道门）与"诚实披露缺口"范式 | 把 `proxy.py` 的 stitch 机器搬进财富域（个人持仓不存在"上市前"问题） |
| `report.py` 的 pass/warn/fail 三态与"数字现算"纪律 | 财富域 import `report.py` 的投资结论生成逻辑 |
| `guard.py` 的纪律（Actual 视图 = 只用当时可得的数据） | 投资线 import 财富域的任何模块 |
| `property.py` 的等额本息公式作为负债模型的**公式来源** | 财富域直接复用 `property.py` 的投影结构（那是投影，不是账本） |
| `metrics.py` 的 cagr / maxdd **口径**作为参考 | 财富域复用 `metrics.sharpe/sortino/calmar`（风险调整收益不是财富指标） |

**"复制规则，不共享实现"** 是这里的统一处理方式：规则相同、动作不同（丢弃 vs 打标）时，
复制一份并各自演进，比抽公共基类更安全 —— 公共基类会把两边的语义绑在一起。

## 后果

### 正面

- 现有资产零损失，回测线继续独立演进与发布。
- 财富域可以用最合适的工具（Decimal、关系模型、事件溯源式的交易流水）。
- 两个域的测试互不干扰，回归定位更快。

### 负面

- **两套"金额"语义并存**（float vs Decimal）→ 必须有清晰的边界规则：
  **回测输出只能进入报告/图表，不能进入账本。**
- **两套数据获取路径短期并存**（JSON 缓存 vs `market_quotes` 表）→ Phase 4 收口，
  迁移期旧 JSON 只读。
- **代码总量增加** → 靠目录分层和依赖方向守，不靠"少写点"。
- **"两处同名概念"的风险**（例如 `holding` 在两边的含义不同）→ 文档里明确写死边界，
  见 [`MODULE_BOUNDARIES.md`](../architecture/MODULE_BOUNDARIES.md) §5。

## 必测项

- 静态检查：`src/vlab/` 的投资模块不 import 财富域包；财富域不 import `engine`/`metrics`/`strategies`/`validate`。
- 现有 286 个测试在每个 Phase 结束时**数量只增不减**，且全绿。
- 现有 6376 项对拍断言在每个 Phase 结束时仍全绿。
- 现有 CLI 子命令与 API 端点的行为不变（对拍式回归）。
