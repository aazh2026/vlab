# 增长手册 / Growth playbook

拿 100 star 的实际路径，按性价比排序。

## 前提：star 的两个来源

1. **被搜到**（SEO / GitHub Explore / topic 标签）—— 需要有人搜"backtesting"、"资产配置"、"A股"
2. **被推**（社交分享 / Hacker News / 掘金 / V2EX / 即刻）—— 需要有人读完觉得值得转

代码质量决定下限，**曝光**决定上限。

## 当前状态

<!-- vlab:status:start -->
- Star：**0**（目标 100） · Fork 0 · Watch 0
- 测试：**226 个**（CI 覆盖 Python 3.9–3.12；本地实跑全绿）
- Release：v1.1.1（发布于 2026-11-26）
- 仓库流量（GitHub 统计窗口）：9 次访问 / 5 uniques
- 收录 PR：5 个全部 OPEN 未合并（最近更新 2026-11-26）
<!-- vlab:status:end -->

- 仓库：https://github.com/aazh2026/vlab
- 在线演示：https://postcodeengineering.com/vlab/ 与 https://aazh2026.github.io/vlab/
  （两者**都**是 GitHub Pages，源目录 `main /docs`）
- Discussion #1 已开（"你的配置我来回测"征集帖）

> 上面那块是**现算**的：跑 `python3 scripts/status_snapshot.py` 重新量一遍
> （star / 测试 / Release / 流量 / PR 状态）。手抄的"现状"过两天就是谎话 ——
> 本项目在回测数字上栽过三次同样的跟头。

### 瓶颈在哪（2026-11-30 实测结论）

产品侧已经不是瓶颈了。实测数据：

| 环节 | 状态 |
|---|---|
| 引擎质量 | 测试全绿（数字见上方「当前状态」块，由它现算），26 <!-- vlab:n-strategies=26 --> 条策略曲线，护栏 + 有效性检验齐备 |
| 静态站沙盒 | ✅ **已修好** —— 浏览器端 JS 引擎，与 Python 端逐位一致（6376 项断言对拍） |
| 公网演示 | ✅ 打开即用，沙盒自动跑一次出结果 |
| **曝光** | ❌ **零** —— 5 个 awesome PR 全 OPEN 未合并、PyPI 未发布、中文长文未投 |

所以现在的瓶颈**不是产品，是没人知道它存在**。
曝光侧全是零的情况下，继续优化产品的边际收益接近于零。

### 一条重要的架构结论

`postcodeengineering.com` 是 **CNAME 代理到 GitHub Pages**（响应头 `server: GitHub.com`），
所以它**天然没有后端** —— `/vlab/api/sandbox` 返回 404 是结构性的，不是配置错误。

结论：**不要指望部署后端来解决沙盒问题**，纯前端方案是唯一正确解。
这反而是好事：一份实现（JS 引擎）在任何静态托管上都能跑，
不再依赖任何服务器。


## 已完成

### 基础设施

- [x] 中英双语 README，含真实数字表格
- [x] 在线演示（GitHub Pages，自定义域名 + 证书已批准）
- [x] 零依赖 + 零 CDN 徽章（CI 用 `--no-index` 安装验证）
- [x] CI 多 Python 版本绿灯 + 打包 job
- [x] Issue 模板（bug / 策略请求）+ Discussions 开启
- [x] 社交预览图（SVG 精确排版 + headless Chrome，1280×640）
- [x] **README 顶部 18 <!-- vlab:demo-seconds=18 --> 秒 demo 动图**（CDP 驱动真实面板抓帧，WebP 405 KB）
- [x] `docs/POST_zh.md` —— 可直接发布的中文长文草稿
- [x] CONTRIBUTING 里写清"怎么加自己的策略"

### 沙盒可用性（2026-11-29 修复）

- [x] **静态站上的沙盒从"死的"变成"能跑"** —— 之前 `fetch("api/sandbox")`
      在 Pages 上必然 404，陌生人点「跑回测」只会看到报错
- [x] 行情矩阵随站点发布（`docs/market.js`，gzip 721 <!-- vlab:market-gzip-kb=721 --> KB）
- [x] 浏览器端回测引擎 `src/vlab/web/sandbox.js`（零依赖单文件，可直接抄走）
- [x] **前后端口径由 node 对拍锁死** —— 6376 项断言，CI 与每日刷新都跑
- [x] 浏览器实测脚本（纯静态服务器 + 真实 Chrome）复现 Pages 环境
- [x] 对真实公网地址的实测脚本
- [x] 打开即用：落地自动跑一次出结果 + 顶部 CTA 直接跳到沙盒

### 口径诚实性（2026-11-29 修复）

- [x] **Sortino 下行标准差分母错** —— 在亏损日子集内部求样本标准差（分母 `亏损天数−1`），
      下行波动虚高 1.54 倍，面板出现 `Sortino 0.82 < Sharpe 0.86` 的反常组合。改为对全部 N 期求均值，双引擎同步
- [x] **`maxdd_date` 存的是峰值日却标成「谷底」** —— 与同页 Top-5 回撤表自相矛盾；改为谷底日，另加 `maxdd_peak_date`
- [x] **「年胜率」实际是日胜率** —— 指标卡改了名，副标题写明「上涨天数占比」
- [x] **方法论段落写死的「样本外验证通过」** —— 页面说 0.50→0.89 未见衰减，沙盒同页算出 0.93→0.68。
      现在样本外检验与费率敏感性都在构建期现算，并按 50%/70% 两个切分点如实摊开（结论随切分点翻转）
- [x] 「黄金分档择时」的改善幅度也改成读当期两条曲线相减（原来写死"约 0.6 pp"，实际是 +0.29 pp）

### 收录 PR（已提交，等待维护者合并）

| 仓库 | Star | PR | 状态 |
|---|---|---|---|
| wilsonfreitas/awesome-quant | 30.9k | [#1081](https://github.com/wilsonfreitas/awesome-quant/pull/1081) | OPEN CLEAN，CI 全绿 |
| thuquant/awesome-quant | 5.7k | [#131](https://github.com/thuquant/awesome-quant/pull/131) | OPEN CLEAN |
| jobbole/awesome-python-cn | 30.7k | [#150](https://github.com/jobbole/awesome-python-cn/pull/150) | OPEN CLEAN |
| AI4Finance-Foundation/Awesome_AI4Finance | 340 | [#72](https://github.com/AI4Finance-Foundation/Awesome_AI4Finance/pull/72) | OPEN CLEAN |
| georgezouq/awesome-ai-in-finance | 6.8k | [#402](https://github.com/georgezouq/awesome-ai-in-finance/pull/402) | OPEN CLEAN |

### 已评估但**未**提交（及原因）

- **vinta/awesome-python**（337k）—— 要求"仓库至少 1 个月"且"仅列 obvious choices"，
  收录标准以 PyPI 下载量为主。仓库太新、PyPI 还没上架，提交大概率被拒。
  **前置条件：先发 PyPI。**
- **moov-io/awesome-fintech** —— 其 `AGENTS.md` 明确写明拒收回测/交易/行情类项目。
- **grananqvist/Awesome-Quant-Machine-Learning-Trading**（4.2k）—— 定位是 ML 量化，
  vlab 不做 ML，条目会显得不搭。
- **0voice/Awesome-QuantDev-Learn**（1.2k）—— 是学习路线图，不是工具收录列表。

## 优先级清单

### P0 —— 需要 Aaron 凭据

1. **发布到 PyPI**
   这是 `vinta/awesome-python` 的硬门槛，也是最独立的外部曝光源。
   需要的：一个 PyPI API token（Account → API tokens → scope: project `vlab`）。
   包已构建好（wheel + sdist，`dependencies = []`），CI 已校验可安装。
   > token 不要发在聊天里。

2. **发布中文长文**
   渠道：V2EX（技术）、掘金（技术）、知乎（想法）、即刻（投资/独立开发）、少数派。
   草稿：`docs/POST_zh.md`。V2EX 有 Cloudflare 反自动化，需要真实登录态的浏览器。
   标题建议：
   - 「我写了个资产配置回测框架，然后发现它骗了我」
   - 「回测里那 5 个 bug，每一个都足以让结论完全反转」
   - 「为什么我不再相信没有测试的量化回测」

   贴 GitHub 仓库 + Pages 演示链接。**不要**贴收益承诺。

### P1 —— 一到两周

3. **Reddit**：r/algotrading、r/Python、r/fintech。
   标题偏技术、不荐股，社区对"投资建议"极其敏感。
   r/algotrading 允许自推广，其余需先有评论互动。

4. **Hacker News**：`Show HN: vlab – zero-dependency portfolio backtesting lab with regression tests for its own historical bugs`
   建议时间：太平洋时间上午（美东工作时段），点击量只有 5 分钟窗口。

5. ~~**英文 README 单独优化**~~ —— **已完成**：`README.en.md`（删掉个人叙事，突出 API 和可复用性；零汉字；结果表和方法学清单同样现算）。中文版顶部与英文版互链，`tests/test_docs.py` 里有守卫测试盯着它（零 CJK / 免责声明 / 表格数字必须来自 report.json）。

### P2 —— 持续

6. **「你的配置我来回测」活动**（Discussion #1 已开）。
   价值不是 star，是**真实使用案例和 Issue**，而真实案例是最好的 star 磁铁。

7. **中文量化社区**：vnpy / QUANTAXIS / Hikyuu 的 issue 里提"要不要加一个回测基准"。
   风险低、曝光准，但要写得像"发现了你们一个可以互相验证的东西"，不要像广告。

## 不要做的事

- ❌ 不要在标题/简介里承诺收益
- ❌ 不要发"推荐买入"式内容 —— 会招黑粉，且违背项目自己的免责声明
- ❌ 不要买 star。项目价值建立在"诚实的回测"上，买 star 会摧毁这个立意
- ❌ 不要为了 star 加一堆无用功能。**少而准 > 多而杂**

## 度量

- Weekly stars（`gh api repos/aazh2026/vlab` 的 `stargazers_count`）
- 五个收录 PR 的合并状态（合并后才是真正的曝光）
- Pages 访问量（仓库 Insights → Traffic）
- Discussions #1 里的真实策略请求数（产品价值的直接证据）

前三条 + 测试数已经由 `python3 scripts/status_snapshot.py` 一次量完并写回
本文件顶部的「当前状态」块 —— 别再手抄，`gh` 的输出每次都会变。

## 免责声明一致性

任何对外内容都必须带免责声明。仓库里已经有四处：
README 顶部、面板顶部横幅、`report.json` 字段、`docs/DISCLAIMER.txt`。
新增内容时保持一致。

## 踩过的坑（别再踩）

- **Pages 发布目录是 `main /docs`**，不是 `site/`。`scripts/build_site.py` 现在会
  同步到 `docs/`，改构建脚本时别把这个同步删了。
- **无头浏览器抓帧用 CDP 而非录屏工具**：Node 26 自带 WebSocket，
  `Target.createTarget` → `captureScreenshot` → ffmpeg/Pillow 合成，零依赖。
- **动画 WebP 比 GIF 小一个数量级**（405 KB vs 1.2 MB），GitHub README 支持。
  用 Pillow 的 `save_all` + 每帧 duration（真实时间戳，不是固定值）。
- **awesome 列表几乎都要 fork + PR**，直接 push 会被拒（403）。
- **zsh 不做默认单词分割**：`for x in a b; do echo $1` 里的 `$1` 是空的，
  循环内拆参数要用 `w="${cfg%%:*}"` 这种写法。

## 口径诚实性（2026-11-29 续）：EN 模式不能只翻标题

面板有 `EN` 按钮。早期按下去只有标题变了，策略名、标的名、配置分层全是中文 ——
对英文读者而言，"半成品"比"没有"更糟。

补齐了整条链路：策略 `label_en`、窗口 `window_label_en()`、标的 `engine.ASSET_NAMES_EN`
（单一权威源）、配置分层 `layer_en`、房产场景 `scenario_label_en`，
前端统一走 `nm()` / `nt()` / `assetName()` 三个助手。纯前端沙盒另有一份
`NAME_EN` 镜像，由 `scripts/verify_site.py` 与 Python 端逐字对拍。

三道守卫：
- `scripts/browser_check.js` — 切到 EN 后 `#app` 全文零汉字
- `scripts/backend_check.js` — 同一断言，但走**后端**模式
- `tests/test_parity.py::TestEnglishCoverage` — 报告里每条策略/窗口/标的/配置行
  都必须有英文名，且英文名本身不得含中文

静态页头页脚一直中英并排；动态部分跟随按钮切换。
