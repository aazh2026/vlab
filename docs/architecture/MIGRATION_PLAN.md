# vlab V1.0 迁移计划（Phase 0 → Phase 7）

> 配套文档：[`CODEBASE_ASSESSMENT.md`](CODEBASE_ASSESSMENT.md)（现状盘点）、
> [`SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md)、[`MODULE_BOUNDARIES.md`](MODULE_BOUNDARIES.md)。
>
> **状态**：Phase 0 ✅（17 篇文档）· Phase 1 ✅（`src/vlab/core/` + `src/vlab/domains/`）·
> Phase 2 ✅（`src/vlab/infrastructure/`）· Phase 3 ✅（`src/vlab/application/`）·
> Phase 4 进行中（4a ✅ 行情落地层 / 4b ✅ 代理质量与风险侧 / 4c ✅ 汇率多币种对表与缺失报告 / 4d ⬜）· Phase 5–7 ⬜ 未开始。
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
| **4** | 估值、行情与汇率 | Provider 接口化现有 7 源；`market_quotes` 行级存储含 provenance；多币种 FX 表 | 短历史不覆盖长历史；汇率缺失被显式报告 | 🚧 4a, 4b, 4c ✅ |
| **5** | 财富计算引擎 | 净资产、资产负债表、历史快照、配置与变化归因；**连续账户状态**（Account Model） | Golden Test；可复算（同一输入版本 → 同一结果）；分段与连续一致 | ⬜ |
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

**还没做（Phase 4 剩下 4d）**：4d Point-in-time 第三种实验语义（行级 provenance）。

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
   这是 INV-07 从"未钉住"变成"已钉住"的那一步。
2. **显式策略决策契约（Strategy Model）** —— `engine.py:676` 的
   `weights_fn(...) or {}` 让 `None` 与 `{}` 结果完全相同（= 清仓）。
   改成显式的 `StrategyDecision`（HOLD / REBALANCE / LIQUIDATE）。
   **这是破坏性变更**，登记在第 9 节。
3. **引擎入口校验** —— 价格非正、NaN/Inf、日期重复或逆序、长度不一致，
   现在要么静默通过、要么在深处抛 `IndexError`。实测零价 → 净值 `1.09e+20`；
   NaN → 被 `metrics.py:21-23` 静默删掉，**CAGR 报成 1.21e15、maxDD 报成 0.0**。
   改成入口就抛 `core.errors.ValidationError`；同时先补一条"数据体检"命令，
   把现存 `data/*.json` 里的脏点一次找出来（今天已知 `data/sh510880.json` 有 2 行），
   而不是让回测在半夜崩掉。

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
- **分段与连续一致（INV-07）**：同一段历史的 walk-forward 结果与
  连续一次性回测，在同一条换仓边界上给出相同的持仓与现金。
- **回测侧与账本侧交叉对拍（INV-04）**：同一笔买卖，两个引擎算出的
  持仓与现金必须相同。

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
| 8 | `engine.backtest()` 入口加校验（价格非正 / NaN / Inf / 日期重复或逆序 / 长度不一致 → 抛 `ValidationError`） | 以前静默通过的数据现在会报错 | 先补"数据体检"命令把现存脏点找出来（今天已知 `data/sh510880.json` 有 2 行）；错误信息写明是哪个字段、哪一天 |
| 9 | `weights_fn` 改为返回显式 `StrategyDecision`（HOLD / REBALANCE / LIQUIDATE） | `None` 与 `{}` 现在含义相同（= 清仓） | 保留旧签名一个版本并打弃用警告；`HOLD` 与 `LIQUIDATE` 显式分开 |
| 10 | 代理段也过清洗 + 行情改走 `market_quotes` 行级入库 | `data/*.json` 不再是权威源；代理行的 provenance 首次可查 | 保留只读 JSON 导出；旧 JSON 导入 `market_quotes` 的一次性脚本 |

## 9.1 第二轮外部审查带进来的待办（本轮只回应，未实现）

> 完整的逐条回应见 [`docs/REVIEW_RESPONSE.md` 第十一节](../REVIEW_RESPONSE.md)，
> 审查原文逐字保存在 [`docs/REVIEW_ROUND2.md`](../REVIEW_ROUND2.md)。
> 下表只列**要改代码**的部分；纯文档的部分（成熟度评分、命名、优先级讨论）见回应正文。

| 审查条目 | 判定 | 落在哪 | 状态 |
|---|---|---|---|
| 1 代理前视（事后校准 + 用未来价格标定历史） | 成立 | Phase 4（行级 provenance）+ Phase 4/5（Point-in-time 语义） | ⬜ |
| 2 walk-forward 不是连续账户模拟 | 成立 | Phase 5（Account Model） | ⬜ |
| 3 截断改调仓日 | 已修（`0ac2f1b`） | — | ✅ |
| 4 缓存可被不完整历史覆盖 | 成立 | Phase 4（ADR-006 三道闸） | ⬜ |
| 5 代理绕过清洗管道 | 成立 | Phase 4（清洗照做 + provenance 另记） | ✅ 4b 已修 |
| 6 代理质量指标不足（7 项全缺） | 成立 | Phase 4（跟踪误差最便宜 → 实测接缝跳变 → 尾部相关/下行 Beta）；跨市场代理另按信息时点对齐 | ✅ 4b 已修 |
| 7 可投起点用了含代理的矩阵 | 成立 | **本轮已修**（`windows.investable_start()`，走真实行情） | ✅ |
| 8 房产口径不统一（终值/机会成本/利率/研究期累计/三种问题/求根无解） | 4 成立 + 1 部分 + 1 不成立 | Phase 6（先做"求根无解要诚实渲染"） | ⬜ |
| 9 引擎缺输入契约（负价/NaN/日期/杠杆/`None` 语义） | 成立（"权重不归一化"那半不成立） | Phase 5（入口校验 + `StrategyDecision`） | ⬜ |
| 10 缺资金路径审计 | 成立（Phase 2 已铺地基） | Phase 3（写入 AuditEvent）+ Phase 5（Signal/Order/Fill） | ⬜ |
| 四个基础模型（Market/Account/Strategy/Experiment） | 采纳 | Phase 4/5 | ⬜ |
| 反证引擎 `vlab.falsify` | 方向采纳，现在不做 | Phase 6+（十类实验里有六类的前提还不成立） | ⬜ |
| 零依赖边界分层 | 采纳；"独立工具做测试 Oracle"今天就落地 | Phase 4/5（CI 加独立依赖的交叉校验 job） | ⬜ |
| 八条系统不变量 | 采纳 | `docs/INVARIANTS.md` 已落地；测试文件排 Phase 4/5 | 🟡 |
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

