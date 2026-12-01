# vlab 代码级架构盘点（Phase 0）

> 本文是 vlab V1.0（Personal Wealth Ledger & Net Worth Analytics）的 Phase 0 交付物。
> 所有结论都来自对当前仓库的真实代码与已提交产物，引用格式为 `文件:行号`。
> 盘点基线：分支 `main`，HEAD `0ac2f1b`，286 个回归测试全绿，6376 项前后端对拍断言一致。

## 0. 一句话结论

现有 vlab 是一台**质量很高、但领域极窄**的回测机：它的回测有效性体系、双引擎对拍、数据质量披露机制都应该原样保留，
但它几乎完全没有"账本"该有的东西 —— 没有数据库、没有持仓、没有成本基础、没有负债、没有多币种、没有历史估值快照。
V1.0 的正确做法是**在上面长出一个新的财富域，而不是重写它**。

## 1. 仓库现状清单

| 项 | 实测值 | 依据 |
|---|---|---|
| 持久化 | 只有 JSON + 平文件，**零 SQLite** | 全树 `grep -i sqlite` 0 命中；无 `.db/.sqlite` 文件 |
| 后端形态 | `http.server` 标准库，无框架、无依赖 | `src/vlab/web/server.py:21` |
| 前端形态 | ~~单个 `index.html`（1860 行），原生 JS，无框架、无 router、无 npm~~ **（Phase 6 已改：React 组件化 + esbuild 构建，源码在 `webapp/src/`，产物落 `src/vlab/web/`）** | `src/vlab/web/index.html`（现为构建产物） |
| 行情获取 | `curl` 子进程 + 7 个供应商适配 | `src/vlab/datasource.py:41-51` |
| 计算引擎 | Python `engine.py` + 浏览器 `sandbox.js` 双份实现 | `src/vlab/engine.py`、`src/vlab/web/sandbox.js` |
| 现金/持仓状态 | 只有 `cash: float` 与 `pos: {code: shares}` | `src/vlab/engine.py:660-661` |
| 金额类型 | 全项目 **零 Decimal**，一律 float | 全树 `grep -i decimal` 在 `src/` 无命中 |
| 币种 | ~~只有 USD→CNY 一对，靠代码前缀 `"us"` 推断~~ **（Phase 4c 已改：多币种对表 + 显式声明）** | `src/vlab/engine.py` `ASSET_CURRENCY` / `load_fx_table()` |
| 测试 | 286 个，`unittest`，无 pytest | `python3 -m unittest discover -s tests` → `Ran 286 tests … OK` |
| 对拍 | 6376 项 JS↔Python 断言 | `node scripts/parity_check.js --json` → `{"ok":true,"checks":6376,"failures":0}` |
| CI | 2 个 workflow / 7 个 job | `.github/workflows/ci.yml`、`refresh.yml` |

## 2. 模块清单与职责（实测）

```
src/vlab/
├── engine.py       回测引擎：权重归一、调仓、交易、费用、现金计息、前视护栏调用
├── metrics.py      指标：cagr / sharpe / sortino / calmar / maxdd / yearly_returns
├── strategies.py   若干固定策略的权重函数
├── momentum.py     动量轮动权重函数（RISK/BOND/LOOKBACK/N_TOP 常量）
├── validate.py     holdout / parameter_sweep / walk_forward 验证
├── windows.py      A/B 两个回测窗口定义
├── guard.py        PastOnlyMat / LookAheadError 前视护栏
├── datasource.py   行情抓取 + 缓存 + 路由 + FX
├── proxy.py        上市前代理序列拼接（漂移/接缝/重叠三道验收门）
├── property.py     房产测算（等额本息、摊还、保本租金、保本涨幅）
├── report.py       组装 report.json（含所有「现算结论」）
├── cli.py          命令行入口
├── sandbox.py      Python 侧沙盒（与 sandbox.js 对拍）
└── web/
    ├── server.py   本地 HTTP 服务（4 个 API + 静态文件）
    ├── index.html  单文件前端（inline CSS + inline JS）→ Phase 6 起为构建产物
    ├── sandbox.js  浏览器回测引擎
```

代码规模：`engine.py` ~780 行、`report.py` ~1350 行、`proxy.py` ~390 行、`property.py` ~680 行、
`web/index.html` ~1860 行、`web/sandbox.js` ~810 行。

> **Phase 6 更新**：前端已于 2026-12-01 从"单文件原生 JS"迁到 **React 组件化 + esbuild**
> （[ADR-008](../decisions/ADR-008-react-frontend.md)）。源码在 `webapp/src/`，
> 构建产物在 `src/vlab/web/{app.js,app.css,index.html}`；`web/sandbox.js` 仍是
> 无框架纯模块（双引擎对拍一行未动）。下面 §3.1 里指向 `index.html:532-573` /
> `index.html:364-375` 的行号是 Phase 0 的快照，现已分别落在
> `webapp/src/lib/charts.jsx` 与 `webapp/src/lib/loadReport.js`。

## 3. 现有资产盘点：哪些能直接复用

这一节是 V1.0 不必重写整个仓库的依据。以下每一项都已对照源码确认。

### 3.1 可以整体搬走（几乎不改）

| 能力 | 位置 | 为什么值得搬 |
|---|---|---|
| 多供应商行情路由 | `datasource.py:381-408` | 腾讯×4 + 新浪×2 + Frankfurter + Yahoo 的降级链已经是成品 |
| curl 取数助手 | `datasource.py:41-51` | 25s/40s 超时 + UA，纯标准库，本地应用可直接用 |
| Yahoo 429 退避 | `datasource.py:233-242` | 指数退避逻辑可原样复用 |
| 缓存自愈读 | `datasource.py:365-379` | 读缓存后重跑清洗并在长度变化时回写 |
| FX 元数据写法 | `datasource.py:307-320` | `source/n_points/requested_start/requested_end` 的元数据范式，应推广到所有序列 |
| 前视护栏 | `guard.py` | `PastOnlyMat` / `LookAheadError` / `guard_view()` 是"任何前视分析都必须过"的纪律 |
| 代理验收阈值纪律 | `proxy.py:76-88` | 漂移/接缝/重叠三道门 + "对不上账就整段裁掉" |
| "诚实披露缺口"范式 | `proxy.py:91-102` `NO_PROXY` | 没有代理就明说，而不是悄悄留空 |
| 清洗规则 | `engine.py:273-305` | 非正价格 / ±65% 单日跳变 —— 规则可复用（但**动作要改**，见 §6.3） |
| 缓存诊断原因分类 | `engine.py:104-120` | `no_cache/unreadable/empty/sanitized_away/dropped_by_proxy` 五分类 + 双语文案 |
| 极端波动披露 | `report.py:701-724` | "披露而不是自动改写"是对的立场 |
| pass/warn/fail 三态叙事 | `report.py:888-918` 等 | 方法论条目的状态机，财富报告的数据健康度可沿用 |
| 现算数字纪律 | `report.py:469-471` | `generated_at` + `code_fingerprint` 写进产物，产物可溯源 |
| 前端图表原语 | `index.html:532-573`（Phase 0 快照）→ 现 `webapp/src/lib/charts.jsx` | `makeChart/axes` SVG 画法、DOM helper、数字格式化、i18n 切换 |
| 离线兜底 | `index.html:364-375`（Phase 0 快照）→ 现 `webapp/src/lib/loadReport.js` | `window.VLAB_REPORT` 注入 + 懒加载 `data.js` |

### 3.2 需要改造后复用

| 能力 | 现状 | V1.0 需要什么 |
|---|---|---|
| 指标 | `metrics.py` 244 天年化、`DEFAULT_RF=0.018`、sharpe 分子用 CAGR | 净资产分析只需要 total/cagr/maxdd/drawdown_series/yearly_returns；**回测专属的 sharpe/sortino/calmar 不进财富域** |
| 现金计息 | `engine.py:665-667` 日利率 `(1+apy)^(1/244)-1`，调仓后计息 | 可直接给"银行存款/货币基金"账户用；但计息基数要改成用户账户余额 |
| 清洗 | 整段前缀丢弃 | 账本侧改成**打标 + 隔离**，永不删用户历史（见 §6.3） |
| 行情缓存 | 每 symbol 一个 JSON | 改成 SQLite `price_cache` 行级存储，每行带 `provider/fetched_at/provenance/quality_flag` |
| 前端 | 单文件全量重绘 | 页面拆分 + 路由 → **Phase 6 已做：React 组件化五视图**（[ADR-008](../decisions/ADR-008-react-frontend.md)） |
| 代理拼接 | stitch 出无标记序列 | 只保留阈值纪律；个人持仓不需要代理 |
| FX | ~~前向填充 + 缺失时静默不换算~~ **（Phase 4c 已修）** | 每个估值记录 `rate + rate_date + source`，缺失要报出来（账本侧留到 Phase 5） |

### 3.3 不适用（明确不要搬）

- `momentum.py` / `strategies.py` 的固定标的宇宙：那是投资研究模块，不是账本。
- `proxy.py` 的拼接/缩放机器：个人持仓从买入日开始，历史不存在"上市前"问题。
- `metrics.py` 的 sharpe/sortino/calmar：财富账本不需要风险调整收益。
- `results/` 下的 `v2_results.json … v7_final.json`、`dates.json`：在当前树里**找不到写入者**，是孤儿产物，不得作为 schema 参照。

## 4. 规格书与真实代码的差异（必须先解决）

| 规格书说法 | 实测 | 影响 |
|---|---|---|
| 「268 个回归及属性测试」 | **286**（`Ran 286 tests … OK`）；所有 markdown 都写 286 | 规格书数字过期。**以代码为准**，且测试数已由 `scripts/sync_readme.py` 现算维护，不手抄 |
| 「6,376 项前后端计算对拍断言」 | **属实**（`{"ok":true,"checks":6376,"failures":0}`） | 无差异 |
| 「检查现有 HTTP Server 和前端结构」 | 存在，`server.py` 248 行 + `index.html` 1860 行 | 可复用骨架 |
| 「检查现有 SQLite、JSON 和文件持久化机制」 | SQLite **不存在**；只有 JSON + 平文件 | 需要新建存储层 |
| 「检查 property.py 的领域能力」 | 存在 678 行，含**真正的等额本息摊还表** | 房产能力可迁移到房地产域 |
| 「检查 datasource.py 的供应商和缓存机制」 | 存在 7 供应商 + 平文件缓存 | 路由层可复用，缓存层要重做 |
| 「输出 CODEBASE_ASSESSMENT.md、MIGRATION_PLAN.md」 | 本次交付 | — |

> 结论：规格书对"回测部分"的描述准确，对"持久化"的描述需要更正 —— **当前项目一行 SQLite 都没有**。

## 5. 与 V1.0 领域模型的语义冲突（14 条）

回测的形状与账本的形状根本不同。以下每条都指向代码里的具体位置。

| # | 回测现状 | 位置 | 账本需要 |
|---|---|---|---|
| 1 | 权重就是状态 | `engine.py:660-661` | 持仓数量 + 成本基础 |
| 2 | 只有一条净值曲线 | `engine.py` 净值序列 | 资产/负债/净资产三条 + 逐项分解 |
| 3 | 交易日历当时间轴 | `engine.py` `dates` | 自然日时间轴 + 估值日 |
| 4 | 策略函数当用户输入 | `strategies.py` | 用户手动录入持仓与交易 |
| 5 | 自动月末调仓 | `engine.py` `month_ends()` | 用户自己决定何时买卖 |
| 6 | 现金是残值 | `engine.py` 现金守恒三机制 | 现金是**独立账户**，可对账 |
| 7 | 单币种（USD→CNY 前缀推断） | `engine.py:189` | 逐笔持仓带币种 |
| 8 | 6 字段交易账本 | `engine.py:729-732, 759-762` | 含份额、费用、币种、现金流方向、余额的账本 |
| 9 | 只算资产不算负债 | 全项目无负债概念 | 负债余额与还款计划 |
| 10 | 只盯市价 | `engine.py` 行情估值 | 人工估值可覆盖、可追溯 |
| 11 | 244 天年化 | `metrics.py:17` | 财富年化用自然日（365）与日历边界 |
| 12 | float 金额 | 全项目 | `Decimal` + 显式币种 |
| 13 | 护栏语义（防前视） | `guard.py` | 账本不需要，但"重放历史时点"需要双时间轴 |
| 14 | 标的宇宙写死在代码里 | `engine.py:46-68` `UNIVERSE` | 用户自己的标的集合，可扩充 |

## 6. 已发现的真实缺陷（Phase 0 只登记，不改代码）

按"会不会让人做出错误决策"排序。

### 6.1 P0 — 服务默认暴露到局域网且零认证 ✅ 已修（Phase 6）

`server.py:24` `DEFAULT_HOST = "0.0.0.0"`，`cli.py:242` 的 `--host` 默认同样是 `0.0.0.0`；
`server.py:42` 每个响应都带 `Access-Control-Allow-Origin: *`；
全目录 `grep -i "auth|token|cookie|session|login"` **0 命中**。
即：**任何同网段的主机都能读到这个机器上的全部财务数据，并可触发重建任务**。
V1.0 规格明确要求"默认只监听 localhost"、"不向外部服务暴露敏感财务数据"。
→ 必须在 Phase 6 之前修，且这是独立于 V1.0 的安全债。

> **已修复（Phase 6）**：三处一起修，改动落在 `src/vlab/web/server.py`、
> `src/vlab/web/api_v1.py` 与 `src/vlab/cli.py`。
>
> 1. **默认只听本机**：`server.py:38` `DEFAULT_HOST = "127.0.0.1"`；
>    `cli.py:389` 的 `--host` 默认值跟着改成 `DEFAULT_HOST`（**这一处必须一起改** ——
>    README 推荐的启动方式正是 `python3 -m vlab serve`，只改 server.py 的话
>    CLI 会把 `0.0.0.0` 显式传进去，安全默认值形同虚设）。
>    要放开得显式写 `--host 0.0.0.0`。
> 2. **写操作要本地令牌**：`/api/v1` 下所有会写库的端点必须带
>    `X-VLAB-Token`；令牌来自环境变量 `VLAB_LOCAL_TOKEN`，没设就在 `serve()` 里
>    用 `secrets.token_urlsafe(24)` 现生成一张并打印在启动横幅上。
>    缺失或不符 → `401 {"ok": false, "error": {"code": "unauthorized"}}`。
>    `GET /api/v1/session` 会把令牌交回前端（所以页面能自己写库），
>    但跨源页面拿不到它 —— 因为 CORS 挡掉了跨源读取。
>    **不写库的 `POST /api/sandbox`（纯计算）不加令牌**，否则现有 E2E 会全红。
> 3. **CORS 只允许同源**：删掉 `Access-Control-Allow-Origin: *`，
>    改成 `Origin` 的 netloc 与 `Host` 头小写相等时才回 ACAO（并加 `Vary: Origin`），
>    否则**一个 CORS 头都不回**；没有 OPTIONS 通配。
>
> 实测（2026-12-01，本机 LAN IP `192.168.50.103`）：
> 默认监听 `TCP 127.0.0.1:8801 (LISTEN)` ✓；
> `curl http://192.168.50.103:8801/` 连接被拒 ✓；
> 无令牌 `POST /api/v1/households` → 401 ✓；
> `Origin: http://evil.example` → 无任何 CORS 头 ✓；
> 同源 Origin → 正常回 ACAO ✓。
> 守卫见 `tests/test_api_v1.py`（43 个契约测试，含
> `DEFAULT_HOST == "127.0.0.1"` 这条钉死的断言与"响应头不得出现 `*`"）。
>
> 另：本机的 launchd 常驻项 `~/Library/LaunchAgents/com.steve.investmentsim.plist`
> 原本显式带着 `--host 0.0.0.0`（Phase 6 之前为方便调试加的），会把新的安全默认值
> 覆盖掉 —— 已改成 `python3 -m vlab serve --port 8765`（去掉 `--host`）。

### 6.2 P0 — 短历史可以覆盖长历史（数据静默丢失）

`datasource.py:410-415`：抓取结果非空就整份覆盖写盘，**不比对长度、不合并、不原子写**。
具体暴露面：
- `usSPY_OQ.json` 现有 **6514 行**（新浪全历史）；若新浪临时退化到 <500 行，路由回退腾讯美股，
  而腾讯美股接口**硬上限 4000 行**（`datasource.py:124`）→ 2001–2016 静默消失。
- A 股 `sina_cn` 硬上限 `datalen=3000`（`datasource.py:162`）；港股 4000 行（`datasource.py:395`）。

→ V1.0 的 `price_cache` 必须做**短历史不覆盖长历史 + 原子写 + 事务**。

> **已修复（Phase 4a）**：`src/vlab/infrastructure/market_data/cache.py` 现在做三件事 ——
> 按日期合并（同一天旧值保留 → 短历史截不断长历史）、接缝跳变拒绝合并（口径不同就不拼）、
> 原子写（临时文件 → `fsync` → `os.replace`）。
> `src/vlab/datasource.py` 的 `fetch()` 已改走这道闸（新增 `fetch_with_outcome()` 返回缓存结果）。
> 守卫见 `tests/test_market_data.py`，且做过对照组验证：
> 破坏合并逻辑 → `test_a_short_history_does_not_overwrite_a_long_one` 转红 ✓；
> 去掉 `os.replace` → `test_a_failed_write_leaves_the_old_file_intact` 转红 ✓；
> 跳过接缝检查 → `test_a_jump_at_the_seam_is_refused` 转红 ✓。

### 6.3 P1 — 清洗动作对账本是错的

`engine.py:273-305` 的 `_sanitize_rows` 遇到坏点会**整段前缀丢弃**（不前向填充）。
对行情这是对的（宁缺毋造），对账本是错的（用户录入的历史是事实，坏行应当**打标隔离**而不是删记录）。
→ 账本侧改为 `quality_flag` 列；行情侧保留现有实现。

### 6.4 P1 — 代理来源逐行不可追 ✅ 已修（Phase 4d）

`proxy.py:358` `stitch()` 把代理头拼进 ETF 序列后，序列就是**无标记的 (date, price) 列表**；
磁盘上的 `data/sh510300.json` 只有真实行（缓存从不写入代理行）。
ACTUAL 是"默认未声明"状态，PROXY/SYNTHETIC 只**按资产**记在 `report["proxy"]` 与 `universe_table.notes`。
→ V1.0 必须把 provenance 落到**每一行**：`actual / proxy / synthetic / user_entered / imported` + `source` + `fetched_at`。

**已修（Phase 4d）**：来源标记落到了**每一行**上。

- `engine.asset_lineage()` 给出每一行的来源（真实行情 / 模型合成 / 代理拼接），
  规则只写在这一处（货币 ETF 与有分红近似的标的 → `synthetic`；
  上市前被代理接上的那段 → `proxy`；其余 → `actual`；汇率换算不改变来源）。
- 报告新增 `report["lineage"]`：逐资产压成**段**（JSON 里不塞几十万行明细），
  当前 **94529 行 = 实际行情 54787 + 模型合成 32115 + 代理拼接 7627**。
- 落地层 `QuoteLanding.land(..., row_provenance={日期: 来源})` 支持**逐行**来源，
  写错的来源标记**在碰库之前**就报错（不留半个标的）。
- 配套补上第三种实验语义 `point_in_time`（见 `src/vlab/semantics.py`），
  用来量化代理带来的后见之明：长窗口（2008–）重建口径年化 **+5.03%**、
  时点口径 **+4.25%**，差 **0.79 个百分点**。

**运行路径也接上了（Phase 4d 落库接线）**：`python3 -m vlab land` 把
**引擎实际用的那一串价格**落进 `market_quotes`（`src/vlab/application/market_data.py`
负责编排，落库层负责事务与逐行来源）。
代理段落进去是 `proxy`、合成段落进去是 `synthetic`，其余 `actual`；
库里那一行与报告里那一行**逐行相等**（代理的校准与拼接都在本位币空间完成，
中间没有第二次换算，也就没有第二次口径）。
标的原币在 `instruments.currency`、报价单位在 `market_quotes.currency`，两件事分开记。
刷新是**整段替换**（派生数据不是账本），不留上一代残留行。
实测落库 **94529 条**，与报告 `lineage` 段的三个数字（54787 / 32115 / 7627）完全一致。

### 6.5 P1 — 汇率缺失时静默不换算 ✅ 已修（Phase 4c）

`engine.py:466-474`：逐点换算写的是 `conv.append((d, px * rate) if rate else (d, px))` ——
汇率缺失（或为 0）时**美元价格原样混入人民币组合**，且没有任何报告。
同一模式在 `proxy.py:133-137`。→ V1.0 必须显式建模"未完成估值"状态。

**已修（Phase 4c）**：`engine.convert_to_base_currency()` —— 拿不到汇率的那一天**没有本位币价格**，
那一段不接进净值曲线，并被计数、被报告（`report["fx"]` 与方法学段落）。
汇率升级为**多币种对表**（`core.currency.InMemoryFxTable`，按日期取值、每条汇率带自己的日期、
陈旧度可报、跨币种走三角兑换），币种改为 `ASSET_CURRENCY` **显式声明**，
汇率为 0 作为**坏数据**单独计数。测试：`tests/test_fx.py`（24 项）。
账本侧（逐笔"未完成估值"状态）仍待 Phase 5。

### 6.6 P1 — 版本号漂移无人守

`src/vlab/__init__.py:66` `__version__ = "1.0.0"`，`pyproject.toml:7` `version = "1.1.1"`。
CI 只断言 `vlab.__version__` 非空 → 漂移不会让 CI 红。

### 6.7 P2 — 指标口径静默失真 ✅ 已修（Phase 5a，指标侧）

`metrics.py:21-23` 的 `_clean` **丢弃非正点**；`cagr()` 走 `_clean`。
净资产序列若含负值或零，CAGR 会被静默算错。财富域不允许这种"清洗即丢数据"。

**已修（Phase 5a）**：`_clean()` 改成 —— `None` 丢掉（那天没价格）、
**0 保留**（0 的意思是"归零了"；丢掉它等于假装那段不存在，回撤会报成 0%）、
**NaN/Inf 直接抛 `ValidationError`**（非有限数永远不是"算不出来"，
它只说明上游递进来了坏数据）。另外 `daily_returns` / `max_drawdown` /
`drawdown_*` 原本直接 `float(x)` 不做任何检查，现在统一走新的 `_finite()`。
实测：净值里一个 NaN 以前会被静默删掉 → 曲线少一段 → **CAGR 与最大回撤
报出两个不可能同时为真的数**；现在当场报错。
账本侧的"逐笔未完成估值"仍待 Phase 5d。

### 6.7b P1 — 引擎没有输入契约（负价 / NaN / 日期 / 长度）✅ 已修（Phase 5a）

`engine.backtest()` 过去对输入几乎不设防：零价被 `pxx_guard` 顶成 `1e-12`
**照常成交** → 净值实测 `1e19`；长度对不上在深处抛 `IndexError`；
重复/逆序日期没人看。测试全仓**没有任何**断言 NaN / Inf / 重复日期 /
逆序日期 的用例。

**已修（Phase 5a）**：新增 `src/vlab/core/validation.py` —— 一套判定
（行级 / 序列级 / 矩阵级）+ 两个入口（判 / 抛 `core.errors.ValidationError`），
问题分**能裁掉的**（非正价、NaN、单日跳变）与**裁不掉的**（日期重复/逆序/格式、
行结构、长度对不上）。`engine.load_series()` 与 `engine.backtest()` 都上闸。
配套体检命令 `python3 -m vlab doctor`（`src/vlab/infrastructure/market_data/doctor.py`）
**与入口共用同一套判定**，一次扫出缓存里的脏点、并说清"引擎会裁掉多少天"。
实测：22 个缓存文件、3 个有问题（`sh510880` 2 天、`usIWM_OQ` 110 天、
`usSLV_OQ` 564 天，**0 处裁不掉**）。测试：`tests/test_validation.py`（28 项）。
账本侧的引擎入口校验与逐笔"未完成估值"仍待 Phase 5d。

### 6.7c P1 — 策略决策没有契约（`None` 与 `{}` 同义）✅ 已修（Phase 5b）

`engine.backtest()` 过去用 `normalize_weights(weights_fn(...) or {}, mat, i)`
接策略返回值 —— 一个 `or {}` 把**三件事**压成一件：「还没想好」（`None`）、
「现在不动」和「清仓」（`{}`）。结果：**一个忘了写 `return` 的策略，
会在某个调仓日变成一次无声的全仓卖出**，回测照跑、报告照出、零警告。
审查实测：`None` 与 `{}` 结果完全相同（净值 `[1000000.0]*4`、零交易）＝清仓。
src 内当时**没有** HOLD / REBALANCE / LIQUIDATE 任何枚举。

**已修（Phase 5b）**：新增 `src/vlab/core/decision.py` —— `StrategyDecision`
（三个动作互不相等；`REBALANCE` 必须带权重、`HOLD`/`LIQUIDATE` 必须不带）
+ 翻译层 `to_decision()`（`None` → 抛 `ValidationError`；旧的权重字典写法
**保留一个版本**并打 `FutureWarning`）。`engine.backtest()` 按动作执行并回报
`decision_counts`。内置策略、动量策略与示例全部改说新契约 ——
**顺带修掉一个真 bug**：动量策略的预热期旧代码返回 `{}`，在旧的 `or {}`
语义下等于清仓（刚建仓就被自己清掉），现在返回 `HOLD`。
测试：`tests/test_decision.py`（30 项）。**数字零漂移**：26 个「窗口 × 策略」
组合的指标与改动前**逐项相等**，6376 项前后端对拍不变。

### 6.7d P1 — 滚动前推不是连续账户（折与折之间状态断了）✅ 已修（Phase 5c）

`validate.walk_forward()` 过去每个 fold 都用该参数**重跑完整历史**再切样本外
（`validate.py:354-355`），折与折之间继承的是「策略 B 在此前全部历史里的模拟结果」，
不是「策略 A 执行完留下的持仓与现金」；拼接又用
`base = oos_curve[0]["eq"]` 把每段**按自己第一天重新锚定**，边界日的收益被丢掉。
结果：**样本外曲线不是任何一个真实账户的曲线**，只是四段各自为政的曲线的拼接。

**已修（Phase 5c）**：新增 `src/vlab/core/account.py` 的 `AccountState`
（现金 + 持仓**份额**，不可变；负现金、非有限数、负份额、未知标的都拒）；
`engine.backtest()` 收 `initial_state`、收 `trade_window`（窗口外不调仓不计息不记账，
但**行情仍在视野里**，预热不丢）、还回 `final_state`；
`walk_forward()` 改成**一个账户跨折连续**，拼接改成账户自己的净值路径
（整体除以起始资金，不再各自归一）。

**为什么用窗口而不是切矩阵**：早先"跑完整历史再切段"本意是保住预热，
但副作用是每段的仓位变成"该参数在全部历史里的模拟结果"。现在两件事分开 ——
**视野**永远是完整历史，**记账**只在窗口内。

**实测（真数据，窗口 B 2008-07-01 → 2026-11-27，动量网格 lookback ∈ {20,60,120}，
4 折，每折都选中 lookback=60）**：

| 口径 | cagr | maxdd | sharpe | total |
|---|---|---|---|---|
| 旧（每折各自归一） | 0.079786 | −0.284890 | 0.514459 | 2.331288 |
| **新（一个账户连续）** | **0.074260** | −0.284890 | **0.469031** | **2.073825** |

旧口径凭空多出来的累计净值 **0.2575**，就是**切换那天的涨跌被抹掉**攒出来的
（本次抹掉的是正收益，所以旧口径偏高 —— 方向由那天说了算）。
折起点净值从"每折都从 1.0"变成 **1.000 / 1.517 / 2.214 / 2.182**。

测试：`tests/test_account.py`（28 项，含"分段 = 连续"这条不变量）。
**诚实说明**：上表的"旧口径"是本轮用**同一份代码**把拼接改回去复算出来的，
不是旧版本跑出来的存档数字。

### 6.7e P1 — 账本侧没有净资产计算引擎（表在、仓储在，没人算过）✅ 已修（Phase 5d）

Phase 3 交付了 `wealth_snapshots` 表（`migrations.py:321-338`）与
`WealthSnapshotRepository`（`records.py:79-136`），Phase 4 交付了多币种汇率表与
`Valuation` / `LiabilitySnapshot` 模型 —— 但**全仓库没有任何一处构造过
`BalanceSheet`，也没有任何一处写过快照**。净资产当时只存在于
`docs/methodology/NET_WORTH_CALCULATION.md` 的公式里。
后果：`wealth_snapshots` 是一张永远为空的表；回测侧与账本侧两套记账逻辑
**从未对过账**（INV-04 一直半开）。

**已修（Phase 5d）**：

| 文件 | 作用 |
|---|---|
| `src/vlab/domains/wealth/valuation.py` | 确定性净资产引擎（纯函数）：`compute_balance_sheet(ValuationInput) -> BalanceSheet`，口径版本 `wealth-1` |
| `src/vlab/domains/wealth/timeline.py` | 双时间轴：Actual（只用当时已知的）/ Restated（用今天补录的） |
| `src/vlab/domains/wealth/attribution.py` | 变化归因：Δ净资产 = 市场变动 + 外部现金流 + 残差 |
| `src/vlab/application/wealth.py` | 装配层：读账本 → 算 → 落快照（`data_revision` + `calculation_version`）+ 现金核对 + 重述报告 |

**一个必须定下来的口径：现金算哪一份**。账本里"银行存款"是**一条
`asset_type="cash"` 的资产**（金额来自估值），流水算出的现金是**另一份证据**。
两份都进合计 → 同一笔钱算两遍；改成"以流水为准" → 现金资产的估值被**静默丢掉**
（没有流水时钱从表上消失，"未完成估值"清单还是空的，缺口看不见）。
所以：**资产负债表用估值，流水只用来核对**；两份对不上就按币种点名差额。

**顺带发现：规格书自己的 Golden 基准算错了 210,000。**
`docs/prd/V1_PRD.md` §7.1 的输入（现金 500,000 + 100×100×7 + 2000×50×0.9 +
8,000,000 − 2,000,000）推出来是总资产 **8,660,000**、净资产 **6,660,000**，
文档里写的是 8,870,000 / 6,870,000。这个错数自 PRD 首次提交（`6f7b880`）起就在，
**从未被任何实现代码核对过** —— 因为净资产计算此前只存在于文档里。
处理：**输入是原始数据，合计是推导出来的 → 以输入为准**，两份文档原地写明更正。

**实测**：

| 口径 | 结果 |
|---|---|
| 规格书那组输入推出的净资产 | **6,660,000**（总资产 8,660,000），每条资产行都带自己用的汇率 |
| 同一输入重复计算 | 逐字节一致（`data_revision` 相同、快照 id 相同、不产生重复行） |
| 回测引擎买入 100 万本金、20 元价格 | 花 995,000（scale 0.995），持 49,750 股，剩现金 5,000 |
| 账本记**同一笔**买卖 | 现金与份额与引擎**完全相同**；账本少存 10 万时两边**对不上** |

测试：`tests/test_wealth_engine.py`（47 项，含 13 组做过对照组验证的守卫）。

### 6.8 P2 — 成本两侧不对称

买入侧有效成本率 = (f+s)/(1+f+s) ≈ 0.07994%，卖出侧 = 0.08%（`engine.py` 费用实现）。
差异极小，但账本侧的费用必须**逐笔显式记账**，不能靠价格调整隐含。

## 7. 重组会踩的三个"卡口"

V1.0 要动目录结构，必须先知道哪些地方写死了路径。

1. **`src/vlab/web/` 路径写死 17 处**
   `tests/test_parity.py:39-40,305,322,371,446,469`、`tests/test_docs.py:571,755,1000`、
   `tests/test_property.py:411`、`scripts/check_site_artifacts.py:111,114`、
   `scripts/parity_check.js:32`、`scripts/compare_modes.js:13`、`scripts/build_site.py:45`、
   `scripts/sync_readme.py:223`、`ci.yml:148`。
   外加 `pyproject.toml:41` `package-data vlab = ["web/*.html"]` 与 CI 的 `import vlab.web` 断言。
2. **14 处直接子模块导入**
   `from vlab.engine / metrics / report / cli import …` —— 这些模块必须始终能以 `vlab.<name>` 导入
   （目前靠 `src/vlab/__init__.py:29` 的 re-export 兜底）。
3. **`sys.path.insert(0, "<repo>/src")` 引导**
   8 个测试文件 + 5 个脚本写死 `src` 为导入根。
   → **迁移期不搬 `src/`**。新模块在 `src/vlab/` 下就地新增，等 V1.0 稳定后再谈搬家。

### 会坏的守卫（必须同步改）

`scripts/check_site_artifacts.py`、`scripts/verify_site.py`、`scripts/parity_fixture.py`、
`scripts/parity_check.js`、`scripts/build_site.py`、`scripts/sync_readme.py`（`TEST_CATEGORIES` 写死 9 个测试文件名）。
**不会坏**：`scripts/check_undefined_names.py`（`os.walk` 递归 `src/vlab`）。

### 两条与目录无关的风险

- 对拍保证**只存在于一个 CI job**（`frontend-parity`）；`unittest` 矩阵里因为 `tests/fixtures/` 被 gitignore 而 skip。
- 对拍覆盖只有 **11 个硬编码权重案例**（`scripts/parity_fixture.py` 的 `CASES`）→ 语义改动可能落在覆盖之外。

## 8. 测试与 CI 基线

- **286 个测试全绿**（`env -u PYTHONPATH python3 -m unittest discover -s tests` → `Ran 286 tests … OK`，约 7.4s）。
  分布：`test_regressions` 58 / `test_docs` 49 / `test_property` 48 / `test_validate` 30 / `test_parity` 30 /
  `test_sandbox` 29 / `test_datasource` 15 / `test_time_consistency` 14 / `test_proxy` 13。
- `ci.yml` 7 个 job：`test`（py 3.9–3.12 矩阵）、`lint`（compileall + 未定义名自检）、
  `build-site`（verify_site + check_site_artifacts）、`docs-freshness`（sync_readme --check + status_snapshot --check）、
  `frontend-parity`（node 20，重新生成 fixture + 对拍 + 计数一致）、`browser-e2e`（node 22，静态站 + file:// 离线）、
  `package`（构建 wheel + 零依赖校验 + 断言 `index.html` 在包内）。
- `refresh.yml`：每日 05:50 UTC cron，抓数 → 测试 → 对拍 → build_site → sync_readme → 有变化才提交 `docs/`。

## 9. 现有数据资产（可作为 V1.0 的行情底座）

`data/` 共 **23 个文件、8.5 MB**（不入库，`.gitignore` 排除 `data/`、`results/`、`site/`、`tests/fixtures/`）：
21 个标的日线 + `fx_usdcny.json` + `fx_usdcny_meta.json`。
行格式固定 6 键 `{"d","o","c","h","l","v"}`。
`UNIVERSE` 20 个标的；当前代理采纳 `sh510300 / sh510880 / sh513100 / sh518880`，
拒绝 `sh512890`（漂移 +3.38%/年 > ±2%/年）；`sh510300`（裁 633 天）与 `sh510880`（裁 1448 天）有不可信前缀。
FX：ECB 参考汇率 6633 点，2000-12-29 → 2026-11-27。

**这些数据足以让 V1.0 的"行情 + 估值"链路一开始就真实可用**，不需要先造 mock。

## 10. Phase 0 结论

1. **可以建**：现有回测引擎、双引擎对拍、行情路由、前视护栏、清洗规则、数据健康三态叙事、前端图表原语 —— 全部保留并复用。
2. **必须新建**：持久化（SQLite）、账本领域模型（持仓/交易/负债/估值/快照）、多币种金额语义、人工估值、导入中心、本地 API 层。
3. **必须先修**：默认暴露 + 零认证（§6.1）、短历史覆盖长历史（§6.2）—— 这两条与 V1.0 主线并行，不等它。
4. **不能做**：一次性重构目录、一次性重写引擎、把现有 286 个测试删掉换新测试、用 mock 冒充真实行情。
5. **顺序**：先盘点（本文）→ 用户确认 → Phase 1 领域模型 → … → Phase 7 发布。
   详细计划见 [`MIGRATION_PLAN.md`](MIGRATION_PLAN.md)。
