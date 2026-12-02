<div align="center">

# 📊 vlab — 资产配置回测实验室

### Local-First Portfolio Backtesting Lab

**诚实的回测实验室，而不是漂亮的回撤曲线。**

[![CI](https://github.com/aazh2026/vlab/actions/workflows/ci.yml/badge.svg)](https://github.com/aazh2026/vlab/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)
[![Deps](https://img.shields.io/badge/dependencies-0-success.svg)](https://pypi.org/)
[![Pages](https://img.shields.io/badge/demo-live-brightgreen.svg)](https://postcodeengineering.com/vlab/)
[![Release](https://img.shields.io/github/v/release/aazh2026/vlab.svg)](https://github.com/aazh2026/vlab/releases/latest)
[![Tests](https://img.shields.io/badge/tests-801%20passing-3ddc97)](https://github.com/aazh2026/vlab/actions/workflows/ci.yml) <!-- vlab:tests-badge -->
[![Last Commit](https://img.shields.io/github/last-commit/aazh2026/vlab)](https://github.com/aazh2026/vlab/commits/main)
[![Discussions](https://img.shields.io/github/discussions/aazh2026/vlab?label=Discussion)](https://github.com/aazh2026/vlab/discussions)

<p align="center">
  <img src=".github/assets/demo.webp" width="820" alt="vlab dashboard demo: dual windows, KPIs, equity curve, drawdown curve, yearly returns and sortable performance table" />
</p>

<p align="center"><sub>18 <!-- vlab:demo-seconds=18 --> 秒看完整面板：双窗口切换 → 8 <!-- vlab:kpi-count=8 --> 个 KPI → 净值/回撤/年度收益 → 可排序绩效表。<br/>18 <!-- vlab:demo-seconds=18 -->-second tour: dual windows, 8 <!-- vlab:kpi-count=8 --> KPIs, equity &amp; drawdown curves, yearly returns, sortable performance table.</sub></p>

[English](#english) · [中文](#中文)

> 英文版（面向英文社区的精简版）：**[README.en.md](README.en.md)**

<p align="center">
  <a href="https://github.com/aazh2026/vlab/stargazers"><img alt="Star vlab on GitHub" src="https://img.shields.io/github/stars/aazh2026/vlab?style=social&label=%E2%9C%95%20Star"></a>
  <a href="https://github.com/aazh2026/vlab/issues/new?template=bug_report.yml"><img alt="Report a bug" src="https://img.shields.io/badge/bugs-welcome-ff6b6b?style=social&label=%F0%9F%90%9B%20Report%20a%20bug"></a>
  <a href="https://github.com/aazh2026/vlab/discussions"><img alt="Join the discussion" src="https://img.shields.io/badge/discussions-ask%20me-blueviolet?style=social&label=%F0%9F%A9%B8%20Discuss"></a>
</p>

<p align="center"><sub>
如果这个仓库帮你避免了一次"被自己的回测 bug 骗了"，点个 ⭐ 是最直接的反馈 —— 它会决定我先修哪个 bug、先做哪个功能。<br/>
If this repo saved you from a silently broken backtest, a ⭐ is the most direct signal I can get — it decides which bug I fix first.
</sub></p>

</div>

---

## ⚠️ 免责声明 / Disclaimer

> **本项目为量化研究与教学用途。所有结果均为基于历史数据的回测，不预示未来收益，不构成任何投资建议、要约或推荐。历史表现不代表未来表现。投资有风险，决策需自负。**
>
> *For research and education only. All results are backtests on historical data. Past performance does not predict future returns, and nothing here is investment advice, an offer, or a recommendation. Investing involves risk — you are solely responsible for your own decisions.*

---

## 👀 谁该收藏这个仓库 / Who should star this

如果你符合下面**任意一条**，这个仓库对你有直接价值：

- **你写过自己的回测脚本** —— 这里的 801 <!-- vlab:test-count=801 --> 个回归测试就是一份「常见坑清单」，可以直接拿去对照你的代码
- **你相信"回测数字"但不确定口径** —— 双窗口强制分离、不可投资部分留在现金、超额权重不归一化，这三条会改变你的结论
- **你在做资产配置 / 组合管理** —— 面板里 26 <!-- vlab:n-strategies=26 --> 条策略曲线 + 可排序绩效表 + 年度收益链式还原，复制粘贴就能当内部看板
- **你在评估要不要自己写个回测引擎** —— 别写。这个仓库的 Python 侧是纯标准库、零第三方运行时依赖，可以直接 `git clone` 跑起来的
- **你关心"回测软件的 bug 率"** —— 这个项目的 bug 清单和修复过程本身就是一份公开的案例研究
- **你在做参数网格搜索 / 因子筛选** —— `overfit gap` 直接告诉你「样本内挑出来的最好」有多少是运气；`oracle_oos` 是那个你本可以拿到、但没拿到的上界
- **你担心自己的策略偷看了未来** —— 护栏让 `mat[c][i+1]` 直接抛错，而不是安静地返回未来价格
- **你想在网页里嵌入一个回测器** —— `src/vlab/web/sandbox.js` 是一份零依赖的浏览器端回测引擎，
  和 Python 引擎**逐位一致**（CI 用 node 对拍跑 6376 项断言），可以直接抄走

**如果你只想看一个数字**：这套配置的价值是**把回撤压到约 −10%**，代价是每年少约 5.54 个百分点收益。它不是"更好的赚钱方法"，是"活下来的方法"。 <!-- vlab:one-number -->

---

## 这个项目在解决什么问题 / The problem

大多数"资产配置回测"的坑不在代码里，而在**口径**里。

我做了这个项目，起因是发现自己报出去的数字**被自己的引擎 bug 改过**，而且我事先完全不知道：

| 我最初报的数字 | 修复后的真实数字 | 差异 |
|---|---|---|
| 年化 6.78%，最大回撤 -13% | 年化 8.02%，最大回撤 **-8.91%** | **回撤差了 4.09 个百分点** | <!-- vlab:fix-summary -->
| "回测覆盖 2015–2026" | 实际用了 2001–2026 数据 | **穿越了时空** |

三个缺陷，每一个都足以让结论**完全反转**：

| 缺陷 | 后果 | 修复 |
|---|---|---|
| **跨市场休市日未对齐** | 休市日持仓被计为 0 → 测出 **-90% 回撤**、1618% 波动 | forward-fill 对齐 |
| **货币 ETF 收益蒸发** | 净值恒定 100、收益以份额派发 → "全现金"年化显示 **0%**（真实 1.67%） | 按 1.8% 年化合成 |
| **权重过度归一化** | 未上市资产的权重被挤到少数可交易资产 → 制造出虚假的 **-30% 单年跌幅** | 超额权重留在现金 |

**这些 bug 现在每一个都有专门的回归测试钉死**（`tests/test_regressions.py` + `tests/test_property.py`，**801 <!-- vlab:test-count=801 --> 个测试**，几秒跑完）。

这不是"顺手加的测试"，这是这个项目**最有价值的资产**。因为如果这些测试不存在，下一个人随时可能把它们改回去，而你永远不会知道。

还有一个缺陷比上面三个更隐蔽 —— 它不会让结论反转，只会让懂行的人**不再往下看**：

| 缺陷 | 后果 | 修复 |
|---|---|---|
| **Sortino 的下行标准差算错了分母** | 只在亏损日内部求样本标准差（分母 `亏损天数−1`），而不是对全部 N 期求 `min(r,0)²` 的均值。下行波动因此虚高约 **1.54 倍**，面板上出现 **Sortino 0.82 < Sharpe 0.86** 这种一眼就不对的组合 | 分母改为总期数 N，两套引擎同步（Python + 浏览器 JS） |

为什么必须修：任何做过组合分析的人看到 Sortino 低于 Sharpe，第一反应都是"公式写错了"，然后关掉页面 —— 而这个项目最需要的正是这类读者的信任。它也是**最容易自检**的一条：下行波动只统计坏的那一半，永远 ≤ 总波动，所以在正超额收益下 **Sortino 必然 ≥ Sharpe**。这条现在由 `test_sortino_not_below_sharpe_when_excess_positive` 钉死，另有两个测试钉住分母必须是 N。

还有一类问题不是算错，而是**说法跟不上数据**。面板的「方法论与已知局限」曾经写死一句「样本内夏普 0.50 → 样本外 0.89，未见衰减」，而同一页的沙盒面板用当期数据算出来是 **0.93 → 0.78（−0.15）**。两个结论同屏出现，谁先看到都会觉得这个站在自欺 —— 而它恰恰是拿"诚实"当卖点的。 <!-- vlab:bug-story -->

根因是那句话原本是**字面量**。现在样本外结论与费率敏感性都在构建期现算：同一条配置分别在 50% 与 70% 两处切分，两次结果都摊开写 —— 切在 `2022-12-23` 是 0.76→1.05，切在 `2024-07-19` 是 0.93→0.78。**结论随切分点翻转**，所以页面直说「单点样本外检验不能当作稳健性证据」，而不是挑一个好看的写上去。这条由 `TestMethodologyIsComputed` 钉死：静态列表里一旦再出现写死的样本外/费率数字，测试就红。 <!-- vlab:split-points -->

还有第 4 个问题，是**口径**而非代码：**窗口偏差**。用后来才上市的 ETF 从 2001 年开始回测，等于让未来的资产提前入场。所以本项目强制区分两个窗口：

- **窗口 A｜投资现实口径 2019–至今（2019-01-18 ~ 2026-12-01）** — 起点为所有可投标的均已上市的最早交易日（红利低波 ETF 上市日）。这是现实中可执行的主口径。 <!-- vlab:window-a -->
- **窗口 B｜长口径 2008–至今（含同口径指数代理）（2008-07-01 ~ 2026-12-01）** — 对上市较晚的 ETF，用**同一指数**的同口径历史代理补齐上市前那段（逐个检验相对漂移与接缝连续性），覆盖 2008 金融危机；红利低波、国债、货币 ETF 没有可用的同口径代理，它们在 2008–2013 的权重留在现金里。用于检验极端行情下的抗跌能力，不代表可直接执行。 <!-- vlab:window-b -->

**两个窗口的结论必须分开陈述，混用即为误导。**

---

## 📖 我从这个项目里学到的最重要的一件事

这个项目最有价值的部分，不是代码，是**一次失败**。

我原本只是想做一个自己的资产配置回测面板 —— 知道自己想配哪些资产，想知道"这么配到底行不行"。很自然地写了个回测脚本，跑出来一条漂亮的净值曲线，然后给自己报了个数字：

> *年化 6.78%，最大回撤 -13%。*

然后我意识到，**我不知道这个数字是不是真的**。

于是我把这个"脚本"重构成了一个正经的系统：真实的行情源、跨市场对齐、交易成本、双窗口、指标校验。然后写了回归测试。然后……测试立刻抓出了四个 bug。

| # | 缺陷 | 它让我的数字变成什么 | 真相 |
|---|---|---|---|
| 1 | 跨市场休市日未对齐 | 回撤 **-90%**、波动 1618% | A股和美股休市日不同，缺报价那天持仓被计成 0 |
| 2 | 货币 ETF 收益蒸发 | "全现金"年化 **0%** | 货币基金净值恒定 100，收益以份额派发，价格数据里根本看不到 |
| 3 | 权重过度归一化 | 2008 年单年 **-30%**（假的） | 我把权重归一到 1，未上市资产的钱被挤到少数能买的资产上 |
| 4 | 窗口偏差 | "回撤只有 -13%" | 从 2001 年开始回测，却用 2014 年才上市的 ETF —— 穿越了时空 |

第 4 条最阴险。它不是代码 bug，是**口径 bug** —— 代码完全正确，结论依然完全错误。

修复之后，同一套配置、同一个 2019 至今的窗口：

| | 我最初报的 | 修复后 | 差异 |
|---|---|---|---|
| 最大回撤 | **-13%** | **-8.91%** | **差 4.09 个百分点**（比例 1.46 倍） | <!-- vlab:fix-maxdd-row -->
| 年化 | 6.78% | **8.02%** | 差 1.24 个百分点 | <!-- vlab:fix-cagr-row -->

> 注：`-13%` 与修复后的回撤（见上表）之差是**百分点**不是"倍"。早期版本这里写成"回撤被低估了 4 倍"——**这正是本项目要消灭的那类单位混用错误**（把几个百分点说成了 4 倍），修正于此。

而如果我从来没建这个系统、从来没写那条测试，我会拿着 -13% 这个数字去做真实的投资决策，并且永远不会知道自己错了。

### 然后我又亲手制造了第 5 个 bug

重构到一半，我把 `_rebalance()` 拆成独立函数。里面写着：

```python
def _rebalance(cash, pos, ...):
    ...
    cash -= cost          # ← 这一行，什么都没改变
```

`cash` 是 float。Python **按值传递**。这行代码扣减的是一个函数内的副本，调用方的 `cash` 一分没少。

结果：**买入从不扣钱，权益凭空膨胀**。

我写的那条"现金策略年化应接近 1.8%"的测试，当场报错：

```
AssertionError: 23.65 not less than 0.025
```

**23.65%** —— 一个应该只有 1.8% 的现金策略，跑出了 13 倍。

如果测试没在那里，这会是我交付给你的"优化成果"。

### 这就是为什么这个仓库长这样

- 每个历史 bug 都有**一条专属回归测试**，注释里写清楚它曾经造成什么
- CI 在 Python 3.9–3.12 上跑同一套测试
- README 里明晃晃写着**这是回测，不是投资建议**

**回测系统的价值不在于它能算出多漂亮的曲线，而在于它会告诉你哪里算错了。**

---

## 真实结论 / What the backtest actually says

初始本金 100 万元，佣金 5bp + 滑点 3bp，月度调仓。

**窗口 A（2019 至今，可执行口径）**

<!-- vlab:win-a-table:start -->
| 策略 | 年化 | 最大回撤 | 夏普 | 期末净值 |
|---|---|---|---|---|
| 纯标普500 | **14.03%** | -33.07% | 0.66 | ¥3,002,637 |
| 纯黄金 ETF | 12.10% | -39.73% | 0.63 | ¥2,602,127 |
| 纯红利低波 | 11.23% | -16.53% | 0.59 | ¥2,438,750 |
| 12 资产等权 | 10.33% | -16.15% | **1.02** | ¥2,277,486 |
| **Steve 配置 + 黄金择时** | 8.31% | **-8.86%** | 0.93 | ¥1,951,840 |
| **Steve 配置（静态）** | 8.02% | **-8.91%** | 0.88 | ¥1,907,442 |
| 60/40 组合 | 6.82% | -10.47% | 0.59 | ¥1,737,319 |
| 纯沪深300 ETF | 5.50% | -44.64% | 0.19 | ¥1,565,928 |

<!-- vlab:win-a-table:end -->

**窗口 B（2008 至今，含金融危机）**

<!-- vlab:win-b-table:start -->
| 策略 | 年化 | 最大回撤 | 夏普 | 期末净值 |
|---|---|---|---|---|
| 纯标普500 | **10.57%** | -47.40% | 0.46 | ¥7,174,252 |
| 12 资产等权 | 7.52% | -16.15% | **0.72** | ¥4,142,749 |
| 7 资产等权（指数代理） | 5.29% | -33.19% | 0.26 | ¥2,745,501 |
| **Steve 配置 + 黄金择时** | 5.20% | **-10.56%** | 0.57 | ¥2,703,407 |
| **Steve 配置（静态）** | 5.04% | **-10.08%** | 0.54 | ¥2,621,534 |
| 纯沪深300 ETF | 4.24% | -52.86% | 0.10 | ¥2,256,536 |

<!-- vlab:win-b-table:end -->

### 结论说实话就是

**这套配置的价值是压回撤，不是提收益。**

<!-- vlab:conclusion:start -->
- 窗口 B 跨 18 年含 2008 危机：Steve 配置回撤 **-10.08%**，同期纯沪深300 是 **-52.86%**、纯标普500 是 **-47.40%**
- 代价是年化少赚 **5.54 个百分点**（5.04% vs 10.57%）
- **黄金分档择时只小幅改善**（年化 +0.30pp，回撤 -8.91% → -8.86%）
- **MA200 趋势风控层无效** —— 对 2008 年回撤无改善，保留反而增加复杂度，建议移除。

<!-- vlab:conclusion:end -->

如果你要的是最高收益，这套配置是错的答案。如果你要的是"18 年不被打爆"，它可能是。

---

---

## 资产池 / Universe

想把自己的配置丢进来回测，需要知道标的代码。

<!-- vlab:universe-table:start -->
| 代码 | 名称 | 类别 | 原始起点 | 可用起点 | 备注 |
|---|---|---|---|---|---|
| `sh510300` | 沪深300ETF | A股宽基 | 2012-05-28 | 2005-04-08 | 接 ixsh000300 代理补齐上市前那段（漂移 -0.75%/年）；2014 年与跟踪指数对不上账，整段裁掉 633 天 |
| `sh510880` | 红利ETF | 红利 | 2007-01-18 | 2008-07-31 | 接 ixsh000922 代理补齐上市前那段（漂移 +0.02%/年）；2008、2009、2010、2011、2012、2013、2014 年与跟踪指数对不上账，整段裁掉 1890 天；复权伪影段整段丢弃 486 天 |
| `sh512890` | 红利低波 | 红利 | 2019-01-18 | **2019-01-18** | 不接 ixsh000922 代理：相对漂移 +3.38%/年 超过门槛 ±2%/年，接缝会造出假台阶；决定窗口 A 起点（按真实上市日算） |
| `sh512800` | 银行ETF | 红利 | 2017-08-03 | 2017-08-03 | 无同口径代理：银行 ETF：本地没有银行指数的历史数据 |
| `sh518880` | 黄金ETF | 黄金 | 2013-07-29 | 2004-11-19 | 接 usGLD.OQ 代理补齐上市前那段（漂移 -0.00%/年） |
| `sh511010` | 国债ETF | 债券 | 2013-03-25 | 2013-03-25 | 无同口径代理：国债 ETF：本地没有中债长历史指数数据 |
| `sh511990` | 货币ETF | 现金 | 2013-03-13 | 2013-03-13 | 净值恒定 100，按 1.8% 年化合成；无同口径代理：货币 ETF：本质是现金的替代，不存在风险暴露代理 |
| `sh513100` | 纳指ETF | 美股 | 2013-05-15 | 2001-01-03 | 接 usQQQ.OQ 代理补齐上市前那段（漂移 -0.16%/年） |
| `usSPY.OQ` | 标普500 | 美股 | 2001-01-02 | 2001-01-02 | 全收益近似（1.3%/年） |
| `usXLF.OQ` | 美股金融 | 红利 | 2001-01-02 | 2001-01-02 | 全收益近似（2.2%/年） |
| `usQQQ.OQ` | 纳指100 | 美股 | 2001-01-02 | 2001-01-02 | 全收益近似（0.6%/年）；长窗口代理源：接 sh513100 |
| `usAGG.OQ` | 美债 | 债券 | 2005-01-03 | 2005-01-03 | 全收益近似（2.0%/年） |
| `usGLD.OQ` | 美股黄金 | 黄金 | 2004-11-18 | 2004-11-18 | 长窗口代理源：接 sh518880 |
| `usSLV.OQ` | 白银 | 金属 | 2006-04-28 | 2008-07-25 | 复权伪影段整段丢弃 564 天 |
| `usIWM.OQ` | 罗素2000 | 美股 | 2005-01-03 | 2005-06-10 | 全收益近似（1.4%/年）；复权伪影段整段丢弃 110 天 |
| `usUUP.OQ` | 美元指数 | 汇率 | 2007-03-01 | 2007-03-01 |  |
| `ixsh000300` | 沪深300指数 | 指数 | 2005-04-08 | 2005-04-08 | 长窗口代理源：接 sh510300 |
| `ixsh000922` | 中证红利 | 指数 | 2008-07-31 | 2008-07-31 | 长窗口代理源：接 sh510880；候选代理源：sh512890（已拒绝） |
| `ixsh000015` | 上证红利 | 指数 | 2005-01-04 | 2005-01-04 | 仅作基准指数 |
| `ixsh000905` | 中证500 | 指数 | 2007-01-15 | 2007-01-15 | 仅作基准指数 |

<!-- vlab:universe-table:end -->

> **「原始起点」是行情缓存里第一天，「可用起点」是引擎真正能用的第一天** ——
> 两者不一样是因为脏行情被整段裁掉（复权伪影）、上市前那段可能由同口径指数
> 代理接上。每一行的备注写明了它被做过什么手脚。这张表由
> `docs/report.json` 现算生成，数据一刷新它就跟着刷新。

**代码命名规则**：`sh`/`sz` = A 股 ETF，`ix` = 指数，`us` = 美股（`.OQ` = 纳斯达克报价源）。

**想回测自己的配置？** 提一个 Issue，格式见 [Issue 模板](.github/ISSUE_TEMPLATE/strategy_request.yml)。
或者直接读 [CONTRIBUTING.md](CONTRIBUTING.md) 的「想加一个自己的策略」。

---

## 🌐 浏览器里也能回测 / Backtesting in the browser

在线演示是 GitHub Pages —— **纯静态站，没有后端**。所以面板里的
「自定义策略沙盒」不能只依赖 `POST /api/sandbox`：那样陌生人点
「跑回测」只会看到一个 404。

解法是把**处理后的行情矩阵**随站点一起发布，让浏览器自己回测：

```
docs/market.js     价格矩阵
                   —— 货币基金合成、分红近似、美元换人民币全部已应用
src/vlab/web/sandbox.js   浏览器端回测引擎（零依赖，纯 JS）
```

当前产物大小：`docs/market.js` 1.7 MB（gzip 721 KB）、`docs/data.js` 988 KB（gzip 276 KB）、`docs/index.html` 3 KB（gzip 1 KB）。 <!-- vlab:artifact-sizes -->

面板启动时探测一次后端：有后端就用后端，没有就自动降级到浏览器内引擎。
**两条路径给出的数字完全相同** —— 不是"差不多"，是逐位一致。

这一点没有靠信任，而是靠 CI：

```bash
python3 scripts/parity_fixture.py   # 生成 10 组用例的 fixture
node    scripts/parity_check.js      # 6376 项断言，JS 引擎 ≡ Python 引擎
```

任何一个指标对不上，CI 就红。这条检查也在每日数据刷新后跑 ——
行情变了导致口径漂移，必须**响亮地失败**，而不是让静态站悄悄给出不同的数字。

> 为什么值得单独说：这是"诚实的回测"这条立意的延伸。
> 一个只在自己机器上跑得通的回测，和一个在任何人浏览器里都能跑、
> 且数字与后端一致的开源回测，可信度不是一个量级。

`src/vlab/web/sandbox.js` 本身是零依赖的单文件，可以直接抄走用。
它复刻了引擎最容易错的三处语义（当日无价资产剔除、超额权重留在现金、
现金计息在调仓之后），这也是它值得被逐行对照 Python 端的原因。

---

## 特性 / Features

- **Python 侧零第三方运行时依赖** — 计算核心只用 Python 标准库，`git clone` 就能跑；
  前端是 React（只在构建期依赖，见 [ADR-008](docs/decisions/ADR-008-react-frontend.md)）
- **零 CDN 前端** — React 组件化 + 手写 SVG 图表，页面不加载任何 CDN 资源；
  **双击 `docs/index.html` 就能离线使用**（`file://` 下浏览器会拦截 `fetch`，面板会自动退回同目录的 `data.js`）
- **真实行情数据** — 腾讯 ifzq（A股/港股）+ 新浪（美股全历史），自动分页 + 本地缓存
- **完整绩效指标** — CAGR / Vol / Sharpe / Sortino / Calmar / 最大回撤区间定位 / 年度收益链式还原
- **双窗口诚实口径** — 强制区分"可执行"与"长周期代理"
- **回归测试钉死每个历史缺陷** — 801 个测试（策略 59 + 房产 48 + 有效性 30 + 沙盒 29 + 前后端对拍 32 + 代理 30 + 汇率 24 + 来源与语义 32 + 校验与体检 28 + 决策契约 30 + 账户状态 28 + 数据 15 + 文档 58 + 时间一致性 14 + 领域基础 35 + 财富模型 59 + 财富引擎 47 + 接口契约 47 + 持久化 43 + 账本 26 + 导入 21 + 行情 32 + 安全 27 + 性能 7） <!-- vlab:test-breakdown=801 个测试（策略 59 + 房产 48 + 有效性 30 + 沙盒 29 + 前后端对拍 32 + 代理 30 + 汇率 24 + 来源与语义 32 + 校验与体检 28 + 决策契约 30 + 账户状态 28 + 数据 15 + 文档 58 + 时间一致性 14 + 领域基础 35 + 财富模型 59 + 财富引擎 47 + 接口契约 47 + 持久化 43 + 账本 26 + 导入 21 + 行情 32 + 安全 27 + 性能 7） -->，几秒跑完
- **交互式面板** — 两个窗口共 26 <!-- vlab:n-strategies=26 --> 条策略曲线同屏净值/回撤对比，图例可开关，表格可排序，中英双语
  （EN 模式下策略名、窗口名、标的名、配置分层、场景说明**全部**切英文，CI 有一条断言专门守这件事）
- **面板把数据来源摆在明面上** — 新增「数据来源与覆盖」一节：每个标的**引擎真正有价的第一天**（不是上市日、也不是抓取起点）、最后一天、被裁掉多少天、接了哪个代理、美元资产用的哪个汇率源、缓存有没有缺口，全部现算（EN 模式有对应的英文孪生）
- **沙盒在静态站上也能跑** — 浏览器内置一份 JS 回测引擎，与 Python 引擎**逐位一致**
  （CI 用 node 对拍跑 6376 项断言）；GitHub Pages 没有后端也不影响
- **房产模块：持币 vs 持房** — 月供摊还、租金税费、空置损耗、买卖税费全建模；
  输出保本租金、保本房价年化、一次性跌幅，以及「房价 × 租金 × 利率」敏感性网格
- **房产面板把假设逐条摊开** — 「结论是被什么撑起来的」必须看得见：租金、利率、
  空置损耗、税费、物业费逐条列出（中英成对），**没参与计算的假设会被标成
  「未计入」并说明原因**（例如卖出端税费：这套模型按市值计价、到期不卖出，
  所以它并没有被扣过 —— 混在"已计入"里就是在骗人）
- **房产面板说清楚数字覆盖哪几年** — 「终值」必须带时间跨度：投影区间
  （哪天到哪天）、投影年数、**房价年化涨幅假设**都摆在明面上；
  持币侧情景说明（"这是外推，不是预测"）也从报告搬到了页面上 ——
  披露写在 JSON 里而读者看不见，等于没披露
- **面板把自己的自证数据摆出来** — 参数网格搜索的三行、样本内选中的参数、
  **先知基线**、**overfit gap**、样本外退化，连同**成本假设**（佣金 5bp +
  滑点 3bp）和现金计息 / 汇率换算两组对照回测，都从报告搬到了页面上 ——
  "这套数字经得起参数选择吗"的答案，属于读者，不属于 JSON
- **防未来函数护栏** — 策略只能看到"截至当天"的数据；读 `mat[c][i+1]` 直接抛
  `LookAheadError`，把静默的作弊变成响亮的错误
- **自定义策略有效性检验** — 样本内/样本外切分、参数网格搜索（含 overfit gap
  与先知基线）、滚动前推；CLI 一条命令出报告
- **CI 覆盖 Python 3.9–3.12** + GitHub Pages 静态站

---

## 🌐 中英双语不是加个按钮就完了

面板右上角有个 `EN` 按钮。早期版本按下去，标题变英文了，但**策略名还是中文**
（"纯标普500"），标的列表还是中文（"沪深300ETF"）—— 对英文读者来说，
这比没有这个按钮更糟：它让人以为这个项目只做了一半。

所以补齐了整条链路：

- **策略名** — `src/vlab/strategies.py` 的注册表加了 `label_en` / `note_en`
- **窗口名** — `src/vlab/windows.py` 加了 `window_label_en()` / `window_note_en()`
- **标的名** — `src/vlab/engine.py` 的 `ASSET_NAMES_EN`（英文名的单一权威源）
- **配置分层 / 场景说明** — `src/vlab/report.py` 的 `_allocation_table()` 与
  `src/vlab/property.py` 的 `scenario_label_en`
- **前端** — `webapp/src/lib/i18n.js` 的 `nm()` / `nt()` / `assetName()` 三个取名助手
- **纯前端沙盒** — `src/vlab/web/sandbox.js` 的 `NAME_EN`（与 Python 端逐字一致，
  由 `scripts/verify_site.py` 对拍）

守卫有三道：

1. `scripts/browser_check.js` — 切到 EN 后扫描 `#app` 全文，**一个汉字都不许有**
2. `scripts/backend_check.js` — 同样扫一遍，但走**后端**模式（验证后端也带英文名）
3. `tests/test_parity.py::TestEnglishCoverage` — 报告里的每条策略、每个窗口、
   每个标的、每行配置都必须有英文名，且英文名里不能含中文

静态页头、页脚、免责声明一直是**中英并排**（两种读者都能看到自己那半），
动态渲染的部分则跟随 `EN` 按钮切换。

## 📖 延伸阅读

- **[回测数字最危险的地方：它看起来太像真的了](https://postcodeengineering.com/backtest-validity/)**
  — 四个能反转结论的引擎缺陷、防未来函数护栏、以及样本外有效性检验的实测。
  英文：[The most dangerous part of a backtest is that it looks too real](https://postcodeengineering.com/backtest-validity/)
- **[外部静态审查的逐条回应](docs/REVIEW_RESPONSE.md)** — 一份审查列出 12 处可能的问题，
  这里逐条给出复现方法、实测数字与处理方式；不成立的也照样写清楚；
  外加七轮自查挖出的 20 余条（数字漂移、乱码、测试数口径、产物没重建……）。
  **第二轮审查（10 个新问题 + 四个基础模型 + 反证引擎 + 八条不变量）**
  的逐条回应在[第十一节](docs/REVIEW_RESPONSE.md#十一第二轮外部静态审查基线-64f4ea8的逐条回应)，
  原文逐字保存在[这里](docs/REVIEW_ROUND2.md)。
  ([Response to the external code review](docs/REVIEW_RESPONSE.md))
- **[文档索引](docs/README.md)** — 26 万字文档怎么读：按「想知道结论 / 要改代码 / 在审这个项目」
  三类读者归位。
- **[系统不变量](docs/INVARIANTS.md)**（审查给的八条 + Phase 5b 新增的第九条）— 「追加未来行情不得改写历史交易」这类规矩，
  每一条现在由哪个测试盯着、还差什么、以及**破坏机制后测试会不会红**。
- **[vlab V1.0：个人财富账本的代码级盘点与迁移计划](docs/architecture/CODEBASE_ASSESSMENT.md)**
  — 在给现有回测引擎旁边长出财富账本之前，先把仓库真实盘一遍：哪些能力可以直接搬、
  哪些语义与账本冲突、哪些地方写死了路径、哪些是必须先修的债。
  配套：[迁移计划](docs/architecture/MIGRATION_PLAN.md)、[PRD](docs/prd/V1_PRD.md)、
  [领域模型](docs/domain/DOMAIN_MODEL.md)、[数据库 Schema](docs/database/SQLITE_SCHEMA.md)、
  [净资产计算规范](docs/methodology/NET_WORTH_CALCULATION.md)、[ADR](docs/decisions/ADR-001-local-first.md)。
  **当前进度**：Phase 0（盘点与计划）已完成 —— 17 篇设计文档；
  Phase 1（领域基础）已落地 `src/vlab/core/` 与 `src/vlab/domains/`
  （金额用 Decimal、禁止隐式跨币种、估值来源可追、持仓由流水重算）；
  Phase 2（SQLite 持久化）已落地 `src/vlab/infrastructure/`
  （每次连接强制外键、顺序幂等迁移、19 个仓储、备份恢复）；
  Phase 3（财富账本）已落地 `src/vlab/application/`
  （一次操作一个事务、错了用冲正不删数据、CSV 导入 staging → 校验 → 提交、
  重复导入同一份文件不产生重复交易）；
  Phase 4a（行情落地）已落地 `src/vlab/infrastructure/market_data/`
  （缓存写盘原子化、缓存永远不许变短、接缝跳变拒绝合并、
  脏行打标隔离而不是删掉、每一行行情落进 `market_quotes` 并带 provenance）；
  Phase 4b（代理质量）已落地 `src/vlab/core/risk_profile.py`
  （代理链也过清洗管道、接缝的「预测」与「观测」分成两个字段、
  年化跟踪误差与风险侧七项指标 —— 算不出来一律 `None`，不给 0；
  跨市场代理按**信息时点**对齐 —— QDII 代理不再拿一个「还没发生的收盘」
  去跟 ETF 比，实测相关性由 0.17 回到 0.63）；
  Phase 4c（汇率）已落地 `src/vlab/core/currency.py` + `engine.load_fx_table()`
  （汇率是一张**多币种对表**，按日期取值、每条汇率带自己的日期；
  拿不到汇率的那一天**没有本位币价格** —— 不再按美元原价凑数，
  缺了多少天由报告讲明白；币种改为显式声明，不再从代码前缀猜）；
  Phase 4d（来源与语义）已落地 `src/vlab/semantics.py` + `core/provenance.py`
  （每一行行情都说得出是从哪儿来的：真实行情 / 模型合成 / 代理拼接；
  回测口径从一根 `use_proxy` 开关改成**三种实验语义** ——
  可投 / 事后重建 / 时点；报告里把长窗口**两种语义各跑一遍**：
  同一交易日历、同一窗口，重建口径年化 +5.03%，时点口径 +4.25%，
  差 0.79 个百分点 —— 这就是长窗口里来自后见之明的那部分）。
  **落库这条线也接上了**：`python3 -m vlab land` 把引擎实际用的那一串价格
  落进 `market_quotes`，**逐行**带来源标记 —— 代理段落进去是 `proxy`，
  合成段落进去是 `synthetic`；库里那一行与报告里那一行**逐字相等**。
  四层新代码都在既有回归测试与 6376 项前后端对拍之上变绿 —— 回测引擎一行未动。
  **本轮新增**：按第二轮审查的意见，窗口 A 的可投起点改由**真实行情**算出
  （不再取接了指数代理的矩阵 —— 那会让「这个标的能不能投」取决于事后
  才做出的代理准入决定），并配了一个**做过对照组验证**的守卫。
  **Phase 5a（输入契约）已落地** `src/vlab/core/validation.py` + `vlab doctor`：
  坏数据在**入口**就报错，不许在深处静默 —— 零价、NaN、日期重复或逆序、
  长度对不上，一律抛 `ValidationError`，并说清是哪只标的、哪一天。
  以前这些不是崩溃，是**假结果**（零价被顶成 `1e-12` → 净值 `1e19`；
  NaN 被悄悄删掉 → CAGR 与最大回撤报出两个不可能同时为真的数）。
  配套一条体检命令 `python3 -m vlab doctor`：把缓存里的脏点一次找出来
  （实测 22 个文件、3 个有问题、0 处裁不掉），而不是让回测在半夜崩掉。
  **Phase 5b（决策契约）已落地** `src/vlab/core/decision.py`：
  策略的决定要**说清楚** —— `HOLD`（不动）/ `REBALANCE`（调到目标权重）/
  `LIQUIDATE`（清仓）三选一。以前策略返回 `None` 与返回 `{}` 是一回事，
  而且都等于「清仓」：一个**忘了写 `return`** 的策略，会在某次调仓日变成
  一次无声的全仓卖出。现在 `None` 直接报错（并说清该用哪个动作），
  旧的权重字典写法仍可用（会打一声弃用警告）。
  **顺带修掉一个真 bug**：动量策略的预热期旧代码返回 `{}`，在旧语义下
  等于清仓 —— 刚建仓就被自己清掉，现在预热期是「不动」。
  这一轮**数字一个没变**：26 个「窗口 × 策略」组合的年化 / 回撤 / 夏普 /
  期末净值与改动前逐项相等，6376 项前后端对拍不变。
  **Phase 5c（连续账户）已落地** `src/vlab/core/account.py`：
  滚动前推（walk-forward）过去每折都**重跑完整历史**再切段，折与折之间继承的
  是"这个参数在全部历史里的模拟结果"，不是"上一折执行完留下的持仓和现金"；
  拼接又把每段按自己第一天重新归一，**切换那天的涨跌直接被抹掉**。
  现在有了一个显式的 `AccountState`（现金 + 持仓份额，不可变，负现金等坏状态一律拒），
  每折执行完把**现金和持仓**交给下一折接着走，拼接出来的是同一条净值路径。
  **视野仍然是完整历史**（窗口外不调仓不计息不记账，但策略看得见全部行情，
  预热不丢）—— 这两件事分开，是这轮设计的关键。
  实测（窗口 B，真数据，动量网格 4 折）：年化 7.98% → **7.43%**、
  夏普 0.514 → **0.469**、累计净值 2.331 → **2.074**；
  旧口径凭空多出来的那部分，就是切换日涨跌被抹掉攒出来的。
  这一轮**只动了有效性检验这条线**，主回测引擎的数字一个没变。
  **Phase 5d（账本侧引擎）已落地** `src/vlab/domains/wealth/valuation.py`
  + `src/vlab/application/wealth.py`：
  净资产过去只存在于文档的公式里 —— `wealth_snapshots` 表在、仓储也在，
  但**没有任何一处真的算过**，回测侧与账本侧两套记账逻辑从没对过账。
  现在有了确定性的净资产引擎（纯函数：账本 + 估值 + 汇率 → 资产负债表）、
  快照的**双时间轴**（"当时看到的"与"今天重算的"是两个数，差多少能算出来），
  以及**变化归因**（Δ净资产 = 市场变动 + 外部现金流 + 残差；买卖本身不算市场变动）。
  口径上定了一件事：**现金只算一次** —— 账本里"银行存款"是一条资产（金额来自估值），
  流水算出的现金只用来核对；两份对不上就按币种点名差额，不许悄悄取一个数。
  **顺带发现规格书自己的 Golden 基准算错了 210,000**：按 §7.1 给的输入推出来是
  总资产 8,660,000、净资产 **6,660,000**，而文档里写的 6,870,000
  从 PRD 首次提交起就在仓库里，从未被任何实现代码核对过（因为净资产计算此前
  只存在于文档里）—— 已按输入更正：输入一个没动，合计是推导出来的。
  这一轮**同样没有改动回测引擎的任何一行**：新增的都在账本侧，
  并且给两边加了一条交叉对拍 —— 同一笔买卖，回测侧与账本侧算出的现金与份额必须完全相同；
  账本少记 10 万时两边必须对不上。

---

## 快速开始 / Quick start

**方式一：从源码运行（无需安装，无需联网）**

```bash
git clone https://github.com/aazh2026/vlab.git
cd vlab

# 跑测试（无需安装依赖，无需联网）
python3 -m unittest discover -s tests -v

# 抓取行情数据（约 9MB，缓存到 data/）
PYTHONPATH=src python3 -m vlab fetch

# 生成回测报告
PYTHONPATH=src python3 -m vlab report

# 把行情落进数据库（逐行带来源标记：真实 / 合成 / 代理拼接）
PYTHONPATH=src python3 -m vlab land --db vlab.db

# 体检：把缓存里的脏点一次找出来（零价 / NaN / 重复日期 / 长度对不上）
PYTHONPATH=src python3 -m vlab doctor

# 启动本地面板 → http://127.0.0.1:8765
PYTHONPATH=src python3 -m vlab serve
```

**方式二：Homebrew 安装（已上线可用，装完不需要额外依赖）**

```bash
brew tap aazh2026/vlab
brew install aazh2026/vlab/vlab

vlab test          # 跑回归测试
vlab fetch && vlab report && vlab serve
```

Formula 位于 [`aazh2026/homebrew-vlab`](https://github.com/aazh2026/homebrew-vlab)，当前追踪 **v1.1.1**。

**方式三：pip 安装（零第三方运行时依赖，Python 3.9+）**

包已构建并由 CI 校验（wheel + sdist、`dependencies = []`）。**PyPI 发布正在走流程中**，
在此之前可以直接从 GitHub Releases 装：

```bash
pip install https://github.com/aazh2026/vlab/releases/download/v1.1.1/vlab-1.1.1-py3-none-any.whl

vlab --help
vlab test          # 回归测试
```

PyPI 上架后即为 `pip install vlab`。

> 三种方式产出的结果完全一致——引擎、指标、面板是同一份代码，
> 差别只在于是从 wheel 安装、从 brew 安装，还是从工作区运行。

**在线体验**：<https://postcodeengineering.com/vlab/>

---

## 作为库使用 / Use as a library

```python
from vlab import engine, strategies, windows

series = engine.load_series()
dates  = engine.trading_dates(series)
mat    = engine.align(series, dates)

# 切到"投资现实口径"
D, M = windows.slice_window(dates, mat, "A")

# 跑策略
res = engine.backtest(strategies.STRATEGIES["steve"].fn, M, D,
                       start_cash=1_000_000, fee_bps=5, slip_bps=3)
metrics = engine.metrics_of(res["curve"])
print(engine.fmt(metrics, "Steve"))
```

写自己的策略只需返回一个函数：

```python
def my_strategy(date, mat, dates, i):
    # 只能看到当日及之前的数据
    return {"sh512890": 0.5, "sh518880": 0.3, "sh511990": 0.2}
```

---

## 项目结构 / Layout

```
src/vlab/
  engine.py       回测引擎：权重归一化、成交、现金守恒
  metrics.py      指标计算：CAGR/Sharpe/Sortino/回撤区间/年度收益
  strategies.py   策略注册表
  windows.py      双窗口定义与切片
  datasource.py   多源行情抓取（腾讯 → 新浪 → Yahoo）
  report.py       报告构建（含免责声明、方法论、缺陷清单）
  property.py     房产模块：月供摊还、持币 vs 持房、敏感性网格
  guard.py        防未来函数护栏：策略只能读到 [0, i]
  validate.py     有效性检验：holdout / parameter_sweep / walk_forward
  web/            面板：server.py (标准库 HTTP) + api_v1.py (/api/v1 账本接口)
                    + app.js / app.css (React 构建产物) + index.html (壳页)
                    + sandbox.js (浏览器端回测引擎，与 Python 引擎逐位一致)
webapp/           前端源码（React 组件化，npm install 后 npm run build）
  src/App.jsx       视图骨架：仪表盘 / 账本 / 导入中心 / 数据中心 / 设置
  src/panels/       面板组件（净值曲线、回撤、年度收益、数据可信度…）
  src/views/        五个视图
  src/lib/          格式化、i18n、SVG 图表原语、报告加载
  src/state.jsx     全局状态 + localStorage 持久化
  build.mjs         esbuild 打包 → src/vlab/web/{app.js,app.css,index.html}
tests/
  test_regressions.py   三个历史缺陷 + 现金守恒 + 无未来信息
  test_property.py      摊还、盈亏平衡、敏感性网格
  test_validate.py      护栏拦截 + 样本外切分 + walk-forward
  test_sandbox.py       沙盒权重语义：现金、不转嫁、超配标记
  test_parity.py        前后端对拍 + 静态站两件套完整性
  test_api_v1.py        /api/v1 契约 + 三处安全修复
  test_docs.py          README 里的测试数字必须与实际一致（不再是手写的）
scripts/
  build_site.py         构建静态站（docs/ 是 Pages 发布目录）
  parity_fixture.py     生成对拍 fixture
  parity_check.js       node 对拍：JS 引擎 ≡ Python 引擎
  browser_check.js      浏览器实测（纯静态服务器，无后端）
  mobile_check.js       窄屏实测（无横向溢出 + 单列 + 按钮可点）
  live_check.js         对真实公网地址跑一遍浏览器实测
examples/
  momentum_rotation.py  可直接跑的自定义策略示例
scripts/
  build_site.py   构建 GitHub Pages 静态站（输出到 site/ 并同步到 docs/）
```

### 改前端要重新打包 / Rebuilding the front end

前端的源码在 `webapp/`，**构建产物**在 `src/vlab/web/app.js` 与 `app.css`
（也随 wheel 一起发布，所以 `pip install vlab` 装出来的包自带面板）。
改了 `webapp/src/**` 之后必须重新打包，否则站上跑的还是旧代码：

```bash
cd webapp && npm install && npm run build && cd ..
python3 scripts/build_site.py     # 同步到 site/ 与 docs/
```

`scripts/build_site.py` 会核对产物里带的**前端指纹**（`webapp/src/**` 的
sha256）与当前源码是否一致 —— 忘了重新打包，它会直接报错而不是默默发旧代码。
CI 里还有一道 `npm ci && npm run build && git diff --exit-code`：
入库的 bundle 必须能从源码逐字节复现。

---

## 🧪 用你自己的策略做有效性检验

**能，而且这是本项目最该被用的方式。**

引擎本来就能跑任意策略（一个 `weights_fn` 函数即可）。但"跑出数字"不等于"数字有效"——
一个策略在样本内跑出 25% 年化，可能只是因为参数挑得刚好适合那段历史。

所以本项目提供三样东西，让"有效性"这个问题有答案：

### 1. 防未来函数护栏（`vlab.guard`）

引擎以前把**完整价格矩阵**交给策略函数，策略写 `mat[c][i+1]` 就能读到未来价格——
引擎不报错、回测照样跑完、结果照样漂亮。

这等于给一个专门消灭"回测欺骗"的项目留了后门。现在策略只拿得到截至当天的视图：

```python
from vlab import guard

def cheat(date, mat, dates, i):
    return {"sh510300": 1.0} if mat["sh510300"][i + 1] is not None else {}

engine.backtest(cheat, mat, dates)
# → vlab.guard.LookAheadError: 策略试图读取未来数据：索引 1 超出当前可见范围 [0, 0]
```

负索引（`mat[c][-1]`）同样按真实长度解析，所以也会被拦下。
**偷看未来从静默的作弊变成了响亮的错误。**

### 2. 三种有效性检验（`vlab.validate`）

| 检验 | 回答什么问题 |
|---|---|
| `holdout` | 单次样本内/样本外切分，看成绩衰减多少 |
| `parameter_sweep` | 参数网格搜索 + 样本外验证，给出 **overfit gap** |
| `walk_forward` | 滚动前推，每段用历史选参数、在没见过的下一段上检验 |

`parameter_sweep` 的关键输出是 **overfit gap** 和 **先知基线**：

- `selected_oos` —— 样本内最优参数到了样本外还剩多少
- `oracle_oos` —— **直接用样本外最优参数**能拿多少（搜索偏差的上界）
- `overfit_gap = oracle_oos − selected_oos`（恒 ≥ 0：越大说明样本内挑出来的越可能只是运气） <!-- vlab:gap-formula -->

**差距越大，"样本内挑出来的最好"就越可能只是运气。**

实测一个动量轮动策略（lookback 20/60/120 三组参数）：

<!-- vlab:sweep:start -->
样本内最优 lookback=120  →  样本外夏普 0.152
先知基线 lookback=20     →  样本外夏普 0.439
overfit gap              =  0.287

<!-- vlab:sweep:end -->

样本内最"好"的那组，在样本外反而不如另一组 —— 这正是这个模块存在的意义。

### 3. 命令行入口

```bash
# 你的策略文件只需定义 weights_fn(date, mat, dates, index)
PYTHONPATH=src python3 -m vlab validate examples/momentum_rotation.py
```

`weights_fn` 现在要**说清楚**这一轮想做什么（Phase 5b）：

```python
from vlab.core.decision import StrategyDecision

def weights_fn(date, mat, dates, index):
    if 还没到可以动手的时候:
        return StrategyDecision.hold()          # 不动
    if 要清仓:
        return StrategyDecision.liquidate()      # 清仓
    return StrategyDecision.rebalance({"sh510300": 0.5, "sh510880": 0.5})
```

直接返回权重字典的老写法**仍然可用**（会打一声 `FutureWarning`），
但返回 `None` 会被直接拒绝 —— 以前 `None` 与 `{}` 都等于「清仓」，
一个忘了写 `return` 的策略会变成一次无声的全仓卖出。

输出全样本、窗口 A/B、以及样本内/样本外对比与衰减幅度：

<!-- vlab:validate-output:start -->
=== 全样本 ===
  全样本: 年化 7.98%  回撤 -46.52%  夏普 0.48  Calmar 0.17  交易日 6693
  窗口 A: 年化 5.85%  回撤 -28.49%  夏普 0.31  Calmar 0.21  交易日 2043
  窗口 B: 年化 8.62%  回撤 -28.49%  夏普 0.56  Calmar 0.30  交易日 4783

=== 样本外检验（切分日 2019-03-08）===
  样本内: 年化 9.45%  回撤 -46.52%  夏普 0.59  Calmar 0.20  交易日 4684
  样本外: 年化 4.91%  回撤 -28.49%  夏普 0.24  Calmar 0.17  交易日 2008
  年化衰减：-4.53 pp    夏普衰减：-0.34

<!-- vlab:validate-output:end -->

示例见 `examples/momentum_rotation.py`。

### 诚实说明

- **预热期**：策略只能看到当前日及之前。需要回看窗口的策略（如 60 日动量），
  `validate` 会在**完整历史上运行**再切分指标，预热天然可用。
- **样本外不重置资金**：`holdout` 连续运行后取子集，保留真实路径依赖。
- **walk-forward 现在是一个账户连续跨折**（Phase 5c）：每折选完参数、执行完，
  把**现金和持仓**交给下一折接着走，拼接出来的是同一条净值路径，
  不再是四段各自归一的曲线拼在一起。实测这让窗口 B 的年化从 7.98% 变成
  7.43%、夏普从 0.514 变成 0.469 —— 差的那部分，是旧口径把**切换那天的涨跌**
  抹掉攒出来的。
- **`holdout` 与 `walk_forward` 不是一回事**：`holdout` 只有一个切点、账户全程连续；
  `walk_forward` 有多个切点，中途换参数，账户也连续（Phase 5c 之后）。
- **账本侧也有同一个账户模型了**（Phase 5d）：净资产不再只是一条公式，
  而是一个确定性函数（账本 + 估值 + 汇率 → 资产负债表），而且**回测侧与账本侧
  现在会对账** —— 同一笔买卖，两边算出的现金与份额必须完全相同。
  账本侧缺估值、缺汇率、漏记流水都不会被悄悄填成 0，而是**点名差额**。
- 检验只回答"这段历史里有效吗"，**不回答"未来会有效吗"**。

---

## 🏠 持币 vs 持房 · 上海田林十一村

这个项目最初是为回答一个具体问题而写的：**同一笔钱，买房和拿在手里买理财，哪个更划算？**

面板底部现在有完整的房产模块（`src/vlab/property.py`），把这件事算清楚了：

**建模了什么**

- 等额本息月供（逐月摊还，末期精确归零）
- 租金收入、**出租税费**（房产税等 4%）、**空置与维修损耗**（5%）、物业费
- 买入端：契税、中介费、登记杂费；卖出端税费
- 房价按**月复利**路径外推，不是简单年化

**两种持币情景可切换**

- 货币基金 1.8% 年化（基准，容易核验）
- Steve 配置的**历史月收益率均值外推** —— 明确标注为外推，不是预测

**输出三个盈亏平衡点**

| 指标 | 含义 |
|---|---|
| 保本月租金 | 持房要持平，租金得涨到多少 |
| 保本房价年化涨幅 | 房价年化涨幅低于多少就持平 |
| 一次性跌幅 | 房价一次性跌多少才持平 |

**以及一个敏感性网格**（房价 × 租金 × 利率，5×5×3）

结论只在**整个网格符号一致**时才算稳健。否则面板直接标注「结论不稳健」。

### 当前占位假设下的结论（说实话版）

以 60 m²、单价 9 万/m²、月租 6000、首付 35%、房贷 3.0%/30 年、房价年化 +2% 计算：

- 毛租金回报 **1.33%**，扣税费与空置后净回报 **1.22%**，房贷利率 3.0% → **carry −1.78%**（负 carry）
- 3 年后：持币终值约 219 万，持房终值约 210 万，**差额约 −9.6 万**
- 换成 Steve 配置外推：持币终值约 267 万，差额扩大到 **约 −57 万**
- 敏感性网格 **75 格里只有 6 格持房占优** → **结论不稳健，会随假设翻转**
- 保本条件：月租要涨到约 **8.9 千**，或房价年化涨幅降到约 **2.6%** 以下

**换句话说：以这组假设，租房+理财在 3 年尺度上占优，而且优势不算大、也不稳健。**

### ⚠️ 这组数字不能直接拿去决策

**本模块不接入任何房产挂牌或成交数据。** 挂牌价是卖方报价，不是成交价 —— 用它算收益是最常见的自欺。

真实决策需要你**自己核验并填入**：

- 近 6 个月**网签成交**价（同小区、同面积段）
- **银行预审**给出的实际可贷额度与利率
- **税费**核定（契税、增值税及附加、个税、中介费）
- **贷款**预审批结果（房龄是否影响年限与成数）

这些数字全部在 `src/vlab/property.py` 的 `ASSUMPTIONS` 里，改完重跑 `python3 -m vlab report` 即可。
模块提供的是**计算框架与敏感性分析**，不是对市场的预测。

---

## 已知局限 / Known limitations

诚实清单，面板里也有：

| 项 | 说明 |
|---|---|
| **美股为全收益近似** | 按固定年化分红率调整原始价格，非精确股息再投资，会略微高估美股长周期收益 |
| **成交价取调仓日收盘价** | 不含日内择时能力，未建模开盘/收盘价差之外的市场冲击 |
| **黄金分档择时收益有限** | 年化仅 +0.30pp，回撤改善不明显；复杂度可能不划算 | <!-- vlab:limit-gold -->
| **MA200 趋势层已验证无效** | 保留在代码中仅作对照，建议实际使用中移除 |
| **网格搜索最优解存在明显搜索偏差** | 样本内挑出的最优参数到了样本外掉 0.287 夏普（overfit gap），先知基线才是上界 | <!-- vlab:limit-grid -->
| **ETF 早期历史依赖指数代理** | 窗口 B 用**同一指数**的同口径历史补齐上市前那段，并逐对检验相对漂移与接缝连续性。已代理：sh510300←ixsh000300、sh510880←ixsh000922、sh513100←usQQQ.OQ、sh518880←usGLD.OQ；已拒绝：sh512890←ixsh000922（相对漂移 +3.38%/年 超过门槛 ±2%/年，接缝会造出假台阶）；无代理：sh511010（国债 ETF：本地没有中债长历史指数数据）、sh511990（货币 ETF：本质是现金的替代，不存在风险暴露代理）、sh512800（银行 ETF：本地没有银行指数的历史数据）；门槛：相对漂移 ±2%/年、接缝跳变 ≤30% | <!-- vlab:limit-proxy -->
| **不含税费** | A 股红利税、基金赎回费、股息预扣税均未建模 |
| **闲置现金默认不计息** | 引擎默认 `cash_apy=0`（保守口径）。面板曾显示"按货币基金计息"却从未计息 —— 该谎话已删除，改为显式的"闲置现金年化利率"输入框（默认 0%），并在结果里如实披露利息金额。实测影响（Steve 配置，按 1.8% 计息）：窗口 A：年化 8.02% → **8.03%**（+0.01 pp），累计多 ¥1,675 元；窗口 B：年化 5.04% → **5.48%**（+0.44 pp），累计多 ¥225,761 元 | <!-- vlab:limit-cash -->
| **美元资产已做汇率换算** | ✅ 已修复：`engine.load_series()` 用缓存的 USDCNY（ECB 参考汇率 frankfurter.app，6635 个日点）把美元价换算成人民币。Steve 配置实测：年化 8.00% → **8.02%**，回撤 -8.97% → **-8.91%**。影响不大是因为人民币贬值与美股走弱部分抵消 | <!-- vlab:limit-fx -->
| **汇率数据起点 2000-12-29** | 早于全部美股标的上市日（2001-01-02），所以当前数据里**没有**"缺汇率就保留美元原价"的混合计价；汇率序列共 6635 个日点（2000-12-29 ~ 2026-12-01） | <!-- vlab:limit-fx-start -->
| **美股股息仍是固定年化率近似** | 引擎按 SPY 1.3% / XLF 2.2% / QQQ 0.6% / AGG 2.0% / IWM 1.4% 调整原始价格，非精确股息再投资。这是**当前最大的剩余数据近似** |
| **缓存残缺会改变结果** | `vlab fetch` 半路失败会留下残缺缓存：缺一个标的，它的目标权重会变成现金，数字就与完整资产池不同，而且**不会报错**。现在报告里有 `missing_assets`、资产池表里缺的那行写着「缓存缺失」、`vlab report` 会当场点名 —— 但披露不等于补齐，抓取没跑完就别拿它出结论 |

---

## 贡献 / Contributing

见 [CONTRIBUTING.md](CONTRIBUTING.md)。核心要求只有一条：

> **宁可让一个结论被推翻，也不要让一个错误结论留在报告里。**

任何改动引擎行为的 PR，都必须同时更新回归测试，并说明这个改动影响了哪些已有结论。

---

## License

MIT © 2026 [aazh2026](https://github.com/aazh2026)

---

# English

## ⚠️ Disclaimer

> **For research and education only. All results are backtests on historical data. Past performance does not predict future returns, and nothing here constitutes investment advice, an offer, or a recommendation. Investing involves risk — you are solely responsible for your own decisions.**

## 👀 Who should star this

If **any** of these apply, this repo is directly useful to you:

- **You have written your own backtest script** — the 801 <!-- vlab:test-count=801 --> regression tests are effectively a checklist of the traps, and you can diff your code against it
- **You believe the numbers but not the methodology** — dual windows that must never be mixed, uninvestable weight left in cash, no silent renormalisation: each of those can change your conclusion
- **You work on allocation or portfolio management** — 26 <!-- vlab:n-strategies=26 --> strategy curves, a sortable performance table, and chained yearly returns you can lift straight into an internal dashboard
- **You were about to write your own backtest engine** — don't. Pure standard library on the Python side, zero third-party runtime dependencies, `git clone` and run
- **You care about how buggy backtest software tends to be** — the bug list and the fixes are a public case study
- **You run parameter sweeps or screen factors** — `overfit gap` tells you how much of your "best in-sample" result was luck; `oracle_oos` is the upper bound you didn't capture
- **You worry your strategy peeked at the future** — the guard makes `mat[c][i+1]` raise instead of silently returning a future price
- **You want a backtester you can embed in a web page** — `src/vlab/web/sandbox.js` is a zero-dependency browser-side engine that is **bit-identical** to the Python one (CI asserts it with 6376 node checks), so you can copy it straight out

**If you only read one number**: this allocation's job is to hold drawdown near **−10%**, and the price is about **5.54 percentage points of annual return**. It is not a better way to make money; it is a way to survive. <!-- vlab:one-number-en -->

---

## What this is

A local-first backtesting lab for a multi-asset allocation, built around one idea: **honesty beats a pretty equity curve.**

Three engine bugs were found and fixed during development. Each one was severe enough to *invert* the conclusions:

| Bug | Impact | Fix |
|---|---|---|
| Cross-market holidays not aligned | -90% drawdown, 1618% volatility | forward-fill alignment |
| Money-market yield evaporated | "All cash" showed 0% CAGR | synthesize 1.8% APY |
| Weights over-normalised | fake -30% year in 2008 | leave excess weight in cash |

Every one of them now has a dedicated regression test. That test suite is the most valuable artifact in this repo.

The project also enforces **two separate evaluation windows** so that results are never mixed misleadingly:

- **Window A (2019-01-18 → 2026-12-01)** — "Investable 2019–to date": Starts on the first day every investable instrument was already listed (the dividend low-vol ETF's listing date). This is the main window you could actually have traded. <!-- vlab:window-a-en -->
- **Window B (2008-07-01 → 2026-12-01)** — "Long window 2008–to date (same-basis index proxies)": ETFs that listed later are back-filled with the same index's own history (each pair's relative drift and seam continuity are tested). That covers the 2008 crash; the dividend low-vol, bond and money-market ETFs have no same-basis proxy, so their weights sit in cash from 2008 to 2013. Use it to stress-test downside behaviour — it is not directly executable. <!-- vlab:window-b-en -->

## Backtesting in the browser

The live demo is GitHub Pages — a **static site with no backend**. So the
"custom strategy sandbox" panel cannot depend on `POST /api/sandbox`: a
stranger clicking "Run backtest" would get a 404.

Instead the **processed price matrix** ships with the site, and the browser
runs the backtest itself:

```
docs/market.js             price matrix
                           — money-market synthesis, dividend approximation
                             and USD→CNY FX already applied
src/vlab/web/sandbox.js    browser-side engine (zero dependencies, plain JS)
```

Current artifact sizes: `docs/market.js` 1.7 MB (721 KB gzipped); `docs/data.js` 988 KB (276 KB gzipped); `docs/index.html` 3 KB (1 KB gzipped). <!-- vlab:artifact-sizes-en -->

The panel probes the backend once at startup: with a backend it uses it,
without one it falls back to the in-browser engine. **Both paths return the
same numbers** — not "close enough", bit-identical.

That is enforced by CI rather than trusted:

```bash
python3 scripts/parity_fixture.py   # build a fixture with 10 cases
node    scripts/parity_check.js      # 6376 assertions: JS ≡ Python
```

If a single metric drifts, CI goes red. The same check runs after every
daily data refresh — if new prices shift the semantics, it must fail
**loudly** rather than let the static site quietly show different numbers.

> Why this deserves its own section: it extends the repo's founding idea.
> A backtest that only runs on its author's machine, and one that runs in
> anyone's browser with numbers identical to the server, are not the same
> kind of trustworthy.

`src/vlab/web/sandbox.js` is a single zero-dependency file you can copy
out and use directly. It reproduces the three engine semantics most likely
to be got wrong (dropping assets with no price that day, leaving excess
weight in cash, and accruing idle-cash interest *after* the rebalance) —
which is exactly why it is worth diffing against the Python side.

## Headline result

**This allocation's value is drawdown control, not return maximisation.**

<!-- vlab:headline-en:start -->
Across an 18-year window containing the 2008 crisis, the tested allocation holds drawdown to **-10.08%**, versus **-52.86%** for the CSI 300 ETF and **-47.40%** for the S&P 500. The price is **5.54 percentage points of annual return** (5.04% vs 10.57%).

Two honest negatives are documented rather than hidden: the gold-banding overlay adds only ~0.30pp of CAGR, and the MA200 trend-risk layer measurably does nothing.

<!-- vlab:headline-en:end -->

## Cash vs house

The project was originally built to answer one question: **for the same money, is buying a flat better than holding assets?**

`src/vlab/property.py` models it: equal-principal-and-interest amortisation, rent tax, vacancy, management fees, buy and sell costs, and a monthly-compounded price path. It reports the break-even rent, the break-even price growth, the one-off price drop that would make holding break even, and a price × rent × rate sensitivity grid. A conclusion only counts as robust when the entire grid has one sign.

**It ingests no listing or transaction data.** Asking prices are not transaction prices, and loan terms and taxes must come from bank pre-approval and registered contracts. The module gives you a calculation framework and a sensitivity analysis — not a prediction.

## Quick start

```bash
python3 -m unittest discover -s tests -v      # the full suite, no deps, no network
PYTHONPATH=src python3 -m vlab fetch          # download quotes (~9MB, cached)
PYTHONPATH=src python3 -m vlab report         # build the report
PYTHONPATH=src python3 -m vlab serve          # dashboard on :8765
```

Live demo: <https://postcodeengineering.com/vlab/>

## Further reading

- **[The most dangerous part of a backtest is that it looks too real](https://postcodeengineering.com/backtest-validity/)**
  — the four engine bugs that each inverted the conclusion, the look-ahead guard,
  and a measured out-of-sample validity check.

## License

MIT © 2026 aazh2026
