# vlab V1.0 迁移计划（Phase 0 → Phase 7）

> 配套文档：[`CODEBASE_ASSESSMENT.md`](CODEBASE_ASSESSMENT.md)（现状盘点）、
> [`SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md)、[`MODULE_BOUNDARIES.md`](MODULE_BOUNDARIES.md)。
>
> **状态**：Phase 0 ✅（17 篇文档）· Phase 1 ✅（`src/vlab/core/` + `src/vlab/domains/`）·
> Phase 2 ✅（`src/vlab/infrastructure/`）· Phase 3 ✅（`src/vlab/application/`）·
> Phase 4 已完成（4a ✅ 行情落地层 / 4b ✅ 代理质量与风险侧 / 4c ✅ 汇率多币种对表与缺失报告 / 4d ✅ 行级来源与第三种实验语义）·
> Phase 5 已完成（5a ✅ 引擎入口校验与数据体检 / 5b ✅ 显式决策契约 / 5c ✅ 连续账户状态 / 5d ✅ 账本侧确定性引擎 + 双时间轴 + 变化归因 + Golden Test）·
> Phase 6 已完成（6a ✅ 后端 `/api/v1` + 安全修复 / 6b ✅ React 组件化前端 / 6c ✅ 文档与发布纪律）·
> Phase 7 加固部分已完成（7a ✅ 负债份额 / 7b ✅ 安全加固 / 7c ✅ 迁移·恢复·性能测试）·
> **Phase 7 的发布部分未开始**：PyPI 发布、社区投放、版本号发布都等用户点头（见 §8）。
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
| **3** | 财富账本 | 账户/资产/持仓/交易/负债/历史估值/CSV 导入（staging → 校验 → 提交） | 账本不变量测试通过；导入不重复计账 | ✅ |
| **4** | 估值、行情与汇率 | Provider 接口化现有 7 源；`market_quotes` 行级存储含 provenance；多币种 FX 表 | 短历史不覆盖长历史；汇率缺失被显式报告 | 🚧 4a, 4b, 4c, 4d ✅ |
| **5** | 财富计算引擎 | 净资产、资产负债表、历史快照、配置与变化归因；**连续账户状态**（Account Model） | Golden Test；可复算（同一输入版本 → 同一结果）；分段与连续一致 | ✅ 5a, 5b, 5c, 5d |
| **6** | 本地 Web 应用 | HTTP API（`/api/v1`）+ Dashboard + Ledger + 导入中心 + 数据中心 | 默认只监听 localhost；E2E 通过 | ⬜ |
| **7** | 加固与发布 | 性能、安全、备份恢复、全量回归、发布 | 全部门通过；旧回测能力零退化 | ⬜ |

并行轨（不占用阶段编号，各阶段内随手做）：
**安全债**（§6.1 默认暴露 + 零认证 + 通配 CORS）、**数据完整性债**（§6.2 短历史覆盖长历史 + 非原子写 —— ✅ Phase 4a 已修）。

## 2. Phase 1 — 领域基础

### 做什么

- `src/vlab/core/money.py`：`Money` 值对象（`Decimal` + ISO 4217 币种），**禁止隐式跨币种运算**，舍入规则集中一处。
- `src/vlab/core/currency.py`：`CurrencyConverter` 接口 + 明确的历史汇率查询契约。
- `src/vlab/core/dates.py`：自然日日期工具（账本用 365 天年化，区别于回测的 244）。
- `src/vlab/domains/wealth/models.py` 等：见 [`../domain/DOMAIN_MODEL.md`](../domain/DOMAIN_MODEL.md)。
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
- 测试：`tests/test_persistence.py`。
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

### 交付记录（✅ 已完成）

- 源码（新增 `src/vlab/application/`）：
  - `ledger.py` —— `LedgerService`：账户/资产/分类/标的/负债/估值/交易/现金流/审计的
    **写入侧唯一入口**。一次操作一个事务（交易 + 派生现金流水 + 审计事件要么全成、
    要么全不成）；同 id 重复提交**幂等**；错误用**冲正**（新建 `ADJUSTMENT` +
    原记录置 `REVERSED`），**不删任何行**。
  - `imports.py` —— `ImportService`：Upload → Detect → Map → Preview → Validate →
    Commit → Reconcile 七步；三个模板（交易流水 / 资产 / 估值）；
    staging 表先行、逐行校验、逐行 SAVEPOINT 的**部分成功**、
    **确定性 id** 去重（重复导入同一份 CSV 不产生重复交易）。
- 测试：`tests/test_ledger.py`（账本与冲正）、`tests/test_imports.py`（导入七步）。
- 实现期修正 / 决定：
  - **冲正只撤一次** —— 原记录还 `POSTED` 时冲正把它撤回去；原记录已经是
    `REVERSED/VOID`（当初就没生效）时，冲正**没有东西可撤**。
    持仓与现金两边遵守同一条规则。修掉了"冲正一笔买入，现金不回来"
    和"原记录已冲正时持仓被凭空多减一份"两个真缺陷。
  - **每笔交易都要有账户** —— 账本要知道这笔钱放在哪儿；
    "还没想清楚放哪儿"的数据先别写进来。
  - **现金流水带符号** —— `cash_flows.amount` 正=流入、负=流出，
    `flow_type` 说明性质；一笔交易最多一条流水（DB 部分唯一索引兜底）。
  - **转账不是收支** —— 账户间搬运家庭现金净额为零，也不产生现金流水。
  - **导入持仓 = 当天的基线** —— 记成导入当天的一笔 `BUY`
    （`external_reference = opening:<asset_id>`），不是回填一笔三年前的买入
    （用户 2026-11-30 拍板）。
  - **有持仓的资产必须有账户**；资产本身可以没有账户（房产就是）。
  - **导入不猜账户** —— CSV 给了账户名/账户 id 就按它找（找不到报错）；
    没给且这个家庭只有一个账户就用它；多于一个就报错让人来选。

### 还没做（Phase 3 尾巴）

- F05 负债管理的**还款流水**与"负债本金减少、现金减少"这一条不变量
  （`Liability`/`LiabilitySnapshot` 模型与仓储已就位，还款流水类型还没进交易表）。
- 历史估值（F06）的**时间序列**查询与"取某天估值"的规则（第 5 阶段的
  `BalanceSheet` 需要它）。
- 导入中心的 **1000 行性能 Gate**（预览 < 2s）还没实测。

## 5. Phase 4 — 估值、行情与汇率

### 做什么

- 把 `datasource.py` 的 7 个供应商函数**原样保留**为 Provider 适配器；只改**落地方式**：
  从"写 `data/<sym>.json`"改为"upsert 进 `market_quotes`"
  （表名以已实现的 schema 为准；`market_quotes` 已经在 Phase 2 建好，
  带 `price`、`provenance`、`quality_status`、`retrieved_at` 字段，
  但**全仓还没有一处写入** —— Phase 4 就是接上这个写入方）。
- `market_quotes` 每行带：`provider`（`data_sources` 外键）、`retrieved_at`、
  `provenance`、`quality_status`。
- **短历史不覆盖长历史**（新数据行数/跨度不更差时才能替换）+ 原子写（临时文件 + `os.replace`）+ 事务。
- 清洗动作改为**打标隔离**（`quality_status`），不删历史；行情侧的 `engine._sanitize_rows` 保持不变。
- **代理链也要过清洗**（第二轮审查第 5 条实测：代理路径现在完全不清洗，
  一个坏价能从缓存直接进回测而不改变任何质量指标，落在重叠窗口里还会让
  `load_series` 抛 `math domain error`）。这条是对上一条"保持不变"的修正 ——
  **清洗照做，provenance 另记**，两道都要。
- **接缝跳变与漂移外推分开表达**（第二轮审查第 6 条）：现在的 `seam_jump`
  是把漂移外推回代理起点的量（`proxy.py:279-280`），不是实测的接缝跳变；
  补一个实测值，别让一个名字挂两种意思。
- 补**年化跟踪误差**（日收益差的标准差年化；`_fit_drift` 顺手把残差留下来，
  但注意残差是**水平差**，量纲不对，不能直接乘 √252 当跟踪误差）；
  再按"与回撤研究的相关性"补尾部相关性、下行 Beta。
- **三种实验语义**：Investable（只用真实可交易资产）/ Reconstructed（含同口径指数代理）/
  **Point-in-time**（只用历史时点已可得的信息）—— 第三种现在**缺**。
- FX 从"USD→CNY 一对 + 代码前缀推断"扩成**多币种对表** `fx_rates(pair, date, rate, source)`。
- 每个估值记录 `fx_rate` + `fx_rate_date` + `fx_source`；**汇率缺失显式报告，不静默按原币计入**。

### 为什么先修数据完整性

`usSPY_OQ.json` 现在有 6514 行；腾讯美股接口硬上限 4000 行（`datasource.py:124`）。
不先加"短历史不覆盖长历史"的闸，一次上游抖动就会让 15 年历史消失且无痕迹。

第二轮审查实测补的三条：
1. 整个缓存闸就是 `if rows:`，**从不比较行数、首日、末日或跨度**；
2. 写入是 `open(path,"w")` 直写，**没有 `os.replace`**（`grep "os.replace" src/` → 0 命中）；
3. `datasource.py:392-393` 在新浪不足 500 行时会**主动切到**腾讯（≤4000 行）——
   一次降级就能把 6514 行换成 4000 行，然后被 `if rows:` 照单全收。

### Gate

- 构造"新抓取只有 4000 行"的场景，断言 6514 行历史不被破坏。
- 写入中途 kill 进程，断言缓存文件仍完整（旧版本读取）。
- 行情质量三态（actual/proxy/synthetic/user_entered/imported）可逐行查询。
- 汇率缺失场景在报告里出现明确告警，且不产生假的 0 值。
- **代理段也过清洗**：注入一个坏价，断言它不会原样进入回测
  （第二轮审查第 5 条的实验 A/B）。
- **实测接缝跳变与漂移外推分成两个字段**，报告里都出现。

### 交付记录（✅ 4a 已完成：行情落地层）

**源码**

| 文件 | 做什么 |
|---|---|
| `src/vlab/core/quality.py` | **口径只有一份**：逐行打 `OK / SUSPECT / QUARANTINED`，给出 `no_price / impossible_move / untrusted_prefix` 三种原因 |
| `src/vlab/infrastructure/market_data/cache.py` | 缓存的两道闸：原子写（临时文件 → `fsync` → `os.replace`）+ 覆盖闸（按日期合并、同一天旧值保留、接缝跳变拒绝合并） |
| `src/vlab/infrastructure/market_data/landing.py` | 落地层：自动补 `instruments` 与 `data_sources` 行，逐行写 `market_quotes`（确定性 id + 复合唯一键，幂等） |
| `src/vlab/engine.py` | `_sanitize_rows` 改为转调 `core.quality`（**行为一个字没变**，回测零影响） |
| `src/vlab/datasource.py` | `fetch()` 走新缓存闸；新增 `fetch_with_outcome()` 返回 `(可用序列, 缓存结果)` |
| `src/vlab/cli.py` | `fetch` 命令改用 `fetch_with_outcome()`：**拒绝合并必须说出来**（用户不能以为数据已经更新过） |

**测试**：`tests/test_market_data.py` —— 32 项，覆盖闸、接缝守卫、原子写、落地层、引擎与落地层口径一致、`fetch` 走闸、CLI 把拒绝说出来。

**五条实现期决定**

1. **清洗从"删掉"改成"打标隔离"。** 脏行不删：标 `QUARANTINED`（不可信前缀）/ `SUSPECT`（跳变日）/ `OK`，
   全部留在 `market_quotes` 里；`engine` 的读入口保持原样 → 回测行为零变化。
2. **没有价格的行不进库。** 非正价既不是报价也不是缺失（`MarketQuote` 拒绝 + DB `CHECK (price > 0)`），
   只活在质量报告里，报告要写清"多少行没有价格"。**不为它改 schema**（避免 CHECK 重建迁移）。
3. **缓存按日期合并，不整体替换。** 同一天旧值保留 → 缓存内部始终是同一个复权版本；
   "短历史覆盖长历史"由此被杜绝（4000 行覆盖不了 6514 行）。
   副作用是：缓存文件里同时含两个复权版本，跨复权接缝会跳变 → 靠 `IMPOSSIBLE_MOVE` 阈值识别为脏行。
4. **缓存里存原始行。** 以前抓取时会把清洗后的结果写回缓存（悄悄删历史）；现在脏行留在磁盘上，
   清洗只发生在读入口与落地层。
5. **读路径不写库。** `QuoteLanding.quotes_for()` 找不到标的就返回空列表，
   而不是顺手给它建一行 —— 读函数有副作用是很坏的品味。

**Phase 4 已全部完成**：4d 行级 provenance 与第三种实验语义（Point-in-time）已落地（见下节交付记录）。

### 交付记录（✅ 4b 已完成：代理链的质量与风险侧）

**源码**

| 文件 | 做什么 |
|---|---|
| `src/vlab/core/risk_profile.py` | 代理的**风险侧对照**：年化跟踪误差、收益相关性、Beta、下行 Beta、最大回撤差异、滚动收益偏差、尾部相关性。算不出来一律 `None`，**不给 0** |
| `src/vlab/core/quality.py` | 新增公开口径 `has_valid_price(value)`（判断"这个数能不能当价格用"只有这一处说了算） |
| `src/vlab/proxy.py` | 代理序列与漂移拟合**过清洗管道**；接缝的"预测"与"观测"拆成两个字段；拟合残差不再丢弃（= 年化跟踪误差）；**跨市场代理按信息时点对齐**（`PROXY_INFO_LAG`）；每个候选带 `etf_quality` / `proxy_quality` / `risk_profile` 三张表 |
| `src/vlab/report.py` | 方法学段落里**预期接缝差与实测接缝跳变分开写**，并附一行风险侧对照 |

**测试**：`tests/test_proxy.py` —— 30 项。新增的关键几条：两个接缝字段**各自独立重算**（合并成一个数就转红）、
坏价不进代理序列（绕过清洗就转红）、跟踪误差、风险侧 7 项指标的**方向性**断言（钉方向不钉数字）、
跨市场代理**按信息时点配对**（回移漏了、滞后表填错、同市场代理被误挪，三种破坏各自转红）。

**七条实现期决定**

1. **一个名字挂两种意思，必须拆开。** 旧的 `seam_jump` 是把漂移外推回代理起点的量（**预测**）；
   实测的接缝跳变是**观测**。现在拆成 `drift_extrapolation` 与 `measured_seam_jump`，报告里两个数都出现。
2. **实测接缝跳变天然很小，但它不是 0。** 缩放对齐之后，接缝那一步的涨跌 ≈ 代理自己那一天的一日收益
   （真实数据上约 0.03%/日）。写 0 等于把"算出来很小"说成"没有跳变"。
3. **代理序列与漂移拟合都过清洗**（第二轮审查第 5 条）：口径转调 `core.quality`，
   与引擎读入口**同一份实现**。对账仍用原始行 —— 清洗过的行已经把坏年份裁掉了，
   "哪一年对不上账"这个问题就问不出来了。
4. **拟合残差不再丢弃，但也不许冒充跟踪误差。** 漂移拟合的残差是**水平差**
   （累积的对数比），它的标准差乘 √252 没有统计含义 —— 实测同一组数据上，
   这样算出来的"跟踪误差"是 31.6%，而按日收益差算是 7.4%，差四倍。
   于是：残差标准差单独叫 `residual_deviation`（水平偏离幅度），
   跟踪误差只有**一个**来源 —— `core.risk_profile` 的日收益差标准差年化。
   一个名字挂两种东西，是这轮审查教给我们的最贵的一课（接缝那两个字段同理）。
5. **风险侧对照表只描述、不参与采纳决策。** 采纳门槛仍是漂移与预期接缝差两条；
   风险侧七项是"报告里必须看得见的东西"，不是新的准入门。
6. **算不出来给 `None`，不给 0。** 没有重叠日、样本太少、方差为 0 —— 一律 `None`。
   "算不出来"和"没有问题"是两回事。
7. **跨市场代理必须按信息时点对齐。** 美股 D 日的收盘要到北京时间 D+1 凌晨才产生，
   而 QDII ETF 在 D+1 日 15:00 收盘 —— 那一刻能拿到的最新美股收盘仍然是 D 日。
   按"同一天"配对，等于拿 ETF 当天收盘去比一个**还没发生**的美股收盘：
   实测纳指 QDII 的相关性只有 0.17、黄金 QDII 0.32。对齐之后分别是 0.63 与 0.66。
   解法不在指标层，而在**数据准备层** —— 跨市场代理的价格**回移一个交易会话**
   （日期标签不动，滞后量记在 `PROXY_INFO_LAG` 里），此后"同一天"的配对
   自动变成"当时已知"的配对，漂移拟合、接缝缩放、风险侧指标都省得各自再处理时点。
   对齐之后还暴露出一件真事：QDII 的**场内溢价**在美股暴跌时大幅扩张、把跌幅吃掉
   （2020-03-10/13/17 纳指代理 −6.8%/−9.6%/−12.0%，ETF 却 +4.8%/+1.3%/+2.2%），
   所以 QDII 的尾部相关性只有 0.07，远低于整体 0.63。这不是算错了，
   这正是"收益接近不等于风险接近"该被看见的东西。

**实测**：已采纳代理的跟踪误差、相关性、Beta、最大回撤差异由构建期现算，写进
`docs/report.json` 的 `proxy.candidates[*].risk_profile`；方法学段落用同一组数字说话。

### 交付记录（✅ 4c 已完成：汇率多币种对表与缺失显式报告）

**源码**

| 文件 | 做什么 |
|---|---|
| `src/vlab/core/currency.py` | 汇率表升级为**多币种对表**：按日期取值（O(log n) 索引）、每条汇率带**自己的日期**、超过 `STALE_AFTER_DAYS` 标 `STALE` 并给出滞后天数、跨币种走三角兑换并记下路径 |
| `src/vlab/engine.py` | `load_fx_table()` 读出缓存里**全部**货币对（文件名即货币对）；`ASSET_CURRENCY` **显式声明**每个标的的币种；`convert_to_base_currency()` —— **没有汇率的日子不进序列**；`load_series(..., fx_status=)` 把换算状态交出去 |
| `src/vlab/proxy.py` | 代理折算走同一张表；折不出来就**不折也不接**（以前按原价折） |
| `src/vlab/report.py` | 汇率事实扩成多币种对表 + 每个外币标的的换算状态；新增方法学段落（缺了多少天、用的哪条汇率、有多陈旧） |

**测试**：`tests/test_fx.py` —— 24 项。

**六条实现期决定**

1. **拿不到 ≠ 0 ≠ 1。** 没有汇率的那一天**没有本位币价格**：那一段不接进净值曲线
   （`align` 会用上一个已知价格补上，单位始终一致），并被记进状态表。
   以前那行 `if rate else px` 等于把"美元涨 3%"和"汇率变了 3%"当成同一件事，
   两种单位的价格被加在一起算收益。
2. **坏数据与缺失必须分开说。** 汇率为 0 不可能发生 → 是**坏数据**（跳过并计数），
   不是"这天没汇率"。两道闸：读文件时跳过，`FxRate` 领域模型自己也拒。
3. **币种要声明，不要猜。** `ASSET_CURRENCY` 是显式表；代码前缀（`us`/`sh`）只作
   **导入时的建议**，运行时不再拿前缀决定币种（没声明过的代码会被标 `currency_declared=False`）。
4. **汇率要带着自己的日期。** 前值填充的汇率必须报**它自己的日期**，否则
   "这个价格是几天的汇率"就成了猜的；超过 `STALE_AFTER_DAYS`（7 天）标 `STALE`，
   照用但把滞后天数记下来。
5. **`use_fx=False` 是显式的不换算。** 它是**对照实验**（汇率影响有多大），
   与"没有汇率缓存"（**缺数据**，必须报出来）是两回事。
6. **代理这一侧也走同一张表。** 美元代理折不出来就不接 —— 以前按原价折，
   于是代理段是一段美元价，接在人民币 ETF 后面：一次货币层面的造假。

**实测**：当前缓存里 **1 组货币对（USD/CNY，6633 点，2000-12-29 至 2026-11-27，来源 ecb）**，
8 个外币标的换算**没有一天缺汇率**，最陈旧的一条滞后 4 天；换算结果与旧口径**逐日相等**
（回测数字不变，对拍数据源不受影响）。数字由构建期现算，写进 `docs/report.json` 的 `fx`。

### 交付记录（✅ 4d 已完成：行级来源标记与第三种实验语义）

**源码**

| 文件 | 做什么 |
|---|---|
| `src/vlab/semantics.py`（新） | **实验语义**：可投（investable）/ 事后重建（reconstructed）/ 时点（point_in_time）。每种语义说清"允许哪些行进序列"，并各自带中英文说明；不认识的名字直接报错 |
| `src/vlab/core/provenance.py` | 补上行级来源的**汇总**：`summarize_lineage()` 把相邻同源合并成段，`lineage_counts()` 按来源计数 |
| `src/vlab/engine.py` | `load_series(..., semantics=)` **取代** `use_proxy` 开关；新增 `asset_lineage()` —— 每一行行情都带来源（真实行情 / 模型合成 / 代理拼接），规则只写一处 |
| `src/vlab/infrastructure/market_data/landing.py` | 落地层支持**逐行** provenance（`row_provenance`）：代理接上的那段与真实行情在库里分得开；写错的来源标记直接报错；标的、来源、报价在**同一个事务**里落（失败不留半个标的）；`replace=True` 支持**整段替换** |
| `src/vlab/application/market_data.py`（新） | 落地服务：把引擎算好的那一串价格落进库，返回一份落库摘要（每个标的多少条、每种来源多少条）。**不自己读缓存** —— 读缓存是引擎的活 |
| `src/vlab/cli.py` | 新增 `vlab land --db vlab.db [--semantics ...]`：引擎算哪一串就落哪一串，落完当场报来源分布 |
| `src/vlab/report.py` | 报告新增 `lineage`（逐资产的分段来源）与 `point_in_time`（两种语义各跑一遍）两段 + 方法学段落 |

**测试**：`tests/test_provenance.py` —— 32 项。关键的几条：语义名字写错就报错（不许静默退回默认）、
只有重建口径允许代理、默认口径逐字不变（今天的数字不许动）、
每一行的来源标记（代理段 / 真实段 / 合成段）、落地层逐行来源与错误标记被拒、
**被拒的落地不许在库里留下半个标的**（先问，再动）、方法学必须写出"长窗口是重建不是时点"；
落库这一段：**库里的价格与引擎算出来的逐行相等**、代理段落进去就是 `proxy`、
标的的原币进 `instruments.currency` 而报价的单位是本位币、
**重算之后不留上一代的残留行**、时点口径落不出代理行、`vlab land` 这条路真的落库、
**被拒的落地连"空壳标的"都不许留下**（建标的与落报价在同一个事务里）。

**七条实现期决定**

1. **一根 `use_proxy` 开关装不下这件事。** 那个开关在说"要不要用代理"，
   审查问的却是"这份回测**声称**是什么"。于是删掉开关，换成三种**实验语义**：
   可投 / 事后重建 / 时点。开关的名字终于和它管的东西对上了。
2. **不新增第三个窗口。** 时间窗口与数据可用性语义是**正交**的两件事。
   前端 `web/sandbox.js` 硬编码了 A/B 两个窗口，6376 项对拍与 `verify_site.py`
   也按两个窗口写死 —— 硬塞第三个窗口会把爆炸半径放大好几倍。
   语义在引擎与报告层生效，报告用**独立段落**呈现。
3. **代理的校准与准入都用了未来数据，所以时点口径不收代理行。**
   尺度锚 `scale = etf_px[trusted] / px_map[ref]` 用的是上市之后的价位，
   "这个代理合不合格"的判断也是事后做的 —— 两样都进不了时点口径。
4. **坏数据任何语义都不能用。** 与跟踪指数对不上账的那段（前复权伪影，
   年度收益差最大 +248pp）是**假数据**，裁掉就对了；裁掉的缺口由代理接上
   （如果语义允许），否则就诚实地空着。
5. **合成行三种语义都收，但必须单独计数。** 货币 ETF 的复利曲线与股息近似
   都是**事先写死的常量规则**，不依赖任何"后来才知道"的事实；
   但它们不是交易所原报价，来源必须标成 `synthetic` 并单独报数
   （当前 32115 行，占全部 94529 行的三分之一）。
6. **残留的后见要说清楚，差值是下界不是上界。** 即使在时点口径下，
   **裁掉坏数据段的边界**仍是事后才定的：今天知道 2009–2014 那段对不上账，
   可 2009 年当天并不知道。所以时点口径去掉的是**最大的一块**后见，
   报告里的差值是后见影响的**下界**。
7. **落库落的是引擎实际用的那一串，来源逐行写进去。** 代理的校准与拼接都在
   **本位币空间**完成，所以引擎算出来的那一串本来就是人民币 —— 落库落它，
   库里那一行与报告里那一行**逐行相等**，中间没有第二次换算，也就没有第二次口径。
   标的的原币另记在 `instruments.currency`，报价的单位记在 `market_quotes.currency`，
   两件事不混。行情是**派生数据**（缓存 + 引擎加工，随时能重算），
   所以刷新是**整段替换**：留着一代旧行，只会让"库里"和"报告里"对不上 ——
   有人查库拿到一个报告里已经没有的价格，却没人告诉他它过期了。
   账本才是不删东西的那张表。
   而且**建标的与落报价在同一个事务里**：一次被拒的落地不许在库里留下
   一个"有标的、没有报价"的空壳 —— 那东西查起来像真的，其实是残骸。

**实测**：当前缓存下 **94529 行行情**全部带来源标记 —— 真实行情 54787 行、
模型合成 32115 行、代理拼接 7627 行（4 个标的）。同一交易日历、同一窗口跑两遍：

| 窗口 | 事后重建口径 | 时点口径 | 差 |
|---|---|---|---|
| A（2019–至今） | 年化 +8.00%，最大回撤 −8.9% | 年化 +8.00%，最大回撤 −8.9% | 0.00pp（窗口 A 没有代理段） |
| B（2008–至今） | 年化 **+5.03%**，最大回撤 −10.1% | 年化 **+4.25%**，最大回撤 −9.7% | **−0.79pp** |

长窗口那个漂亮的 +5.03% 里，有 **0.79 个百分点**来自后见之明 —— 这就是
第二轮审查第 1 条要的那个数，现在它不再是一个说法，而是一个每次构建现算的数。

## 6. Phase 5 — 财富计算引擎

### 做什么

- 确定性计算引擎（纯函数：输入 = 账本快照 + 估值 + 汇率，输出 = 资产负债表/净资产）。
- 快照可复算：保存 `data_revision` + `calculation_version`，历史快照能被当时的输入重新验证。
- 双时间轴：`valid_at`（现实世界时间）与 `recorded_at`（系统获知时间）；
  提供 Actual Historical View（只用当时可得的数据）与 Restated Historical View（用后来补录的数据）。
- 变化归因：区分**市场变动**与**外部现金流**。
- 流动性、资产配置、多币种分布。

### 第二轮审查带进来的三件事（Phase 5 是它们的落点）

1. **连续账户状态（Account Model）** —— `walk_forward` 现在每 fold 用该参数
   **重跑完整历史**再切样本外，fold 之间继承的是"策略 B 在此前全部历史里的
   模拟结果"，而不是"策略 A 执行后留下的持仓"。实测边界日收益会被丢掉
   （+0.935% / −0.269% / +0.220% / +0.468%），量级不大，但**状态不连续**
   是大头，且没有正确值可对照。改法：只向前推一次状态，fold 之间继承持仓与现金。
   这是 INV-07 从"未钉住"变成"已钉住"的那一步。**✅ 已修（Phase 5c，见下方交付记录）**。
2. **显式策略决策契约（Strategy Model）** —— `engine.py:676` 的
   `weights_fn(...) or {}` 让 `None` 与 `{}` 结果完全相同（= 清仓）。
   改成显式的 `StrategyDecision`（HOLD / REBALANCE / LIQUIDATE）。
   **这是破坏性变更**，登记在第 9 节。**✅ 已修（Phase 5b，见下方交付记录）**。
3. **引擎入口校验** —— 价格非正、NaN/Inf、日期重复或逆序、长度不一致，
   现在要么静默通过、要么在深处抛 `IndexError`。实测零价 → 净值 `1.09e+20`；
   NaN → 被 `metrics.py:21-23` 静默删掉，**CAGR 报成 1.21e15、maxDD 报成 0.0**。
   改成入口就抛 `core.errors.ValidationError`；同时先补一条"数据体检"命令，
   把现存 `data/*.json` 里的脏点一次找出来（今天已知 `data/sh510880.json` 有 2 行），
   而不是让回测在半夜崩掉。**✅ 已修（Phase 5a，见下方交付记录）**。

Phase 5 的**正题**（账本侧确定性引擎、快照双时间轴、变化归因、Golden Test）
落在 **5d**，见下方交付记录。

### 口径细节

- 净资产 = Σ资产 − Σ负债，逐项带币种换算记录。
- 历史计算**不得用当前价格回填历史**，也不得用当前持仓算历史资产。
- 缺失估值**不填零**，标记为"未完成估值"。
- 房产与房贷**不得重复计入**。

### Gate

- Golden Test：规格书那组数据（现金 500,000 + 美股 ETF 100×100×7 + 港股 2000×50×0.9 + 房产 8,000,000 − 房贷 2,000,000）
  → 净资产 **6,660,000**（总资产 8,660,000）。测试**不得硬编码中间结果**，必须由输入推导。
  > **更正（2026-12-01，Phase 5d）**：这条 Gate 原先写的是 6,870,000 —— 那是**合计算错**
  > （多了 210,000）。输入是原始数据、合计是推导出来的，所以以输入为准；
  > 规格书 `docs/prd/V1_PRD.md` §7.1 与 `docs/methodology/NET_WORTH_CALCULATION.md` §10
  > 同一处错数已一并更正，并写明缘由。
- 同一 `data_revision` 重复计算，结果逐字节一致。
- 资产转移账户前后，家庭总资产相等。
- **分段与连续一致（INV-07）**：同一段历史的 walk-forward 结果与
  连续一次性回测，在同一条换仓边界上给出相同的持仓与现金。
- **回测侧与账本侧交叉对拍（INV-04）**：同一笔买卖，两个引擎算出的
  持仓与现金必须相同。

### 交付记录（✅ 5a 已完成：引擎入口校验与数据体检）

这一轮先做**三件里最独立的那一件**（引擎入口校验）—— 它不碰回测语义，
只保证"坏数据进不来"，所以可以单独交付、单独验收。

#### 源码

| 文件 | 改了什么 |
|---|---|
| `src/vlab/core/validation.py` | **新**：一套判定（`check_rows` / `check_series` / `check_matrix`）+ 两个入口（`validate_*` 抛 `ValidationError`）。问题分两类：**能裁掉的**（`HANDLED_KINDS`：非正价、NaN、单日跳变）与**裁不掉的**（`BLOCKING_KINDS`：日期重复/逆序/格式不对、行结构不对、长度对不上） |
| `src/vlab/metrics.py` | `_clean()` 不再把 NaN 悄悄丢掉（改抛 `ValidationError`），**0 保留不丢**（0 的意思是"归零了"）；新增 `_finite()` 给 `daily_returns` / `max_drawdown` / `drawdown_*` 用 |
| `src/vlab/engine.py` | `load_series()` 出口校验、`backtest()` 入口校验（矩阵 + 日期轴） |
| `src/vlab/infrastructure/market_data/doctor.py` | **新**：数据体检（扫缓存文件，报告脏点、引擎会裁掉多少天、哪些裁不掉） |
| `src/vlab/cli.py` | **新命令** `vlab doctor`（`--json` / `--strict`） |

#### 测试（`tests/test_validation.py`，28 项）

入口拒零价/NaN/负价/长度对不上；`None`（那天没报价）仍然合法；
指标层拒 NaN、保留 0；体检找得到脏点、说得清裁掉几天、把"裁不掉"的报成
挡住回测；**体检与入口用同一套判定**（体检说坏了，入口真的会拒）。

#### 六条实现期决定

1. **坏数据要在门口响，而不是在深处静默**。零价实测：买入价被
   `pxx_guard` 顶成 `1e-12` → 份额 `1e18` 量级 → 净值 `1.09e19`
   （实测）；NaN 实测：指标层把它丢掉 → 曲线少一段 → **CAGR 与最大回撤
   报出两个不可能同时为真的数**。两种都不是"崩溃"，是**假结果**。
2. **0 不许被当成缺失丢掉**。0 的意思是"归零了"；丢掉它等于假装那一段
   不存在，回撤会报成 0%（像"从没亏过"）。保留它，CAGR 才是 −100%。
3. **NaN 与 Inf 一律报错，不进指标层**。非有限数永远不是"算不出来"，
   它只说明上游递进来了坏数据。
4. **日期比对用解析出来的日期，不是字符串**。"2024/01/01" 与
   "2024-01-01" 是同一天（重复），拿字符串比大小会把先后判反。
5. **体检与入口必须用同一套判定**，否则会出现"体检说没问题、一跑就炸"。
6. **能裁掉的与裁不掉的要说清楚**。引擎读入口本来就会裁掉脏前缀 ——
   那不是错误，但"这一刀砍掉了多少天"必须被说出来（`vlab doctor`）。

#### 实测（`python3 -m vlab doctor`）

| 文件 | 行数 | 可用 | 引擎会裁掉 |
|---|---|---|---|
| `sh510880` | 4340 | 4338 | **2 天**（从 2009-01-16 起，2009-01-15 单日 ±65% 复权伪影） |
| `usIWM_OQ` | 5510 | 5400 | **110 天**（从 2005-06-10 起） |
| `usSLV_OQ` | 5178 | 4614 | **564 天**（从 2008-07-25 起） |
| 其余 19 个文件 | — | — | 0 |

体检结果：**22 个文件、3 个有问题、0 处裁不掉** → 退出码 0（回测不受影响）。
审查说的"`data/sh510880.json` 有 2 行"**属实** —— 那是两天 ±65% 的复权伪影，
不是坏价，所以旧的口径（只扫非正价）扫不出来。

#### 对照组实验（6 组，全部：基线绿 → 破坏后红 → 恢复后绿）

| 破坏 | 转红的测试 |
|---|---|
| 入口矩阵校验变成空操作 | 6 项 |
| 指标层又把 NaN 悄悄丢掉 | `test_a_nan_equity_is_refused` |
| 指标层的 NaN 闸（`_finite`）被拆掉 | `test_the_two_numbers_cannot_both_be_true` |
| 体检不报告引擎会裁掉多少天 | `test_the_doctor_says_how_many_days_the_engine_will_cut` |
| 体检把"裁不掉"的问题也算成可裁掉 | 3 项 |
| 日期重复检测被拆掉 | 5 项 |

### 交付记录（✅ 5b 已完成：显式决策契约）

审查的第二条成立：旧代码是 `normalize_weights(weights_fn(...) or {}, mat, i)` ——
一个 `or {}` 把**三件不同的事**压成了一件：「还没想好」（`None`）、
「现在不动」和「清仓」（`{}`）。结果就是**忘了写 return 的策略会变成清仓**，
而且引擎一声不吭。

#### 源码

| 文件 | 改了什么 |
|---|---|
| `src/vlab/core/decision.py` | **新**：`StrategyDecision`（HOLD / REBALANCE / LIQUIDATE 三个动作）+ `to_decision()` 翻译层（旧的字典写法保留一个版本，打 `FutureWarning`） |
| `src/vlab/core/__init__.py` | 导出决策契约 |
| `src/vlab/engine.py` | `backtest()` 按动作执行（不再靠 `or {}` 猜）；返回 `decision_counts`；`const_weights()` 改说新契约 |
| `src/vlab/strategies.py`、`src/vlab/momentum.py`、`examples/momentum_rotation.py` | 内置策略与示例改说新契约；**动量策略的预热期从"清仓"改成"不动"**（见下面第 4 条决定） |
| `src/vlab/validate.py`、`src/vlab/cli.py` | 自定义策略的签名与 `vlab validate` 的文案 |

#### 测试（`tests/test_decision.py`，30 项）

三个动作必须互不相等；`None` 被拒；旧字典写法还能用但会喊一声；
REBALANCE 必须带权重、HOLD/LIQUIDATE 必须不带；引擎真的听动作
（HOLD 不卖、LIQUIDATE 全卖、两者曲线必须不同）；内置策略说的是新契约；
动量预热期不再清仓。

#### 七条实现期决定

1. **一个名字只能挂一种量纲**。`REBALANCE` 必须带目标权重；
   `HOLD` / `LIQUIDATE` 必须不带 —— "再平衡到空"和"清仓"不是一件事，
   共用一个名字就等于把两件事混回去。
2. **`None` 直接报错，不猜**。"没想好"和"清仓"不能猜；猜错一次，
   就是一次无声的全仓卖出。旧写法（权重字典）**保留一个版本**并打
   `FutureWarning` —— 破坏性变更要有过渡期。
3. **HOLD 与 LIQUIDATE 必须能被区分**。所以断言要落在**成交记录**上，
   不是"净值比现金高"（涨行情里卖了也赚钱，那条断言是假的）。
4. **预热期是"不动"，不是"清仓"**。旧口径里预热期返回 `{}`，在旧的
   `or {}` 语义下等于清仓 —— 动量策略刚建仓就被清掉。现在预热期
   返回 `HOLD`。
5. **决策要计数**。`backtest()` 返回 `decision_counts`
   （hold / rebalance / liquidate 各多少次），这样"这一轮到底调了几次仓"
   是能回答的，而不是靠数成交记录猜。
6. **数字零漂移是硬要求**。26 个「窗口 × 策略」组合的
   CAGR / 最大回撤 / 夏普 / 期末净值与改动前**逐项相等**；
   6376 项前后端对拍不变；`vlab validate` 的输出与 README 里的
   引用块**逐字相同**。
7. **`reason` 不参与相等判断**（`compare=False`）。它是给人看的，
   不该让"带说明的决策"和"不带说明的决策"变成两个不同的东西 ——
   否则示例与库内实现就永远比不了。

#### 实测：数字一个没变

| 检查 | 结果 |
|---|---|
| 26 个「窗口 × 策略」组合的 cagr / maxdd / sharpe / final_eq | 与改动前基线**逐项相等**（差异 0 处） |
| `node scripts/parity_check.js --json` | `{"ok":true,"checks":6376,"failures":0}` |
| `vlab validate examples/momentum_rotation.py` | 与 README 引用块**逐字相同**（全样本年化 7.96% / 回撤 −46.52% / 夏普 0.48） |

#### 八组对照组实验（全部：基线绿 → 破坏后红 → 恢复后绿）

| 破坏 | 转红的测试 |
|---|---|
| `None` 被当成清仓 | `test_a_none_returning_strategy_is_refused`、`test_none_is_refused` |
| 旧字典写法被当成"不动"（不再调仓） | 3 项 |
| 去掉「REBALANCE 必须带权重」检查 | `test_a_rebalance_without_weights_is_refused` |
| 引擎把 HOLD 当清仓 | `test_a_hold_after_a_buy_keeps_the_position`、`test_hold_and_liquidate_are_not_the_same_thing` |
| 引擎把 LIQUIDATE 当不动 | `test_a_liquidate_sells_everything`、`test_hold_and_liquidate_are_not_the_same_thing` |
| 决策计数不记录 | 5 项 |
| 动量预热期回退成清仓 | `test_a_warm_up_strategy_holds_instead_of_liquidating` |
| 未知返回值当清仓（不报错） | `test_something_else_is_refused` |

> 补记：其中两组**第一版没转红** —— 因为当时的断言写错了地方
> （只看"净值比现金高"，涨行情里卖了也赚钱）。改成断言**成交记录**
> 并加了一条「HOLD 与 LIQUIDATE 的曲线必须不同」的硬守卫才钉得住。
> 教训还是那句：**守卫必须在退化数据下也钉得住。**

### 交付记录（✅ 5c 已完成：连续账户状态）

审查的第一条成立：早先的 `walk_forward()` 每折用该参数把**完整历史**重跑一遍再切段，
于是每折的起始仓位来自"该参数在全部历史里的模拟"，而不是上一折**真的执行完**留下
的持仓；拼接时又拿每折自己的第一天当归一化基准，**切换那天的涨跌被抹掉**。

#### 源码

| 文件 | 改了什么 |
|---|---|
| `src/vlab/core/account.py` | **新**：`AccountState` —— 现金 + 持仓（记的是**份额**）。不可变；负现金、非有限数、负份额、行情矩阵里没有的标的，一律 `ValidationError` |
| `src/vlab/core/__init__.py` | 导出 `AccountState` |
| `src/vlab/engine.py` | `backtest()` 新增 `initial_state`（拿这个账户开户）与 `trade_window`（**只有窗口内调仓与记账**，策略仍看得见完整历史）；返回 `final_state`（结束时那个账户） |
| `src/vlab/validate.py` | `walk_forward()` 改成**一个账户跨折连续**：每折接着上一折留下的持仓与现金往下走；拼接改成账户自己的净值路径 |

#### 测试（`tests/test_account.py`，28 项；另改写 `tests/test_validate.py` 里 3 项）

账户的值就是现金加持仓市值；负现金 / 负份额 / 非有限数被拒；引擎拿账户开户并把
账户还回来；调用方的账户不会被偷偷改掉；窗口之外不记不调仓，但**预热看得见**；
分段与连续**逐点相同**；walk-forward 的拼接就是一条连续账户的净值路径，每折把
账户交给下一折，边界日的涨跌**算在里面**。

改写的那 3 项旧测试编码的正是审查指出的毛病（"每折各自归一"和"样本外段等于完整
历史的切片"），所以它们必须跟着改 —— 不是为了让测试变绿，是让测试**说真话**。

#### 七条实现期决定

1. **账户状态是一等公民，不是 `walk_forward` 的内部变量**。放在
   `core/account.py`（纯标准库，不依赖任何一层），引擎收它、引擎还它。
2. **持仓记份额，不记市值**。市值随行情变；把市值写进"上一段的状态"，等于把
   今天的判断伪装成昨天的结果。
3. **窗口只管记账，不管视野**。`trade_window` 之外不调仓、不计息、不记账，但
   策略被问到时**仍看得见完整历史** —— 预热不丢。这正是早先版本"跑完整历史再
   切段"想解决的问题，现在用窗口解决，不必再切矩阵。
4. **拼接必须是账户自己的净值路径**。各段用绝对净值首尾相接，最后整体除以起始
   资金 —— 而不是每段各自归一为 1.0 再相乘。
5. **边界日的涨跌要算进去**。每段的第一天不再拿自己的净值当基准，而是从上一段
   结束时的账户接着算。
6. **起始账户带的标的必须在行情矩阵里**，否则调仓时会变成一句莫名其妙的
   `KeyError`；这里说清楚。
7. **walk-forward 的数字会变，这不是回归**。旧口径每段带着"用样本内历史模拟出来的
   仓位"，新口径是真的从上一折的账户接着走 —— 两者本来就不是一回事。

#### 实测（真数据：窗口 B 2008-07-01 → 2026-11-27，动量策略 lookback ∈ {20,60,120}，4 折）

| 口径 | 年化 | 最大回撤 | 夏普 | 累计净值 |
|---|---|---|---|---|
| 旧（每折各自归一） | 7.98% | −28.49% | 0.514 | 2.331 |
| **新（一个账户连续）** | **7.43%** | −28.49% | 0.469 | **2.074** |

差：年化 **−0.55pp**、累计净值 **−0.257**。旧口径凭空多出来的那 0.257，就是
**切换那天的涨跌被丢掉**攒出来的 —— 方向取决于那天是涨是跌（本次是丢掉了正收益）。

折起点净值：**1.000 / 1.517 / 2.214 / 2.182** —— 不再每折从 1.0 重新开始。

> 诚实说明：上表的"旧口径"是本轮用**同一份代码**把拼接改回"每折各自归一"复算出来的，
> 不是从旧版本跑出来的存档数字。旧的 `walk_forward` 没有专门的存档口径可比。

#### 七组对照组实验（全部：基线绿 → 破坏后红 → 恢复后绿）

| 破坏 | 转红的测试 |
|---|---|
| 账户不拒绝负现金 | `test_negative_cash_is_refused` |
| 引擎不认传入的起始账户 | 8 项（含 `test_the_initial_state_opens_the_account`） |
| 引擎不把账户还回来（`final_state` 返回 `None`） | 10 项 |
| 窗口之外也照记照调仓 | 8 项（含 `test_no_trade_outside_the_window`） |
| 每折都从现金重新开始 | 4 项（含 `test_each_fold_hands_the_account_to_the_next`） |
| 拼接回到"每折各自归一" | 4 项（含 `test_the_composite_is_one_account_path`） |
| 倒序的窗口不报错 | `test_a_backwards_window_is_refused` |

### 交付记录（✅ 5d 已完成：账本侧确定性引擎 + 双时间轴 + 变化归因 + Golden Test）

这一轮把 Phase 5 的另一半补上：**净资产不再是文档里的公式，而是代码里的函数**。
输入 = 账本（交易 / 资产 / 负债 / 估值 / 汇率），输出 = 一张能逐字节复算的资产负债表 + 一份可回溯的快照。

#### 源码

| 文件 | 改了什么 |
|---|---|
| `src/vlab/domains/wealth/valuation.py` | **新**：确定性净资产引擎（纯函数，不碰数据库）。`compute_balance_sheet(ValuationInput) -> BalanceSheet`；口径版本 `wealth-1`；缺估值 → 记"未完成估值"，缺汇率 → 记"缺汇率"，两者都**不填零**；房产与房贷重复计入直接报错。 |
| `src/vlab/domains/wealth/timeline.py` | **新**：双时间轴。`select_fact(facts, as_of, known_at)` 给出 Actual（只用当时已知的）与 Restated（用今天补录的）两个视图；跨方法人工 > 行情 > 模型。 |
| `src/vlab/domains/wealth/attribution.py` | **新**：变化归因。Δ净资产 = 市场变动 + 外部现金流 + 残差；买卖本身**不计成**市场变动。 |
| `src/vlab/application/wealth.py` | **新**：装配层。读账本 → 组装输入 → 算 → 落快照（带 `data_revision` + `calculation_version`）；另有 `ledger_cash()` / `cash_check()`（两份现金证据的核对）与 `restatements()`（重述报告）。 |
| `src/vlab/domains/wealth/models.py` | `BalanceSheet` 增加 `linked_liabilities`（抵押关联 `{资产: 负债}`）——读者要看得见"这笔房贷抵的是这套房"。 |
| `src/vlab/domains/wealth/__init__.py`、`src/vlab/application/__init__.py` | 导出。 |

#### 测试（`tests/test_wealth_engine.py`，47 项，10 个类）

| 类 | 项数 | 钉住什么 |
|---|---|---|
| `TestTheGoldenBaseline` | 6 | 规格书那组数据推出来的净资产；每行都写明用了哪条汇率；规格书旧数字算错 210,000 的事实与两份文档的更正 |
| `TestTheEngineRefusesToGuess` | 6 | 缺估值不填零、缺汇率不填零、房产房贷不重复计入、负现金被拒、未知口径被拒 |
| `TestTheTwoTimeAxes` | 6 | 当时的视图 / 今天的视图 / 两者差额可算；未来的估值不回填历史；人工估值不被自动估值覆盖；没有候选就是 `None` |
| `TestTheAttribution` | 6 | 纯持有=全是市场；买入不算市场给的钱；卖在更高价；外部现金流不算市场；手续费落残差；**残差不许被强行归零** |
| `TestTheServiceReadsTheLedger` | 6 | 服务层真读账本；未估值的资产、负债都在清单里；未来的估值与未来的汇率都不回填历史 |
| `TestTheCashIsCountedOnce` | 6 | 现金只占一行；两份现金证据的核对；缺估值的现金要被点名；漏记的流水要被点名；载荷带核对结果 |
| `TestTheBacktestAndTheLedgerAgree` | 2 | 同一笔买卖，回测侧与账本侧算出的现金与份额相同（INV-04 交叉对拍） |
| `TestTheHouseholdTotalSurvivesAMove` | 2 | 资产在账户间搬家，家庭总资产不变；现金在账户间搬运，家庭总额不变 |
| `TestTheSameInputGivesTheSameAnswer` | 5 | 同一输入逐字节一致；`data_revision` 相同；换汇率 = 换版本；重复落快照不重复；快照带版本号 |
| `TestTheServiceShowsTheRestatements` | 2 | 后来补录的估值在报告里显示为重述；当时的视图用旧数字 |

#### 九条实现期决定

1. **现金只算一次（Design 2）** —— 账本里"银行存款"是**一条 `asset_type="cash"` 的资产**，
   金额来自估值；流水算出的现金是**另一份证据**，只用来核对，不进合计。
   *为什么*：口径文档 §2 的主公式里没有现金项，§10 的 Golden 表把"银行存款 500,000"
   写成**一行资产**；如果两份都算，同一笔钱会被计两次。
   *另一种做法（"以流水为准"）被否掉了*：那样会把现金资产的估值**静默丢掉**——
   没有流水时钱从表上消失，而且"未完成估值"清单是空的，缺口看不见。
2. **两份现金对不上要点名，不许悄悄取一个** —— `cash_check()` 按币种给出差额；
   常见成因三种：现金资产没估值 / 流水漏记 / 估值过期。
3. **缺估值不填零、缺汇率不填零** —— 都进"未完成估值"清单（带原因），
   但**不计入合计**。宁可少算，不可假装算过。
4. **房产与房贷不得重复计入** —— 资产的金额口径只能是毛值（`gross`）；
   已是净值（`net`）又关联了一笔在册负债 → 直接报错，不静默扣两次。
5. **快照 id 是算出来的，不是随机数** —— `snap:<家庭>:<日期>:<版本指纹前 12 位>`；
   同一份输入重复保存是同一行，不会滚出一堆重复快照。
6. **输入指纹必须覆盖汇率** —— 同样一笔账、换个汇率，结果不同就是不同的版本；
   指纹里含实际用到的那些汇率行。
7. **汇率有三道日期闸门** —— 仓储层 SQL 按 `rate_date <= as_of` 过滤；
   核心汇率表按日期二分；服务层再显式检查一次 `rate_date <= as_of`。
   未来的汇率**不许回填历史**。
8. **买卖不算市场变动** —— 归因先把买卖金额摘出去，剩下的才是市场给的；
   手续费与漏记的交易落进**残差**，残差**不强行归零**（强行归零等于把差额藏起来）。
9. **规格书的 Golden 数字算错了，以输入为准** —— 原写净资产 6,870,000，
   实际由输入推出是 **6,660,000**（多了 210,000）。输入是原始数据、合计是推导出来的，
   所以改的是合计，不是输入；两份文档原地写明更正。

#### Gate 逐条结论

| Gate | 结论 | 钉在哪 |
|---|---|---|
| Golden Test：规格书那组数据 → 净资产 6,660,000，且**不得硬编码中间结果** | ✅ | `TestTheGoldenBaseline`（合计由输入推导，逐项都能对回输入） |
| 同一 `data_revision` 重复计算逐字节一致 | ✅ | `TestTheSameInputGivesTheSameAnswer` |
| 资产转移账户前后，家庭总资产相等 | ✅ | `TestTheHouseholdTotalSurvivesAMove`（搬资产 / 搬现金两项） |
| 分段与连续一致（INV-07） | ✅ 5c | `tests/test_account.py`、`tests/test_validate.py` |
| 回测侧与账本侧交叉对拍（INV-04） | ✅ | `TestTheBacktestAndTheLedgerAgree` |

#### 实测

**Golden**：现金 500,000 + 美股 ETF 100×100×7（= 70,000）+ 港股 2,000×50×0.9（= 90,000）
+ 房产 8,000,000 → 总资产 **8,660,000**；房贷 2,000,000 → 净资产 **6,660,000**。
每一条资产行都带自己用的汇率（7.0 / 0.9 / 1.0）。

**交叉对拍**：回测引擎按 100 万本金、20 元价格买入 → 花了 995,000（scale 0.995），
持有 49,750 股，剩现金 5,000。账本里记**同一笔**买卖后：
`ledger_cash()["CNY"] == final_state.cash`、`rebuild_holdings()` 算出的份额 == 引擎的份额。
把第二个家庭只存 90 万再记同一笔买卖：份额一样、现金差 10 万 —— 对拍不是空转。

**现金核对**：把现金资产的估值去掉 → 差额 `{"CNY": "-500000"}`，并且这条资产进了
"未完成估值"清单；把流水少记 10 万 → 差额 `{"CNY": "-200000"}`。

> 诚实说明：以上数字全部来自本轮新写的测试与脚本，**没有一条是沿用旧口径的存档数字**。
> 规格书的 6,870,000 是**从来没有被任何实现代码核对过**的文档数字（自 PRD 首次提交
> `6f7b880` 起就在仓库里），本轮是第一次真正把它算出来。

#### 十三组对照组实验（全部：基线绿 → 破坏后红 → 恢复后绿）

| 破坏 | 转红的测试 |
|---|---|
| 缺估值当 0 填进去 | `test_an_asset_without_a_valuation_is_listed`、`test_a_cash_asset_without_a_valuation_is_named` |
| 缺汇率兜底成 1 | `test_a_missing_rate_is_listed_not_zeroed`（另带红 `test_a_future_rate_does_not_fill_in_the_past`） |
| 房产房贷重复计入不报错 | `test_a_property_and_its_mortgage_cannot_be_counted_twice` |
| 现金算两遍 | `test_the_net_worth_comes_from_cash_assets_and_liabilities`、`test_the_cash_asset_is_the_only_cash_line`（另带红 4 项） |
| 没记余额的负债被静默填 0 | `test_a_liability_without_a_balance_is_listed` |
| 双时间轴的"当时视图"用了今天的估值 | `test_the_actual_view_uses_the_old_number`、`test_a_later_revision_shows_up_as_a_restatement`（另带红 2 项） |
| 变化归因把买卖算成市场变动 | `test_buying_is_not_the_market_giving_us_money`（另带红 `test_selling_at_a_higher_price_keeps_the_gain`） |
| 指纹每次都不一样（重复计算不再幂等） | `test_saving_the_same_snapshot_twice_does_not_duplicate_it`、`test_the_data_revision_is_the_same_for_the_same_input` |
| 指纹不覆盖汇率 | `test_a_different_rate_is_a_different_revision` |
| 账本现金不从流水算 | `test_the_ledger_cash_comes_from_the_transactions`、`test_the_same_buy_gives_the_same_cash_and_the_same_shares`（另带红 5 项） |
| 汇率不看日期（**三道闸门全破**） | `test_a_future_rate_does_not_fill_in_the_past` |
| 账户间搬运被当成收入 | `test_moving_cash_between_accounts_does_not_change_the_household_total` |
| 只算主账户（资产搬到另一个账户就从表上消失） | `test_moving_an_asset_to_another_account_does_not_change_the_total`（另带红 1 项） |

#### 还差什么

- **Phase 6 之前**：账本侧引擎只接了资产、负债、现金、估值、汇率、流水；
  流动性、多币种分布这两项 Phase 5 清单里的内容还没有对应实现（Phase 6 的看板需要它们）。
  > **Phase 6 现状**：Phase 6 的看板（账本视图）**没有假装**流动性与多币种分布已经算好 ——
  > 账本视图按已有能力显示持仓、负债、估值与**逐币种现金核对**（有差额就把差额和可能原因写出来），
  > 流动性与多币种分布仍是**未实现**，登记在 Phase 7。
- `holdout()` 与 `walk_forward()` 的语义差别仍然存在（5c 已写明，本轮未动）。
- 账本侧的**变化归因**目前是纯函数（输入两组持仓标记），还没接上"从上一份快照自动取基线"的流水线。

## 7. Phase 6 — 本地 Web 应用

> **2026-12-01 修订**：本节原写"前端**不引入框架**"，已被用户拍板推翻 ——
> 前端改用 React 组件化（见 [ADR-008](../decisions/ADR-008-react-frontend.md)）。
> 下文按实际交付改写；被推翻的那一条保留在 §9 破坏性变更清单里。

### 做什么

- `src/vlab/web/api_v1.py` 扩展 `/api/v1` 命名空间：
  wealth/overview、wealth/balance-sheet、wealth/history、accounts、assets、assets/{id}/valuations、
  liabilities、imports/preview、imports/commit、imports/{id}、market-data/refresh、market-data/status、
  wealth/snapshots、backup/export。
  另加三个支撑端点：`GET /api/v1/health`（接口自检）、`GET /api/v1/session`（取写令牌）、
  `GET|POST /api/v1/households`（家庭是所有账本数据的归属根，没有它整棵树挂不上）。
- 统一 JSON 响应、错误码、输入校验；写操作事务化 + 审计；大导入异步 job。
- 前端：把 `index.html` 拆成 Dashboard / Ledger / Import Center / Data Center / Settings 视图，
  **改用 React 组件化**（React 19 + esbuild，见 ADR-008），沿用现有 SVG 图表原语与 i18n 机制；
  新增客户端状态持久化（localStorage）。
- Dashboard 增加 **Data Confidence** 区域：每类数据的来源、状态、最近更新时间。

### 关键决策（Phase 6 定稿）

| 决策 | 理由 |
|---|---|
| 前端用 React 19 + esbuild，运行时仍是纯静态文件 | 四个新视图用字符串拼接撑不住；组件化 + 单一 reducer 消除"改了数据忘了重绘" |
| 依赖定位改为「本地优先 + Python 侧零第三方运行时依赖」 | `pyproject.toml` 的 `dependencies = []` 一字未改；npm 只在构建期存在 |
| 回测内核 `src/vlab/web/sandbox.js` 保持无框架纯模块 | 双引擎对拍逐位验证它；框架化会让对拍失去意义 |
| 保留同一套 DOM 契约（`.panel` / `#sandbox` / `.sb-asset` / `table.dt` / `window.VLAB_STATE` …） | 既有 E2E 与 6376 项对拍是"陌生人视角"的守卫，不能因为换框架而失效 |
| 构建产物落在 `src/vlab/web/`，随 wheel 发布 | package-data 只能收包目录内文件；`pip install vlab` 必须自带前端 |
| `BUILD_INFO.json` 不含时间戳 + CI 用 `git diff --exit-code` 重建 | 含时间戳则每次构建都产生 diff，"产物可由源码复现"永远证明不了 |
| 报告读取改成运行时降级（`api/report` → `report.json` → `data.js`） | 旧做法在构建期替换 HTML 里的 `fetch("api/report"` 字符串；那段逻辑进 minify bundle 后太脆 |
| 前端指纹编进 bundle（`window.VLAB_BUILD.src_hash`） | 让**不装 node** 的 CI 也能查出"改了源码忘了重新打包" |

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
- **（新增）** 同一份 React bundle 在三种宿主下都能跑起来：本地后端、静态站（无 `/api`）、
  `file://` 双击打开 —— 因为前端现在是**运行时**决定去哪里取报告，不是构建期改字符串。
- **（新增）** 入库的 bundle 能在干净机器上由源码逐字节复现（CI `frontend-build` job）。

### Gate 结果（2026-12-01 实测）

| Gate | 怎么验的 | 结果 |
|---|---|---|
| 默认启动后外部网卡访问被拒 | 在 8801 端口起实例，`lsof` 看监听地址 + 用本机 LAN IP `192.168.50.103` 请求 | ✅ 只监听 `127.0.0.1`；LAN IP 请求被拒 |
| 未授权写接口 401/403 | `POST /api/v1/households` 不带 `X-VLAB-Token` | ✅ 401 `{"ok":false,"error":{"code":"unauthorized"}}`；带对令牌 → 200 |
| CORS 只允许同源 | 分别带 `Origin: http://evil.example` 与同源 Origin | ✅ 跨源**一个 CORS 头都不回**；同源回 ACAO + `Vary: Origin` |
| 同一份 bundle 三种宿主 | `browser_check.js`（静态站）/ `backend_check.js`（本地后端）/ `mobile_check.js`（`file://`） | ✅ 三种都跑通；静态站沙盒走纯前端、后端模式走后端引擎 |
| bundle 可由源码逐字节复现 | CI `frontend-build` job：`npm ci && npm run build && git diff --exit-code` | ✅ `BUILD_INFO.json` 不含时间戳；`check_site_artifacts.py` 用前端指纹比对 |
| 移动端无横向溢出 | `mobile_check.js` 逐个视图断言 `scrollWidth - clientWidth <= 2` | ✅ 5 个视图均 0px |
| 全量回归 | `python3 -m unittest discover -s tests` | ✅ **753 个测试全过** |
| 双引擎对拍不变 | `parity_fixture.py --from-docs` → `parity_check.js` → `check_parity_count.py --skip-regen` | ✅ **6376 项断言逐项一致**，一条没少 |

> **对拍条数为什么还是 6376**：React 迁移**没有碰计算内核**（`src/vlab/web/sandbox.js` 一个字节没动），
> 所以对拍条数应当与 Phase 5 完全相同。实测一致，说明"换前端"没有偷偷换口径。

## 8. Phase 7 — 加固与发布

### 8.1 本轮已做（2026-12-02，加固部分）

用户把范围划成"**只做加固，不碰发布**"，所以下面这四件做完了，**发布一件没做**。

| 项 | 状态 | 落点 |
|---|---|---|
| 负债份额这个已知缺陷 | ✅ 已修 | `Liability` 进领域模型 → 迁移 3 加列 → 仓储读写 → `application/wealth.py` 传份额 → `POST /api/v1/liabilities` 接受真实份额（不再 400）→ 前端提示改口径 |
| 全量回归 | ✅ 全量测试全绿 | `python3 -m unittest discover -s tests`（具体条数由 README 现算，这里不手抄 —— 手抄的数一定会漂） |
| 迁移测试 | ✅ | `tests/test_persistence.py::TestUpgradingAnOldDatabase`（老库 → 新库升级路径 + 与全新库逐表等价） |
| 恢复测试 | ✅ | `tests/test_persistence.py::TestBackupAndRestore`（恢复后**逐行内容**一致，不只是行数一致） |
| 性能（1 万条交易常规查询 < 1s） | ✅ 实测 0.05–0.14s | `tests/test_performance.py`（7 条，带前置条件防止空跑） |
| 安全测试 | ✅ 27 条 | `tests/test_security.py`（路径穿越 / CSV 注入 / HTML 注入 / 绑定地址 / 权限 / 写守卫 五组） |
| 版本号漂移 | ⚠️ **只加断言，不改数字** | `tests/test_docs.py::TestTheVersionNumberIsNotDrifting`：一致就放行，不一致就要求两个数字都登记在 §9 |

### 8.2 还没做（**发布，需要用户点头**）

- **PyPI 发布**：需要 Aaron 的 API token。没有 token 不执行。
- **社区投放**：需要真实登录态与 karma。投放稿（`docs/REDDIT_HN.md`）已就位但**不代发**。
- **版本号发布**：`1.2.0`（财富域）与 `1.1.x`（纯回测修复）可分开；改版本号本身也是发布动作。

## 9. 破坏性变更清单（提前登记，避免中途 surprises）

| # | 变更 | 影响面 | 缓解 |
|---|---|---|---|
| 1 | `server.py` 默认 host 改 `127.0.0.1` | 现有用户的 `vlab serve` 行为 | 保留 `--host 0.0.0.0` 显式选项 + 启动横幅提示 |
| 2 | 新增 CORS 收紧 | 跨源调用面板的用法 | 面板本来就同源；如有外部调用需显式 `--allow-origin` |
| 3 | 行情缓存从 JSON 文件迁到 SQLite | `data/*.json` 不再是权威源 | 保留只读 JSON 导出兼容；迁移脚本一次性导入 |
| 4 | `engine.month_ends` / 窗口右端等语义已在 0ac2f1b 变更 | 窗口 B 的 CAGR/差距数字变化 | 已在 `docs/REVIEW_RESPONSE.md` 与投放稿同步 |
| 5 | 新增 `vlab.core` / `vlab.domains` / `vlab.infrastructure` 包 | import 路径 | 老模块**不搬家**，不破坏 14 处直接子模块导入 |
| 6 | 交易不可物理删除（改冲正） | 若已有用户手工删过 | 当前无外部用户，无迁移负担 |
| 7 | 版本号从 `1.1.1` 提到 `1.2.0` | `__init__.py` 现在写 `1.0.0`，`pyproject.toml` 写 `1.1.1`，两者不一致 | 顺手修 §6.6 的漂移，并加 CI 断言两者一致。**Phase 7 只加了断言**（`tests/test_docs.py::TestTheVersionNumberIsNotDrifting`：一致就放行，不一致就要求两个数字都在本文登记）；**数字本身没动** —— 改版本号是发布动作，要用户点头 |
| 8 | `engine.backtest()` 入口加校验（价格非正 / NaN / Inf / 日期重复或逆序 / 长度不一致 → 抛 `ValidationError`） | 以前静默通过的数据现在会报错 | 先补"数据体检"命令把现存脏点找出来（今天已知 `data/sh510880.json` 有 2 行）；错误信息写明是哪个字段、哪一天 |
| 9 | `weights_fn` 改为返回显式 `StrategyDecision`（HOLD / REBALANCE / LIQUIDATE） | `None` 与 `{}` 现在含义相同（= 清仓） | 保留旧签名一个版本并打弃用警告；`HOLD` 与 `LIQUIDATE` 显式分开 |
| 10 | 代理段也过清洗 + 行情改走 `market_quotes` 行级入库 | `data/*.json` 不再是权威源；代理行的 provenance 首次可查 | 保留只读 JSON 导出；旧 JSON 导入 `market_quotes` 的一次性脚本 |
| 11 | 规格书与口径文档的 Golden 合计更正：总资产 8,870,000 → **8,660,000**，净资产 6,870,000 → **6,660,000** | 任何按旧数断言的人（数量不多，但会以为自己没错） | **输入一个没动**（现金 500,000 + 100×100×7 + 2000×50×0.9 + 8,000,000 − 2,000,000）；合计是推导出来的，推导结果是 6,660,000；两份文档原地写明更正缘由；测试钉住更正后的数字 |
| 12 | **前端从原生 JS 单文件迁到 React 组件化**（[ADR-008](../decisions/ADR-008-react-frontend.md)） | ① 改前端要会 JSX；② **构建需要 Node**（`npm install && npm run build`）；③ `src/vlab/web/index.html` 从"手写源码"变成"构建产物"（真正的源码在 `webapp/src/index.html`）；④ bundle 约 350 KB（老实现内联在 HTML 里）；⑤ 仓库里多出一份入库的构建产物 | ① 边界写清楚：**回测内核 `sandbox.js` 仍是纯 JS**；② **wheel 自带已构建好的前端** —— 只跑回测的 Python 用户**不需要 Node**；③ 构建产物与源码同一 commit，CI `frontend-build` job 用 `git diff --exit-code` 守住；④ `verify_site.py` 与 `check_site_artifacts.py` 校验产物与源码对得上（含 `src_hash` 指纹） |
| 13 | **依赖定位从"零第三方依赖"改为"Python 侧零第三方运行时依赖"**（ADR-001 决策 4 + ADR-008） | 任何按"整个仓库零依赖"判断的人 | `pyproject.toml` 的 `dependencies = []` **不变**，CI `package` job 仍校验 wheel 无第三方运行时依赖；npm 依赖只在构建期。ADR-001 与 README 里都写明了这条变化 |
| 14 | **`scripts/build_site.py` 不再做构建期字符串替换**（旧：`fetch("api/report"` → `fetch("report.json"`） | 任何依赖"构建产物里一定写着 `fetch("report.json"`"的检查 | 改成**运行时降级**（`api/report` → `report.json` → `data.js`）；`verify_site.py` 的对应检查改为查 `app.js` 里三个路径是否都在 + 查源码 `webapp/src/lib/loadReport.js` 的兜底逻辑 |
| 15 | **`/api/v1/*` 走本地令牌**（写操作要 `X-VLAB-Token`；令牌来自 `VLAB_LOCAL_TOKEN` 环境变量，或进程启动时随机生成并打印在启动横幅） | 任何直接调 `/api/v1` 写接口的脚本 | 令牌在启动横幅里，`GET /api/v1/session` 可取；前端自动带上。**读接口保持开放** |
| 16 | **CORS 收紧为同源**（不再无条件发 `Access-Control-Allow-Origin: *`） | 跨源调用面板的老用法 | 面板本来就同源；确有跨源需求的显式 `--allow-origin`（见第 2 条） |
| 17 | **负债支持按份额持有**（`Liability` 新增 `ownership_ratio`，迁移 3 给 `liabilities` 表加列） | 以前负债一律按 100% 入账；现在能表达「联名房贷只算你那一部分」 | 老库自动升级（`ALTER TABLE` 幂等）；新库走迁移 3；`ownership_ratio` 默认 `'1'`，**存量行为不变**；引擎侧 `LiabilityBalance` 本来就有份额能力，改的是接线不是算法 |
| 18 | **`GET /api/rebuild` 现在要令牌** | 以前任何网页放个 `<img src="http://127.0.0.1:8765/api/rebuild">` 就能让本机去抓行情、重写报告 | 写操作统一要 `X-VLAB-Token`（前端自动带）；这条路由有写盘副作用，跟 `/api/sandbox`（只算不写）不是一回事 |
| 19 | **`GET /api/v1/session` 只把写令牌发给回环地址** | 以前任何能连到本机端口的人 `curl` 一下就拿到写令牌 | 非回环来源 → 403；同源浏览器面板不受影响 |
| 20 | **行情代码必须过白名单**（`datasource.cache_key`） | 以前 `market-data/refresh` 的 code 会拼进落盘路径（`.` 被换掉、`/` 没换） | 非法字符（`/` `..` 等）→ 400；合法代码行为不变 |
| 21 | **账本与备份文件权限 0600** | 以前 `.db` 文件建出来是 0644，同机任何用户可读整个账本 | 建库/打开时收权限；`-wal` `-shm` 边车一并收 |
| 22 | **404 与备份导出不再回显本机绝对路径** | 以前 404 响应体里带服务端的绝对路径，备份导出的 JSON 里带数据库绝对路径 | 只回文件名；静态文件白名单本来就是固定文件名，不受影响 |

> **第 9 条已落地（Phase 5b）**：旧的字典写法仍可用（打 `FutureWarning`），
> `None` 改为直接报错；`HOLD` / `LIQUIDATE` / `REBALANCE` 三者显式分开。
> 数字零漂移（26 组指标逐项相同、6376 项对拍不变）。

## 9.1 第二轮外部审查带进来的待办（本轮只回应，未实现）

> 完整的逐条回应见 [`docs/REVIEW_RESPONSE.md` 第十一节](../REVIEW_RESPONSE.md)，
> 审查原文逐字保存在 [`docs/REVIEW_ROUND2.md`](../REVIEW_ROUND2.md)。
> 下表只列**要改代码**的部分；纯文档的部分（成熟度评分、命名、优先级讨论）见回应正文。

| 审查条目 | 判定 | 落在哪 | 状态 |
|---|---|---|---|
| 1 代理前视（事后校准 + 用未来价格标定历史） | 成立 | Phase 4（行级 provenance）+ Phase 4/5（Point-in-time 语义） | ✅ 4d 已修（长窗口后见差 −0.79pp，现算现报） |
| 2 walk-forward 不是连续账户模拟 | 成立 | Phase 5（Account Model） | ✅ 5c 已修（一个账户跨折连续，边界日收益不再丢） |
| 3 截断改调仓日 | 已修（`0ac2f1b`） | — | ✅ |
| 4 缓存可被不完整历史覆盖 | 成立 | Phase 4（ADR-006 三道闸） | ⬜ |
| 5 代理绕过清洗管道 | 成立 | Phase 4（清洗照做 + provenance 另记） | ✅ 4b 已修 |
| 6 代理质量指标不足（7 项全缺） | 成立 | Phase 4（跟踪误差最便宜 → 实测接缝跳变 → 尾部相关/下行 Beta）；跨市场代理另按信息时点对齐 | ✅ 4b 已修 |
| 7 可投起点用了含代理的矩阵 | 成立 | **本轮已修**（`windows.investable_start()`，走真实行情） | ✅ |
| 8 房产口径不统一（终值/机会成本/利率/研究期累计/三种问题/求根无解） | 4 成立 + 1 部分 + 1 不成立 | Phase 6（先做"求根无解要诚实渲染"） | ✅ Phase 6（三个盈亏平衡指标无解时渲染 `—`，不编数；React 版与老实现一致） |
| 9 引擎缺输入契约（负价/NaN/日期/杠杆/`None` 语义） | 成立（"权重不归一化"那半不成立） | Phase 5（入口校验 + `StrategyDecision`） | ✅ 5a（入口校验 + 数据体检）/ ✅ 5b（`StrategyDecision` 显式契约） |
| 10 缺资金路径审计 | 成立（Phase 2 已铺地基） | Phase 3（写入 AuditEvent）+ Phase 5（Signal/Order/Fill） | ⬜ |
| 四个基础模型（Market/Account/Strategy/Experiment） | 采纳 | Phase 4/5 | 🟡（Account ✅ 5c、Strategy ✅ 5b；Market ✅ 4d，Experiment ⬜） |
| 反证引擎 `vlab.falsify` | 方向采纳，现在不做 | Phase 6+（十类实验里有六类的前提还不成立） | ⬜ |
| 零依赖边界分层 | 采纳；"独立工具做测试 Oracle"今天就落地 | Phase 4/5（CI 加独立依赖的交叉校验 job） | ⬜ |
| 系统不变量（八条来自审查，Phase 5b 新增第九条） | 采纳 | `docs/INVARIANTS.md` 已落地；INV-09（决策契约）✅ Phase 5b、INV-07（连续账户）✅ Phase 5c、INV-04（回测↔账本交叉对拍）✅ Phase 5d | 🟡 |
| 文档过重 | 成立 | `docs/README.md` 索引已落地；README 瘦身 Phase 6 | 🟡 |
| 主题定名 "vlab 2.0 — From Backtest to Evidence" | 方向采纳，命名暂缓 | 等 Phase 5 的 API 冻结 | ⬜ |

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

