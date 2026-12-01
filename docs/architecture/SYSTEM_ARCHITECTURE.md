# vlab V1.0 系统架构

> 状态：Phase 0 设计基线。实现顺序见 [`MIGRATION_PLAN.md`](MIGRATION_PLAN.md)。
> 现状盘点见 [`CODEBASE_ASSESSMENT.md`](CODEBASE_ASSESSMENT.md)。

## 1. 架构风格

**模块化单体（Modular Monolith）+ 领域驱动分层 + 本地优先。**

理由（对照真实约束，不是套话）：

- 现有项目**零第三方依赖**，CI 里有一条"零依赖校验"job（`ci.yml` 的 `package` job）。
  引入框架会直接冲掉这条已经存在多年的工程承诺。
  > **2026-12-01 更新（Phase 6）**：这条承诺被**收窄但没有撕毁** ——
  > 现在的边界是「**Python 侧零第三方运行时依赖**」（CI `package` job 仍然守着），
  > 前端改用 React（只在构建期需要 Node，运行时不需要），见
  > [ADR-008](../decisions/ADR-008-react-frontend.md) 与 ADR-001 决策 4 的修订。
  > 也就是说：**用户装完包、跑起来，全程不需要装任何第三方东西** ——
  > 被冲掉的是"整个仓库零依赖"这个说法，不是"用户零负担"这件事。
- 目标是**个人自用的单机应用**，不需要分布式。
- 现有回测引擎是纯函数式的 Python 模块，`web/server.py` 只有 248 行 —— 现有代码本来就是分层的，
  只是**财富域还不存在**。

## 2. 五层与依赖方向

```
┌──────────────────────────────────────────────────────────┐
│ 表现层 Presentation                                        │
│  interfaces/web（server.py + 静态前端）  interfaces/cli   │
│  — 只做协议转换与渲染，不含业务计算，不直连 SQL            │
└───────────────┬──────────────────────────────────────────┘
                │ 调用 Application Service
┌───────────────▼──────────────────────────────────────────┐
│ 应用层 Application                                          │
│  application/wealth  application/assets  application/liab │
│  application/imports application/analytics                │
│  — 编排领域操作、事务边界、审计、导入流程                  │
└───────────────┬──────────────────────────────────────────┘
                │ 只依赖领域接口（ports）
┌───────────────▼──────────────────────────────────────────┐
│ 领域层 Domain（纯 Python，无 IO）                          │
│  core/(money currency dates errors provenance)            │
│  domains/(wealth accounts assets transactions             │
│           liabilities valuation cashflow)                  │
│  engines/(wealth 计算引擎：确定性、纯函数)                  │
│  — 不 import sqlite、不 import http、不读网络              │
└───────────────┬──────────────────────────────────────────┘
                │ 实现领域定义的接口
┌───────────────▼──────────────────────────────────────────┐
│ 基础设施层 Infrastructure                                    │
│  infrastructure/database/(connection migrations repos)     │
│  infrastructure/market_data/(providers registry cache)    │
│  infrastructure/importers/  infrastructure/backup/         │
│  — 提供 sqlite3、行情供应商、文件系统                    │
└──────────────────────────────────────────────────────────┘

        投资研究子系统（现有资产，独立保留）
        investment/ ← engine.py metrics.py strategies.py
                      validate.py windows.py guard.py momentum.py
        互不依赖：investment 不依赖 wealth 的任何东西
```

**六条禁止**（与 [`MODULE_BOUNDARIES.md`](MODULE_BOUNDARIES.md) 一一对应）：

1. Domain 不得 `import sqlite3`。
2. Domain 不得发起网络请求。
3. 计算引擎不得直接访问数据库。
4. Web 路由不得直接执行 SQL。
5. 前端不得直接访问外部行情供应商（只能通过本地 API）。
6. Investment 模块不得反向依赖 Wealth 的 UI 或 Web 接口。

## 3. 运行形态

```
Browser ──HTTP──> Local HTTP Server (127.0.0.1:8765)
                         │
                    JSON API /api/v1/*
                         │
                  Application Services
                         │
        ┌────────────────┴────────────────┐
        │                                 │
   SQLite (vlab.db)              Market Data Providers
   WAL mode, FK on                 (复用现有 7 源)
        │
   Price Cache + Ledger + Snapshots
```

- **默认绑定 `127.0.0.1`**（Phase 6 修复项，见 MIGRATION_PLAN §7）。
- **SQLite**：WAL 模式、每次连接开外键、事务化写入。
- **行情**：既有 JSON 缓存先保留可用，Phase 4 迁到 `price_cache` 表。
- **离线**：前端保留现有 `window.VLAB_REPORT` 注入式离线兜底；财富域的离线兜底 = 只读打开 `vlab.db` 的快照导出。

## 4. 与现有回测子系统的关系

**两条线并行，互不阻塞。**

| | 投资研究线（现有） | 财富账本线（V1.0 新增） |
|---|---|---|
| 时间轴 | 交易日 | 自然日 / 估值日 |
| 状态 | 权重 → 现金 + 份额 | 账户 → 持仓 + 负债 + 现金 |
| 金额 | float | `Decimal` + 币种 |
| 输入 | 策略函数 | 用户录入 + CSV 导入 |
| 估值 | 只有市价 | 市价 + 人工 + 模型 |
| 产出 | 策略净值曲线与指标 | 资产负债表、净资产、历史快照 |

**共用的东西只有三样**：行情获取管道、清洗规则、前视护栏纪律。其余各自独立。

**明确不做**：不把回测引擎改造成账本引擎。账本不是"策略回测的特例"，
它的输入是人而不是策略，它的输出是金额事实而不是收益率。

## 5. 关键设计决策

### 5.1 双时间轴（valid_at / recorded_at）

任何估值、交易、汇率都同时记录：

- `valid_at` —— 这条事实**在现实世界**对应的时间点。
- `recorded_at` —— 系统**获知**它的时间。

由此提供两种视图：

- **Actual Historical View**：只用 `recorded_at <= 当时` 的数据 → "当时真的能算出什么"。
- **Restated Historical View**：允许用后来补录的数据重算 → "现在回头看应该是什么样"。

V1.0 先实现 Actual 的基础能力，但**字段一开始就留**，避免未来返工。

### 5.2 金额精度分层

| 层 | 类型 | 理由 |
|---|---|---|
| 领域层（账本、估值、快照） | `Decimal` + ISO 4217 | 金额事实不能有浮点误差 |
| 回测引擎（现有） | float | 整套回归测试 + 6376 项对拍钉住，改动风险远大于收益 |
| 存储层 | TEXT 十进制字符串 | SQLite 无原生 Decimal，禁止 REAL |

层间边界用显式转换函数（`core/money.py`），不在中间偷偷转。

### 5.3 估值来源优先级可配置

推荐顺序（默认）：

1. 用户明确指定的有效估值（`MANUAL`，含 `valid_at` 与证据）
2. 用户认可的数据源估值（`MARKET`，有 `source` + `fetched_at` + `quality_status`）
3. 其他自动行情估值
4. 模型估值（`MODEL`）

实现成一个**策略对象**而不是散落的 `if`，可在设置里调整顺序。

### 5.4 缺失不填零

净值、估值、汇率任一缺失 → 该项标记为**未完成估值**，在资产负债表上单列"待估值"，不参与合计但可见。
这是与现有"清洗即丢数据"最不一样的地方。

### 5.5 数据来源随行

行情缓存每一行都带 `provider / retrieved_at / provenance / quality_flag`，
`provenance ∈ {actual, proxy, synthetic, user_entered, imported}`。
现有项目只在**按资产**层面记（`report["proxy"]`），逐行不可追 —— V1.0 修正这一点。

### 5.6 快照可复算

`wealth_snapshots` 存 `data_revision` + `calculation_version` + `calculated_at`。
历史快照必须能用当时的输入重新算出同样的结果（Golden 对拍）。

## 6. 目录规划（迁移期实际形态）

规格书给的是最终形态，但**迁移期必须遵守「重组卡口」**（见 CODEBASE_ASSESSMENT §7：
`src/vlab/web/` 路径写死 17 处、14 处直接子模块导入、8+5 处 `sys.path` 引导）。

**因此 Phase 1–7 采用"就地新增"策略**：

```
src/vlab/
├── engine.py metrics.py strategies.py momentum.py
├── validate.py windows.py guard.py proxy.py property.py
├── datasource.py report.py cli.py sandbox.py
├── core/                 ← 新增
│   ├── money.py currency.py dates.py errors.py provenance.py
├── domains/              ← 新增
│   ├── wealth/ accounts/ assets/ transactions/
│   ├── liabilities/ valuation/ cashflow/
├── engines/              ← 新增
│   └── wealth/ currency/ financial/
├── application/          ← 新增
│   ├── wealth/ assets/ liabilities/ imports/ analytics/
├── infrastructure/       ← 新增
│   ├── database/(connection.py migrations/ repositories/)
│   ├── market_data/(providers/ registry.py cache.py)
│   ├── importers/ backup/ settings/
├── interfaces/           ← 新增（web 路由层；静态资源仍在 web/）
│   ├── cli/ web/(server.py routes/ schemas/ static/)
└── web/                  ← 保留原位（index.html、sandbox.js）
```

**目录搬家（`web/` → `interfaces/web/static/`、`investment/` 独立包）推迟到 V1.0 稳定之后**，
届时单独一个 PR 改完那 17 处路径 + `pyproject.toml` 的 package-data + CI 断言。

## 7. 非功能约束

| 类别 | 要求 | 验证方式 |
|---|---|---|
| 部署 | macOS 优先，本地运行 | 启动脚本 + 文档 |
| 网络 | 核心功能离线可用 | 离线模式 E2E |
| 数据安全 | 默认只监听 localhost | Phase 6 起每次启动断言 + 测试 |
| 持久化 | SQLite，事务化写入 | 事务回滚测试 |
| 可追溯 | 历史估值、交易、数据源可追 | 审计事件 + provenance 列 |
| 可恢复 | 完整备份与恢复 | 备份→破坏→恢复→全表比对 |
| 性能 | 1 万条交易下常规查询 < 1s | 性能测试 + 基线记录 |
| 解释性 | 每个估值显示来源与时间 | UI + API 字段 |
| 零依赖 | 核心功能只用标准库 | CI `package` job 继续守（Phase 6 起边界精确为「Python 侧零第三方运行时依赖」） |

## 8. 现有能力的归属映射

| 现有文件 | V1.0 归属 | 处置 |
|---|---|---|
| `engine.py` | `investment/`（保留原位） | 不动 |
| `metrics.py` | `investment/` | 不动；财富域只取 cagr/maxdd/drawdown 口径，**不复用 sharpe/sortino** |
| `strategies.py` `momentum.py` | `investment/` | 不动 |
| `validate.py` `windows.py` `guard.py` | `investment/` | 不动 |
| `proxy.py` | `infrastructure/market_data/`（阈值纪律）+ `investment/`（stitch 机器） | 阈值保留，stitch 留在投资线 |
| `datasource.py` | `infrastructure/market_data/providers/` | 函数原样搬；**落地方式改**（写库而非写 JSON）+ 加两道闸 |
| `report.py` | `interfaces/reporting` | 保留；财富报告另起一套 payload |
| `property.py` | `domains/real_estate` | 渐进迁移：先抽公式，后抽模型 |
| `web/server.py` | `interfaces/web/` | 扩展 `/api/v1`，修 host/CORS/认证 |
| `web/index.html` | `interfaces/web/static/` | 拆分为多视图（暂留原位）→ **Phase 6 已做**：React 五视图，源码在 `webapp/src/`，产物仍在 `web/`（`app.js`/`app.css`/`index.html`） |
| `web/sandbox.js` | `investment/browser` | 不动 |

## 9. 兼容与并存

- 现有 CLI 子命令（`fetch` / `compare` / `validate` / `serve` / `sandbox`）**全部保留**，行为不变。
- 现有 4 个 API 端点保留，新增走 `/api/v1`（不破坏旧路径）。
- 旧 `data/*.json` 缓存继续可读；Phase 4 迁移后 JSON 变为**导出格式**而非权威源。
- 现有站点（`docs/`）继续发布，财富页面作为**新页面**加入，不改现有面板语义。
