# vlab V1.0 迁移计划（Phase 0 → Phase 7）

> 配套文档：[`CODEBASE_ASSESSMENT.md`](CODEBASE_ASSESSMENT.md)（现状盘点）、
> [`SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md)、[`MODULE_BOUNDARIES.md`](MODULE_BOUNDARIES.md)。
>
> **状态**：Phase 0 ✅（17 篇文档）· Phase 1 ✅（`src/vlab/core/` + `src/vlab/domains/`）·
> Phase 2 ✅（`src/vlab/infrastructure/`）· Phase 3–7 ⬜ 未开始。
>
> 原文说「Phase 0 的产物是文档，不是代码」—— 那条约束已经走完：
> 用户确认后（并拍板了三个待定问题，§11），Phase 1 起按"一次一个阶段"推进，
> 每阶段 Gate 全过才进下一阶段。

## 0. 计划的三条硬规则

1. **不删现有测试。** 现有回归测试与 6376 项对拍断言是既有资产，任何阶段都必须在它们之上变绿。（测试总数由 `scripts/sync_readme.py` 现算维护，本文不手抄数字。）
2. **一次一个阶段。** 每个阶段有独立验收门（Gate），门不过就不进下一阶段。
3. **产物与源码同 commit。** 已提交产物（`docs/`）与源码必须同一个 commit，由 `scripts/check_site_artifacts.py` 守。

## 1. 阶段总览

| 阶段 | 名称 | 核心交付 | Gate（全部满足才进下一阶段） | 状态 |
|---|---|---|---|---|
| **0** | 代码级盘点 | 本目录 + `docs/prd/` `docs/domain/` `docs/database/` `docs/methodology/` `docs/decisions/` | 用户确认计划（本文） | ✅ |
| **1** | 领域基础 | `Money`/`Currency`/日期类型；Household/Account/Asset/Holding/Transaction/Liability/Valuation 模型与不变量 | 领域单测通过；不碰现有模块 | ✅ |
| **2** | SQLite 持久化 | 连接管理、外键强制、迁移机制、Repository、事务、审计、备份恢复 | 全新库与上一版库都能迁移；恢复前后状态一致 | ✅ |
| **3** | 财富账本 | 账户/资产/持仓/交易/负债/历史估值/CSV 导入（staging → 校验 → 提交） | 账本不变量测试通过；导入不重复计账 | ⬜ |
| **4** | 估值、行情与汇率 | Provider 接口化现有 7 源；`price_cache` 行级存储含 provenance；多币种 FX 表 | 短历史不覆盖长历史；汇率缺失被显式报告 | ⬜ |
| **5** | 财富计算引擎 | 净资产、资产负债表、历史快照、配置与变化归因 | Golden Test；可复算（同一输入版本 → 同一结果） | ⬜ |
| **6** | 本地 Web 应用 | HTTP API（`/api/v1`）+ Dashboard + Ledger + 导入中心 + 数据中心 | 默认只监听 localhost；E2E 通过 | ⬜ |
| **7** | 加固与发布 | 性能、安全、备份恢复、全量回归、发布 | 全部门通过；旧回测能力零退化 | ⬜ |

并行轨（不占用阶段编号，各阶段内随手做）：
**安全债**（§6.1 默认暴露 + 零认证 + 通配 CORS）、**数据完整性债**（§6.2 短历史覆盖长历史 + 非原子写）。

## 2. Phase 1 — 领域基础

### 做什么

- `src/vlab/core/money.py`：`Money` 值对象（`Decimal` + ISO 4217 币种），**禁止隐式跨币种运算**，舍入规则集中一处。
- `src/vlab/core/currency.py`：`CurrencyConverter` 接口 + 明确的历史汇率查询契约。
- `src/vlab/core/dates.py`：自然日日期工具（账本用 365 天年化，区别于回测的 244）。
- `src/vlab/domains/wealth/models.py` 等：见 [`../../domain/DOMAIN_MODEL.md`](../../domain/DOMAIN_MODEL.md)。
- 领域规则与不变量测试（纯内存，无数据库）。

### 关键决策

- **`Decimal` 只在领域层强制**。回测引擎保持 float（它已经在用 float 且被整套回归测试钉住），
  两套精度策略并存但**边界清晰**：引擎产出的是"展示用曲线"，账本产出的是"金额事实"。
  理由：把整个回测引擎改成 Decimal 会把 6376 项对拍全部重写，风险与收益不成比例。
- `household_id` 一开始就留在模型里（规格要求），但不实现多用户。

### 不做什么

不引入 ORM；不引入 dataclass 之外的新范式；不改 `engine.py`。

### Gate

- 新增领域单测全绿；现有全部测试仍全绿。
- `Money` 跨币种相加必须抛错（必须有测试证明）。

### 交付记录（✅ 已完成）

- 源码：`src/vlab/core/`（`money` `currency` `dates` `provenance` `errors`）
  + `src/vlab/domains/`（`accounts` `assets` `holdings` `transactions`
  `liabilities` `valuation` `wealth`，含 `wealth/rules.py` 的持仓投影重算）。
- 测试：`tests/test_domain_core.py` + `tests/test_domain_models.py`。
- 两个实现期修正，都写进了代码注释：
  - **拆股是"数量 × 比例、总成本不变"** —— 不是"总成本 ÷ 比例"。
    1:2 拆股后每股成本应当减半，总成本不动。
  - **等额本息按分量化** —— 不量化会让"利息 + 本金 ≠ 月供"，
    且 360 期本金之和差 1e-26。量化放在输出/摊还层，中间计算保持精确。

## 3. Phase 2 — SQLite 持久化

### 做什么

- `src/vlab/infrastructure/database/connection.py`：**每次连接都开 `PRAGMA foreign_keys = ON`**（规格强调，不能只在初始化时开）。
- `schema_migrations` 表 + 顺序迁移脚本。
- Repository 层：每个聚合一个 Repository，接口在 domain/ports，实现放在 infrastructure。
- 事务边界在 Application Service，不在 Repository。
- `audit_events` 记录所有写操作（谁、什么时候、before/after、为什么）。
- 备份与恢复：`sqlite3` backup API → 文件 → 恢复 → 状态比对。

### 关键决策

- **不动 `src/` 目录结构**（见 §「重组卡口」）。新代码进 `src/vlab/infrastructure/`、`src/vlab/domains/`、`src/vlab/core/`，
  但 `src/vlab/engine.py` 等老模块留在原地，避免踩 §7 的三个卡口。
- 金额存 **TEXT 十进制字符串**，Python 侧 `Decimal` 解析；**禁止** SQLite `REAL`。
- 迁移脚本必须**可重复执行**（幂等），并且有"从上一版 schema 升级"和"全新库"两条路径的测试。

### Gate

- 全新库迁移可重复执行两次，结果一致。
- 从旧 schema 升级的迁移有专门测试。
- 备份 → 破坏 → 恢复 → 全表内容与恢复前一致（Golden 对拍）。
- 现有全部测试仍全绿。

### 交付记录（✅ 已完成）

- 源码：
  - `src/vlab/infrastructure/database/connection.py` —— 连接工厂（每次连接开外键、
    WAL、`busy_timeout`）+ `Database`（懒连接、显式事务、嵌套退化成 SAVEPOINT）。
  - `src/vlab/infrastructure/database/migrations.py` —— 2 个迁移（20 张表的初始
    schema + 7 个默认资产分类）。迁移**只增不改**、每版一个事务、可重复执行。
  - `src/vlab/infrastructure/database/repositories/` —— `base`（翻译层）+
    `ledger` `transactions` `market` `records`，共 19 个 Repository。
  - `src/vlab/infrastructure/backup.py` —— 在线快照、恢复（覆盖前留
    `.pre-restore` 旁挂文件）、`integrity_check` 验收。
- 测试：`tests/test_persistence.py`（34 项）。
- 实现期修正 / 决定：
  - **质量状态词表统一**为 `OK / STALE / SUSPECT / QUARANTINED`
    （设计稿初版的 `FRESH / MANUAL_OK` 作废）—— 理由见
    [`../database/SQLITE_SCHEMA.md`](../database/SQLITE_SCHEMA.md) §0.7。
  - **`assets.category_id` 可空** —— "必须先归类才能录入"会让人干脆不录。
  - **仓储层不提供物理删除方法** —— 归档用 `status`，纠错用冲正。
  - **现金流水去重是"撞索引就返回 False"，不是抛错** —— 重复计账是正常路径，
    调用方据此跳过并计数。

## 4. Phase 3 — 财富账本

### 做什么

- F02 账户管理、F03 资产管理、F04 持仓与交易、F05 负债管理、F06 历史估值、F08 CSV 导入。
- 导入中心：Upload → Detect → Map → Preview → Validate → Commit → Reconcile，
  **staging 表先行**，用户确认后才进正式表；支持 Dry Run、字段映射、重复检测、错误行定位、部分成功、批次记录。
- 持仓投影重建：从交易流水重算 `holdings`，并提供"投影 vs 流水"差异检测命令。
- 冲正而非物理删除：交易不可直接删除，错误用冲正/撤销记录。

### 不变量（必须先写成测试）

- 账户间转账不改变家庭总资产。
- 买入：现金减少、持仓增加，且**不重复计账**。
- 卖出：持仓减少、现金增加。
- 还款：负债本金减少、现金减少，金额口径明确。
- 分红：计入现金与投资收益，**不计入本金**。
- 重复导入同一份 CSV 不产生重复交易。
- 资产与账户必须属于同一个 household（复合外键或事务校验）。

### Gate

- 上述不变量各有独立测试。
- 导入 1000 行 CSV：预览 < 2s，错误行定位准确，部分成功路径可用。
- 现有回测能力零变化（回归测试 + 6376 项对拍双绿）。

## 5. Phase 4 — 估值、行情与汇率

### 做什么

- 把 `datasource.py` 的 7 个供应商函数**原样保留**为 Provider 适配器；只改**落地方式**：
  从"写 `data/<sym>.json`"改为"upsert 进 `price_cache`"。
- `price_cache` 每行带：`provider`、`retrieved_at`、`provenance`、`quality_flag`。
- **短历史不覆盖长历史**（新数据行数/跨度不更差时才能替换）+ 原子写（临时文件 + `os.replace`）+ 事务。
- 清洗动作改为**打标隔离**（`quality_flag`），不删历史；行情侧的 `engine._sanitize_rows` 保持不变。
- FX 从"USD→CNY 一对 + 代码前缀推断"扩成**多币种对表** `fx_rates(pair, date, rate, source)`。
- 每个估值记录 `fx_rate` + `fx_rate_date` + `fx_source`；**汇率缺失显式报告，不静默按原币计入**。

### 为什么先修数据完整性

`usSPY_OQ.json` 现在有 6514 行；腾讯美股接口硬上限 4000 行（`datasource.py:124`）。
不先加"短历史不覆盖长历史"的闸，一次上游抖动就会让 15 年历史消失且无痕迹。

### Gate

- 构造"新抓取只有 4000 行"的场景，断言 6514 行历史不被破坏。
- 写入中途 kill 进程，断言缓存文件仍完整（旧版本读取）。
- 行情质量三态（actual/proxy/synthetic/user_entered/imported）可逐行查询。
- 汇率缺失场景在报告里出现明确告警，且不产生假的 0 值。

## 6. Phase 5 — 财富计算引擎

### 做什么

- 确定性计算引擎（纯函数：输入 = 账本快照 + 估值 + 汇率，输出 = 资产负债表/净资产）。
- 快照可复算：保存 `data_revision` + `calculation_version`，历史快照能被当时的输入重新验证。
- 双时间轴：`valid_at`（现实世界时间）与 `recorded_at`（系统获知时间）；
  提供 Actual Historical View（只用当时可得的数据）与 Restated Historical View（用后来补录的数据）。
- 变化归因：区分**市场变动**与**外部现金流**。
- 流动性、资产配置、多币种分布。

### 口径细节

- 净资产 = Σ资产 − Σ负债，逐项带币种换算记录。
- 历史计算**不得用当前价格回填历史**，也不得用当前持仓算历史资产。
- 缺失估值**不填零**，标记为"未完成估值"。
- 房产与房贷**不得重复计入**。

### Gate

- Golden Test：规格书那组数据（现金 500,000 + 美股 ETF 100×100×7 + 港股 2000×50×0.9 + 房产 8,000,000 − 房贷 2,000,000）
  → 净资产 **6,870,000**。测试**不得硬编码中间结果**，必须由输入推导。
- 同一 `data_revision` 重复计算，结果逐字节一致。
- 资产转移账户前后，家庭总资产相等。

## 7. Phase 6 — 本地 Web 应用

### 做什么

- `src/vlab/interfaces/web/server.py` 扩展 `/api/v1` 命名空间：
  wealth/overview、wealth/balance-sheet、wealth/history、accounts、assets、assets/{id}/valuations、
  liabilities、imports/preview、imports/commit、imports/{id}、market-data/refresh、market-data/status、
  wealth/snapshots、backup/export。
- 统一 JSON 响应、错误码、输入校验；写操作事务化 + 审计；大导入异步 job。
- 前端：把 `index.html` 拆成 Dashboard / Ledger / Import Center / Data Center / Settings 视图，
  **不引入框架**，沿用现有 SVG 图表原语与 i18n 机制；新增客户端状态持久化（localStorage）。
- Dashboard 增加 **Data Confidence** 区域：每类数据的来源、状态、最近更新时间。

### 必做的安全修复（不能拖到 Phase 7）

| 问题 | 现状 | 目标 |
|---|---|---|
| 默认监听地址 | `server.py:24` `0.0.0.0` | `127.0.0.1`，且 `--host` 显式传参才放开 |
| 认证 | 无 | 至少一个本地 token（写操作要求），或明确"仅 localhost 可写" |
| CORS | `server.py:42` 通配 `*` | 只允许同源；不实现 OPTIONS 通配 |

### Gate

- 默认启动后，外部网卡访问被拒（实测）。
- 未授权请求写接口返回 401/403。
- E2E：创建账户 → 录入资产 → 导入 CSV → 生成快照 → 导出备份 → 恢复，全程断言。
- 移动端无横向溢出（沿用 `scripts/mobile_check.js` 的纪律：宽表必须包 `.tbl-wrap`）。

## 8. Phase 7 — 加固与发布

- 全量回归 + 迁移测试 + 恢复测试 + 性能（1 万条交易常规查询 < 1s）。
- 安全测试：绑定地址、权限、路径穿越、CSV 注入、HTML 注入。
- 发布：`vlab` 1.2.0（财富域）与 1.1.x（纯回测修复）可分开；
  **PyPI 发布需要 API token，未获授权前不执行**。

## 9. 破坏性变更清单（提前登记，避免中途 surprises）

| # | 变更 | 影响面 | 缓解 |
|---|---|---|---|
| 1 | `server.py` 默认 host 改 `127.0.0.1` | 现有用户的 `vlab serve` 行为 | 保留 `--host 0.0.0.0` 显式选项 + 启动横幅提示 |
| 2 | 新增 CORS 收紧 | 跨源调用面板的用法 | 面板本来就同源；如有外部调用需显式 `--allow-origin` |
| 3 | 行情缓存从 JSON 文件迁到 SQLite | `data/*.json` 不再是权威源 | 保留只读 JSON 导出兼容；迁移脚本一次性导入 |
| 4 | `engine.month_ends` / 窗口右端等语义已在 0ac2f1b 变更 | 窗口 B 的 CAGR/差距数字变化 | 已在 `docs/REVIEW_RESPONSE.md` 与投放稿同步 |
| 5 | 新增 `vlab.core` / `vlab.domains` / `vlab.infrastructure` 包 | import 路径 | 老模块**不搬家**，不破坏 14 处直接子模块导入 |
| 6 | 交易不可物理删除（改冲正） | 若已有用户手工删过 | 当前无外部用户，无迁移负担 |
| 7 | 版本号从 `1.1.1` 提到 `1.2.0` | `__init__.py` 与 `pyproject.toml` 当前不一致 | 顺手修 §6.6 的漂移，并加 CI 断言两者一致 |

## 10. 明确不做（V1.0 范围外）

自动连接银行账户、券商自动交易、AI 投资建议、全球房产数据自动抓取、多用户/云同步/SaaS、
微服务化、自动每日生成全量快照、强行统一所有资产的估值模型。

## 11. 需要用户拍板的三件事（**已拍板**）

> 状态：**2026-11-30 已由用户拍板**，结论写在下表"决定"列里。
> 下面保留原始问法，便于回看为什么问这个。

| # | 原始问法 | 决定 | 落地位置 |
|---|---|---|---|
| 1 | 默认监听地址：`127.0.0.1`（安全）还是 `0.0.0.0`（方便局域网但需认证）？ | **改默认为 `127.0.0.1`**；保留 `--host 0.0.0.0` 显式放开 + 启动横幅提示 + 写操作要求本地 token | Phase 6（§7） |
| 2 | 行情缓存是否迁移到 SQLite？ | **迁**：`market_quotes` 表成为权威源，JSON 降级为只读导出 | Phase 4（§5）+ `ADR-002` / `ADR-006` |
| 3 | 持仓历史口径：从今天开始记，还是允许导入历史持仓按买入日重建？ | **只从今天开始记**；不支持导入历史持仓重建，省掉成本基础与分红再投资 | Phase 3（§4） |

**第 3 条决定了什么**：V1.0 的账本从今天起记，导入的 CSV 只作为**当日基线**
（"我今天持有 1000 股"），不带历史成本。这意味着"平均成本"字段在 V1.0
主要是用户手工维护的参考值，不承诺可由流水还原。

