# 系统不变量（INV-01 … INV-09）

> 这八条不变量来自[第二轮外部静态审查](REVIEW_ROUND2.md)第七节的建议
> （「从按缺陷补测试，升级到按领域不变量设计测试」）；
> INV-09 是 Phase 5b 新增的（决策契约）。
> 逐条回应见 [`REVIEW_RESPONSE.md`](REVIEW_RESPONSE.md) 第十一节。
>
> **本文的作用是给"以后怎么测"立规矩，不是给"现在已经测到了"发奖状。**
> 每条不变量下面写三件事：这句话到底禁止什么、现在由哪个测试盯着、还差什么。
> 状态栏只有三个取值，含义严格：
>
> | 状态 | 含义 |
> |---|---|
> | **已钉住** | 有一个具名测试盯着它，而且**破坏机制后该测试会红**（不是空转的守卫） |
> | **半钉住** | 主路径有测试，但仍有已知路径违反它 |
> | **未钉住** | 现在没有测试能证明它 |

## 0. 一条比不变量本身更重要的规矩

**守卫必须能抓住它要守的东西。**

一个只断言"结果等于某个数"的测试，在算法变了之后可能照样绿。
所以本仓库对每条"已钉住"的不变量都做过一次**对照组验证**：
把机制破坏掉，确认对应测试转红，然后恢复。

已经做过对照组的例子：

| 不变量 | 对照组实验 | 结果 |
|---|---|---|
| INV-01 | 去掉 `calendar=` 参数，让月末退回"最后一天即月末" | `test_the_last_day_of_the_sequence_is_not_a_month_end` 转红 ✓ |
| INV-01（账本侧） | 把投影退回成"按这一笔流水的日期算" | `test_a_backdated_transaction_does_not_roll_the_projection_back` 转红 ✓ |
| INV-01（账本侧） | 让 `rebuild_holdings` 无视 `as_of_date`，永远算到最新 | `test_later_transactions_do_not_change_an_earlier_projection` 转红 ✓ |
| INV-04 | 把卖出数量改成超过持仓 | `test_selling_more_than_held_is_an_error_not_a_silent_negative` 转红 ✓ |
| INV-05 | 把缺行情的资产权重静默置 0 | `test_missing_asset_weight_stays_in_cash` 转红 ✓ |
| INV-05（数据完整性侧） | 让 `save_cache` 直接用新数据覆盖旧缓存 | `test_a_short_history_does_not_overwrite_a_long_one` 转红 ✓ |
| INV-05（数据完整性侧） | 去掉 `os.replace`，直接写目标文件 | `test_a_failed_write_leaves_the_old_file_intact` 转红 ✓ |
| INV-05（数据完整性侧） | 跳过接缝跳变检查 | `test_a_jump_at_the_seam_is_refused` 转红 ✓ |
| INV-05（代理链侧） | 让代理管道绕过清洗，直接读原始缓存 | `test_a_bad_price_does_not_enter_the_proxy_series` 转红 ✓ |
| INV-05（接缝表达侧） | 把"漂移外推"与"实测接缝跳变"合并回一个字段 | `test_the_seam_has_two_different_numbers` 与 `test_a_divergent_proxy_shows_a_big_prediction_but_a_tiny_step` 转红 ✓ |
| INV-05（指标口径侧） | 把跟踪误差又换回"水平残差 × √252" | `test_the_tracking_error_has_only_one_source` 转红 ✓ |
| INV-05（时点对齐侧） | 去掉跨市场代理的价格回移（回到按同日配对） | `test_the_etf_is_compared_with_what_it_knew` 与 `test_a_cross_market_proxy_is_shifted_by_one_session` 转红 ✓ |
| INV-05（时点对齐侧） | 把 `PROXY_INFO_LAG` 里美股代理的滞后填成 0 | `test_every_cross_market_proxy_declares_its_information_lag` 与 `test_the_etf_is_compared_with_what_it_knew` 转红 ✓ |
| INV-05（时点对齐侧） | 把同市场代理也回移一个会话 | `test_a_same_market_proxy_is_not_shifted` 与 `test_every_cross_market_proxy_declares_its_information_lag` 转红 ✓ |
| INV-05（汇率侧） | 换算里恢复"拿不到汇率就按原价算"的静默兜底 | `test_a_day_without_a_rate_has_no_base_price` 等 4 项转红 ✓ |
| INV-05（汇率侧） | `load_fx_table()` 只读 USD/CNY 一组货币对 | `test_the_table_holds_every_cached_pair` 转红 ✓ |
| INV-05（汇率侧） | 报告不统计缺汇率的天数 | `test_the_missing_days_are_counted` 转红 ✓ |
| INV-05（汇率侧） | 领域模型接受汇率为 0 | `test_a_zero_rate_is_rejected_by_the_model` 转红 ✓ |
| INV-03（语义侧） | 让时点口径也收代理行（`allow_proxy=True`） | `test_only_the_reconstructed_semantics_allows_a_proxy` 转红 ✓ |
| INV-03（语义侧） | 让不认识的口径名字静默退回默认 | `test_an_unknown_semantics_name_is_refused` 转红 ✓ |
| INV-03（语义侧） | 把默认口径改成不可投口径（今天的数字就变了） | `test_the_default_semantics_is_reconstructed` 与 `test_the_semantics_do_not_change_the_default_numbers` 转红 ✓ |
| INV-03（来源侧） | 让代理接上的那几行标成 `actual` | `test_a_stitched_proxy_row_says_it_is_a_proxy` 转红 ✓ |
| INV-03（落地侧） | 让落地层不接受逐行来源（整批一个值） | `test_a_row_can_carry_its_own_provenance` 与 `test_the_landing_counts_the_provenance` 转红 ✓ |
| INV-03（落地侧） | 让落地层接受写错的来源标记 | `test_a_refused_landing_leaves_nothing_behind` 转红 ✓（第一版只靠领域模型兜底 → 没转红 → 补了"被拒的落地不许留下半个标的"才转红） |
| INV-03（落库侧） | 让刷新只追加不替换（留着上一代的旧行） | `test_a_shorter_series_replaces_the_old_rows` 转红 ✓ |
| INV-03（落库侧） | 落库时不传逐行来源（整批一个值） | `test_the_proxy_rows_are_landed_as_proxy` 与 `test_the_command_lands_into_a_database` 转红 ✓ |
| INV-03（落库侧） | 落库时把价格改一点点 | `test_the_landed_prices_are_the_engine_prices` 转红 ✓ |
| INV-03（落库侧） | 不记标的的原币 | `test_the_native_currency_goes_to_the_instrument` 转红 ✓ |
| INV-03（落库侧） | 命令行那条路不传来源标记 | `test_the_command_lands_into_a_database` 转红 ✓ |
| INV-03（落库侧） | 在事务外先建标的（被拒的落地会留下空壳标的） | `test_a_refused_landing_leaves_nothing_behind` 转红 ✓ |
| INV-05（输入契约侧） | 把入口的矩阵校验变成空操作 | 6 项转红 ✓ |
| INV-05（输入契约侧） | 让指标层又把 NaN 悄悄丢掉 | `test_a_nan_equity_is_refused` 转红 ✓ |
| INV-05（输入契约侧） | 把指标层的 NaN 闸（`_finite`）拆掉 | `test_the_two_numbers_cannot_both_be_true` 转红 ✓ |
| INV-05（输入契约侧） | 让体检不报告引擎会裁掉多少天 | `test_the_doctor_says_how_many_days_the_engine_will_cut` 转红 ✓ |
| INV-05（输入契约侧） | 让体检把"裁不掉"的问题也算成可裁掉 | 3 项转红 ✓ |
| INV-05（输入契约侧） | 把日期重复检测拆掉 | 5 项转红 ✓ |
| INV-09（决策契约侧） | 让 `None` 被当成清仓 | `test_a_none_returning_strategy_is_refused` 与 `test_none_is_refused` 转红 ✓ |
| INV-09（决策契约侧） | 让旧的字典写法被当成"不动"（不再调仓） | 3 项转红 ✓ |
| INV-09（决策契约侧） | 去掉「REBALANCE 必须带权重」检查 | `test_a_rebalance_without_weights_is_refused` 转红 ✓ |
| INV-09（决策契约侧） | 让引擎把 HOLD 当清仓 | `test_a_hold_after_a_buy_keeps_the_position` 与 `test_hold_and_liquidate_are_not_the_same_thing` 转红 ✓ |
| INV-09（决策契约侧） | 让引擎把 LIQUIDATE 当不动 | `test_a_liquidate_sells_everything` 与 `test_hold_and_liquidate_are_not_the_same_thing` 转红 ✓ |
| INV-09（决策契约侧） | 不记录决策计数 | 5 项转红 ✓ |
| INV-09（决策契约侧） | 让动量预热期回退成清仓 | `test_a_warm_up_strategy_holds_instead_of_liquidating` 转红 ✓ |
| INV-09（决策契约侧） | 让未知返回值被当成清仓（不报错） | `test_something_else_is_refused` 转红 ✓ |
| INV-07（连续账户侧） | 让账户不拒绝负现金 | `test_negative_cash_is_refused` 转红 ✓ |
| INV-07（连续账户侧） | 让引擎不认传入的起始账户 | 8 项转红（含 `test_the_initial_state_opens_the_account`）✓ |
| INV-07（连续账户侧） | 让引擎不把账户还回来（`final_state` 返回 `None`） | 10 项转红 ✓ |
| INV-07（连续账户侧） | 让窗口之外也照记照调仓 | 8 项转红（含 `test_no_trade_outside_the_window`）✓ |
| INV-07（连续账户侧） | 让每折都从现金重新开始 | 4 项转红（含 `test_each_fold_hands_the_account_to_the_next`）✓ |
| INV-07（连续账户侧） | 让拼接回到"每折各自归一" | 4 项转红（含 `test_the_composite_is_one_account_path`）✓ |
| INV-07（连续账户侧） | 让倒序的窗口不报错 | `test_a_backwards_window_is_refused` 转红 ✓ |
| INV-04（财富引擎侧） | 缺估值当 0 填进去（不许静默填零） | `test_an_asset_without_a_valuation_is_listed` 与 `test_a_cash_asset_without_a_valuation_is_named` 转红 ✓ |
| INV-04（财富引擎侧） | 缺汇率兜底成 1（把"缺"变成"就是 1"） | `test_a_missing_rate_is_listed_not_zeroed` 转红 ✓（另带红 `test_a_future_rate_does_not_fill_in_the_past`） |
| INV-04（财富引擎侧） | 房产与房贷重复计入不报错 | `test_a_property_and_its_mortgage_cannot_be_counted_twice` 转红 ✓ |
| INV-04（财富引擎侧） | 现金算两遍（估值一份 + 流水一份） | `test_the_net_worth_comes_from_cash_assets_and_liabilities` 与 `test_the_cash_asset_is_the_only_cash_line` 转红 ✓（另带红 5 项） |
| INV-04（财富引擎侧） | 没记余额的负债被静默填 0 | `test_a_liability_without_a_balance_is_listed` 转红 ✓ |
| INV-04（财富引擎侧） | 双时间轴的"当时视图"用了今天的估值（`known_at` 不生效） | `test_the_actual_view_uses_the_old_number` 与 `test_a_later_revision_shows_up_as_a_restatement` 转红 ✓（另带红 2 项） |
| INV-04（财富引擎侧） | 变化归因把买卖算成市场变动 | `test_buying_is_not_the_market_giving_us_money` 转红 ✓（另带红 `test_selling_at_a_higher_price_keeps_the_gain`） |
| INV-04（财富引擎侧） | 输入指纹每次都不一样（重复计算不再幂等） | `test_saving_the_same_snapshot_twice_does_not_duplicate_it` 与 `test_the_data_revision_is_the_same_for_the_same_input` 转红 ✓ |
| INV-04（财富引擎侧） | 输入指纹不覆盖汇率（换了汇率还算同一个版本） | `test_a_different_rate_is_a_different_revision` 转红 ✓ |
| INV-04（财富引擎侧） | 账本现金不从流水算（事实层与回测侧对不上） | `test_the_ledger_cash_comes_from_the_transactions` 与 `test_the_same_buy_gives_the_same_cash_and_the_same_shares` 转红 ✓（另带红 6 项） |
| INV-04（财富引擎侧） | 汇率不看日期（**三道闸门全破**：仓储层 / 核心汇率表 / 服务层） | `test_a_future_rate_does_not_fill_in_the_past` 转红 ✓ |
| INV-04（财富引擎侧） | 账户间搬运被当成收入（家庭现金凭空多 30 万） | `test_moving_cash_between_accounts_does_not_change_the_household_total` 转红 ✓ |
| INV-04（财富引擎侧） | 只算主账户（资产搬到另一个账户就从表上消失） | `test_moving_an_asset_to_another_account_does_not_change_the_total` 转红 ✓（另带红 1 项） |
| INV-06 | 把 `.gitignore` 里的 `*.db` 删掉 | `test_the_database_file_is_git_ignored` 转红 ✓ |

没有做过对照组的，不写进"已钉住"。

---

## INV-01 追加未来行情不得改变已发生的历史交易

**禁止什么**：给同一份数据追加未来行情后，过去已经确定的调仓日、成交、净值发生变化。

**为什么**：这是所有"截断历史"类结论的前提。如果追加一天数据就能改写昨天的交易，
那么任何"样本内表现"都只是截断方式的函数，不是市场的函数。

**状态：已钉住**

**机制**：`src/vlab/engine.py` 的 `month_ends(dates, calendar)` 按**日历**判定月末，
而不是"输入序列的最后一天"。`src/vlab/windows.py` 的 `window_bounds(key, dates)`
把窗口右端定为 `max(窗口右端, dates[-1])`，所以数据延长后窗口自动跟着延长，
但**不会**在新的最后一天凭空造出一次调仓。

**盯着它的测试**（`tests/test_time_consistency.py`）：

- `test_the_last_day_of_the_sequence_is_not_a_month_end`
- `test_trades_in_the_overlapping_range_are_identical`
- `test_equity_curve_in_the_overlapping_range_is_identical`
- `test_bounds_with_dates_end_at_the_latest_trading_day`

**已覆盖（账本侧，Phase 3 交付）**：

- 账本的持仓投影**按"最新一笔交易"算**，不是"按最后写入的那一笔的日期算"。
  补录一笔更早的流水，投影不会退回去
  （`test_a_backdated_transaction_does_not_roll_the_projection_back`）。
- `rebuild_holdings(as_of_date=X)` 可以回看某一天，而**追加更晚的流水不会改写那一天的投影**
  （`test_later_transactions_do_not_change_an_earlier_projection`）。
- 投影可以随时从流水重建，重建两次结果相同
  （`test_the_projection_can_be_rebuilt_from_the_transactions`）。
- 两条都做过对照组验证（见上文表格）：破坏机制后对应测试转红，恢复后转绿。

**还差什么**：目前只在**回测引擎**与**账本**各自一侧成立。回测引擎那条链路上，
"追加未来行情"指的是行情序列；账本这条链路上，"追加"指的是新流水。
两边的追加语义还没有在**同一份数据**上跑过对照（Phase 5 的交叉对拍）。

---

## INV-02 所有交易必须发生在资产可交易的时点

**禁止什么**：在标的还没上市时下单，或在交易所休市日成交。

**状态：半钉住**

**已覆盖**：

- 上市前不产生价格（`test_pre_listing_is_none_not_zero`），
  权重落到缺失的资产上时留在现金（`test_missing_asset_weight_stays_in_cash`），
  不产生假崩盘（`test_no_fake_crash_when_asset_not_listed`）。
- 可投资起点取各标的上市日的**最大值**而不是最小值（`test_earliest_listing_takes_the_max_not_the_min`），
  并且不再是死代码（`test_window_a_start_equals_the_computed_anchor`）。

**还差什么**：**休市日虚假成交**仍然成立 —— 引擎按"日历上最近一个交易日"处理，
但没有独立的交易所日历服务，节假日与临时休市无法区分。
这在[第一轮审查第 4 条](REVIEW_RESPONSE.md#4-休市日虚假成交--部分成立记为已知限制)里已披露，
修复需要一份真实的交易日历（Phase 4 的 `market_calendar`）。

---

## INV-03 决策只能消费当时已经可获得的信息

**禁止什么**：策略函数在第 t 日拿到第 t+1 日的数据；用事后才知道的信息做决策。

**状态：半钉住**

**已覆盖**：防未来函数护栏 `test_weights_fn_only_sees_past` ——
`weights_fn` 拿到的行情视图被截断到当日，测试直接断言"函数看不到未来"。

**还差什么（这一条是第二轮审查的头号问题）**：**指数代理是事后校准的**。
`src/vlab/proxy.py` 用 ETF 上市**之后**的数据判断某个指数能不能代理它，
再把这个代理接到 ETF 上市**之前**的历史上。
回溯性压力测试可以这么做，但**不能再称之为严格意义上的无前视偏差回测**。

处理方式见[第二轮审查第 1 条](REVIEW_RESPONSE.md#111-p0指数代理引入新的前视偏差--成立精确表述与审查略有出入)。
仓库里现在有**三种实验语义**（`src/vlab/semantics.py`），彼此分开：

| 语义 | 允许什么 | 用在哪 |
|---|---|---|
| 可投（investable） | 只用真实上市、当时真能买到的行情 | 窗口 A 的起点判定 |
| 事后重建（reconstructed） | 允许事后校准的代理补齐上市前的历史 | **默认口径**，长窗口（2008–）现在跑的就是它 |
| 时点（point_in_time） | 只用历史时点已经算得出来的信息与资产 | 报告里的对照口径 |

**本轮已修的一处（2026-11-30）**：窗口 A 的可投起点以前是从**接了代理的矩阵**
算出来的 —— 上市较晚的 ETF 在那个矩阵里"有价"是从代理指数的第一天开始的
（sh513100 真实首日 2013-05-15，拼接后变成 2001-01-02）。这等于让
"这个标的能不能投"取决于**事后**才做出的代理准入决定。
现在改成 `windows.investable_start()` 从**真实行情**算
（`load_series(semantics="investable")`），并配了对照组验证过的守卫
（把 `investable` 改成 `reconstructed`，守卫立刻转红）。

**本轮已修的第二处（Phase 4d，2026-12-01）**：第三种语义落地了。
`load_series(..., semantics=)` **取代**了原来的 `use_proxy` 开关
（一个名字挂两种意思必须拆开），并且：

- 每一行行情都带来源标记（真实行情 / 模型合成 / 代理拼接），
  规则只写在 `engine.asset_lineage()` 一处；
- 报告里把长窗口**两种语义各跑一遍**（同一交易日历、同一窗口）：
  重建口径年化 **+5.03%**，时点口径 **+4.25%**，差 **0.79 个百分点** ——
  这就是长窗口里来自后见之明的那部分，现在每次构建现算现报；
- 落地层支持**逐行** provenance（`row_provenance`），
  代理接上的那段与真实行情在 `market_quotes` 里分得开。

**本轮已修的第三处（Phase 4d 落库接线，2026-12-01）**：落库这条线接上了。
`python3 -m vlab land` 把**引擎实际用的那一串价格**落进 `market_quotes`：
代理段落进去是 `proxy`，合成段落进去是 `synthetic`，其余是 `actual`；
库里那一行与报告里那一行**逐行相等**（中间没有第二次换算）；
标的的原币记在 `instruments.currency`，报价的单位记在 `market_quotes.currency`；
刷新是**整段替换**（派生数据不是账本），不留上一代残留行；
标的、来源、报价在**同一个事务**里落 —— 被拒的落地不会在库里留下半个标的。

**残留缺口（诚实说）**：

1. 即使在时点口径下，**裁掉坏数据段的边界**仍是事后才定的 ——
   今天知道 2009–2014 那段与指数对不上账，2009 年当天并不知道。
   所以报告里那个差值是后见影响的**下界**，不是上界。
2. 时点口径与可投口径在今天的缓存上落到**同一批行** ——
   管道里唯一的未来信息来源就是指数代理，两者要分开，
   得等带 `retrieved_at` 的历史快照进来。

---

## INV-04 资产权益变化必须能够由市场收益、现金流及交易成本解释

**禁止什么**：权益曲线上的每一段变化，都必须能写成
`市场收益 + 现金流 ± 交易成本`；对不上的部分就是 bug。

**状态：已钉住**（回测侧 Phase 1–5c / 账本侧 Phase 1–3 / **交叉对拍与变化归因 Phase 5d**）

**已覆盖（回测侧）**：

- 买入扣现金、全仓跟随标的、权益不超过持有市值
  （`test_buy_deducts_cash`、`test_full_investment_tracks_asset_price`、`test_equity_never_exceeds_hold_value`）。
- 微小残余持仓被**卖出**而不是凭空消失（`test_dust_residual_is_cashed_not_vanished`），
  且这次卖出在交易记录里看得见（`test_dust_liquidation_is_visible_in_trades`）。
- 空权重 = 清仓，且真的产生一笔卖出（`test_empty_weights_liquidate_the_position`、
  `test_empty_weights_produce_a_sell_trade`）。
- 留在现金不产生交易成本（`test_no_trade_cost_when_staying_in_cash`）。
- 真实暴跌不会被清洗规则误伤（`test_a_real_crash_is_not_trimmed`）。

**已覆盖（账本侧，Phase 1 交付）**：

- `src/vlab/domains/wealth/rules.py` 的 `rebuild_holdings(transactions)` 从流水重算持仓投影，
  `cash_balances(transactions)` 重算现金，
  `detect_reconciliation_gaps(projected, expected)` 比对投影与账面。
- 卖出超过持仓是**报错**，不是静默负数（`test_selling_more_than_held_is_an_error_not_a_silent_negative`）。
- 拆股是"数量 × 比例、总成本不变"（`test_a_split_doubles_the_quantity_and_halves_the_cost_per_share`）。
- 冲正必须晚于原记录，且指向真实存在的记录。

**已覆盖（账本侧，Phase 3 交付）**：

- 一笔交易最多产生一条现金流水，流水表与交易表**必须对得上**
  （`test_one_transaction_makes_exactly_one_cash_flow`、
  `test_the_cash_flow_table_agrees_with_the_transactions`），
  冲正之后仍然对得上（`test_the_cash_flow_table_agrees_after_a_reversal`）。
- 转账不改变家庭现金，也不产生现金流水
  （`test_a_transfer_leaves_the_household_cash_unchanged`、
  `test_a_transfer_makes_no_cash_flow`）—— 账户之间搬钱不是收支。
- 分红只进现金，不动持仓与成本（`test_a_dividend_counts_as_cash_not_principal`）。
- 投影与外部对账单对不上时，差异必须被**报告**出来
  （`test_a_mismatch_with_the_statement_is_reported`：差 20 股就说差 20 股）。

**已覆盖（账本侧，Phase 5d 交付）**：

- **回测侧 ↔ 账本侧交叉对拍**（INV-04 的正题）：同一笔买卖，回测引擎算出的
  现金与份额，必须与账本从流水重算出来的现金与份额**完全相同**
  （`test_the_same_buy_gives_the_same_cash_and_the_same_shares`）；
  账本少记 10 万时两边必须**对不上**（`test_the_two_engines_disagree_when_the_ledger_forgets_the_cash`）。
- **变化归因**：Δ净资产 = 市场变动 + 外部现金流 + 残差；**买卖本身不算市场变动**
  （`test_buying_is_not_the_market_giving_us_money`、
  `test_selling_at_a_higher_price_keeps_the_gain`、
  `test_an_external_flow_is_not_the_market`）；手续费落进残差，
  **残差不强行归零**（`test_a_fee_shows_up_in_the_residual`、
  `test_the_residual_is_never_forced_to_zero`）。
- **资产在账户间搬家，家庭总资产不变**（`test_moving_an_asset_to_another_account_does_not_change_the_total`、
  `test_moving_cash_between_accounts_does_not_change_the_household_total`）。

**还差什么**：**自动接线**还没做 —— 变化归因目前是纯函数，
基线要人工喂两组持仓标记；还没做成"自动从上一份快照取基线、出一份归因报告"的流水线。
另外，交集目前只覆盖**现金与持仓**两项，账户级分红的处理还没进交叉对拍。

---

## INV-05 数据缺失不得静默改变投资语义

**禁止什么**：数据缺失时，系统悄悄换一个含义继续跑，而不告诉任何人。

**状态：已钉住**（Phase 4a 缓存侧 / 4b 代理链侧 / 4c 汇率侧 / **5a 输入契约侧**）

**已覆盖**：

- 缺行情的资产权重留在现金里，不被摊成 0（`test_missing_asset_weight_stays_in_cash`）。
- 报告里点名缺了哪些资产、为什么缺（`test_the_report_says_which_assets_are_missing`、
  `test_diagnostics_name_the_reason_for_each_kind_of_gap`）。
- 估值缺失**不等于**零：`UnvaluedItem` 必须出现在 `unvalued` 清单里
  （`test_an_unvalued_asset_is_not_silently_zero`）。
- 取不到行情/汇率返回 `None`，**不返回 0 也不返回 1**
  （`test_no_candidates_means_none_not_zero`）。
- **缓存永远不许变短**（Phase 4a）：新数据按日期并进旧缓存，同一天旧值保留，
  一个刚出故障的源返回 4000 行也截不断 6514 行的历史
  （`test_a_short_history_does_not_overwrite_a_long_one`）。
- **写盘是原子的**：写到一半被杀，磁盘上留下的还是完整的旧文件
  （`test_a_failed_write_leaves_the_old_file_intact`）。
- **接缝跳变拒绝合并**：新旧两批数据不是一个口径时，宁可不合并
  （`test_a_jump_at_the_seam_is_refused`）。
- **脏数据打标隔离而不是删掉**：不可信前缀标 `QUARANTINED`、跳变日标 `SUSPECT`，
  历史留在 `market_quotes` 里查得到（`test_the_dirty_prefix_is_quarantined_not_deleted`）。
- **代理链也过清洗管道**（Phase 4b）：`src/vlab/proxy.py` 的代理序列与漂移拟合
  都转调 `core.quality`，与引擎读入口**同一份实现**。一条引擎会拒掉的坏价，
  不能从代理路径重新进回测（`test_a_bad_price_does_not_enter_the_proxy_series`）。
- **代理的"脏了多少"要查得到**：每个候选带 `etf_quality` / `proxy_quality`
  两张体检表（`test_the_dirty_rows_are_reported_not_hidden`）。
- **接缝的预测与观测不许混成一个数**（Phase 4b）：`drift_extrapolation`（把漂移
  外推到代理起点，**预测**）与 `measured_seam_jump`（拼接处那一步真的跳了多少，**观测**）
  分开表达，各自有独立重算的测试钉住
  （`test_the_seam_has_two_different_numbers`）。
- **算不出来要给 `None`，不能给 0**（Phase 4b）：代理风险侧七项指标
  （跟踪误差、收益相关性、Beta、下行 Beta、最大回撤差异、滚动收益偏差、尾部相关性）
  在样本不足时一律 `None`（`test_nothing_to_compare_gives_none_not_zero`）。
- **同一个指标只能有一个来源**（Phase 4b）：年化跟踪误差只有一处算法
  （`core.risk_profile` 的**日收益差**标准差年化）。漂移拟合的残差是**水平差**，
  单独叫 `residual_deviation` —— 拿它乘 √252 年化，量纲就不对
  （实测同一组数据上是 31.6% 对 7.4%，差四倍）
  （`test_the_tracking_error_has_only_one_source`）。
- **跨市场代理必须按信息时点配对**（Phase 4b）：美股 D 日的收盘要到北京时间
  D+1 凌晨才产生，而 QDII ETF 在 D+1 日 15:00 收盘 —— 那一刻能拿到的最新美股
  收盘仍然是 D 日。按"同一天"配对，等于拿 ETF 当天收盘去比一个**还没发生**的
  美股收盘，相关性被系统性抹平（实测纳指 QDII 0.17、黄金 QDII 0.32；
  对齐之后 0.63 与 0.66）。现在跨市场代理的价格**回移一个交易会话**
  （日期标签不动，滞后量记在 `PROXY_INFO_LAG` 里），此后"同一天"的配对
  自动变成"当时已知"的配对 —— 漂移拟合、接缝缩放、风险侧指标都因此拿到
  同一份时点口径（`test_the_etf_is_compared_with_what_it_knew`、
  `test_a_cross_market_proxy_is_shifted_by_one_session`、
  `test_a_same_market_proxy_is_not_shifted`、
  `test_every_cross_market_proxy_declares_its_information_lag`）。
- **汇率缺失不许按原价凑数**（Phase 4c）：拿不到汇率的那一天**没有本位币价格**，
  那一段不接进净值曲线（`align` 用上一个已知价格补上，单位始终一致），
  并被记进状态表、被报告说出来。以前是 `px * rate if rate else px` ——
  美元原价被当人民币价，于是"美元涨 3%"和"汇率变了 3%"被当成同一件事
  （`test_a_day_without_a_rate_has_no_base_price`、
  `test_the_missing_days_are_counted_and_located`、
  `test_without_a_table_nothing_is_converted`）。
- **汇率是表，不是一个字典**（Phase 4c）：`load_fx_table()` 读出缓存里**全部**货币对
  （文件名即货币对），每条汇率带**自己的日期**，超过 `STALE_AFTER_DAYS` 标 `STALE`
  并给出滞后天数，跨币种走三角兑换并记下路径
  （`test_the_table_holds_every_cached_pair`、
  `test_a_rate_carries_its_own_date_not_the_asking_date`、
  `test_a_stale_rate_is_flagged_but_still_returned`、
  `test_a_cross_rate_goes_through_the_intermediate`）。
- **坏数据与"缺汇率"必须分开说**（Phase 4c）：汇率为 0 不可能发生 → 是**坏数据**
  （跳过并计数），不是"这天没汇率"。两道闸：读文件时跳过、`FxRate` 领域模型自己也拒
  （`test_a_zero_rate_is_bad_data_not_a_missing_rate`、
  `test_a_zero_rate_is_rejected_by_the_model`）。
- **币种要声明，不要从代码前缀猜**（Phase 4c）：`ASSET_CURRENCY` 是显式表，
  前缀只作导入建议；没声明过的代码会被标 `currency_declared=False`
  （`test_every_foreign_asset_declares_its_currency`、
  `test_the_prefix_is_only_a_suggestion`）。
- **缺汇率必须被报告出来**（Phase 4c）：报告的汇率事实里带着每个外币标的的换算状态
  （缺多少天、缺在哪、用的哪条汇率、有多陈旧），方法学段落照此说话
  （`test_the_missing_days_are_counted`、
  `test_the_methodology_says_the_missing_days_are_not_filled`、
  `test_no_missing_rate_reads_as_a_pass`）。

**坏数据不许变成假结果**（Phase 5a）—— 这一条与"缺数据"是两件事，
但同属"不许静默"：

- **入口拒坏数据，不许深处静默**（Phase 5a）：价格非正、NaN/Inf、日期重复或逆序、
  行结构不对、长度对不上 → 在 `engine.backtest()` 的**入口**就抛
  `core.errors.ValidationError`（`test_a_zero_price_is_refused_at_the_entry`、
  `test_a_nan_price_is_refused_at_the_entry`、
  `test_the_length_must_match_the_dates`、
  `test_the_dates_must_not_go_backwards`）。
  以前这些是**假结果**：零价被 `pxx_guard` 顶成 `1e-12` → 净值 `1e19`；
  NaN 被指标层静默删掉 → **CAGR 与最大回撤报出两个不可能同时为真的数**。
- **指标层不许把 NaN 悄悄丢掉**（Phase 5a）：非有限数永远不是"算不出来"，
  它只说明上游递进来了坏数据 → 抛错，不许丢
  （`test_a_nan_equity_is_refused`、`test_the_two_numbers_cannot_both_be_true`）。
- **0 不是缺失**（Phase 5a）：0 的意思是"归零了"。丢掉它等于假装那段不存在，
  回撤会报成 0%（像"从没亏过"），CAGR 会报成 0%。保留它，CAGR 才是 −100%
  （`test_a_zero_in_the_equity_is_kept_not_dropped`）。
- **能裁掉的与裁不掉的要分开说**（Phase 5a）：引擎读入口本来就会裁掉脏前缀 ——
  那不是错误，但"这一刀砍掉了多少天"必须被说出来
  （`test_the_doctor_says_how_many_days_the_engine_will_cut`、
  `test_the_doctor_refuses_the_unfixable`）。
- **体检与入口必须用同一套判定**（Phase 5a）：两套判定等于没有体检 ——
  会出现"体检说没问题、一跑就炸"（`test_the_doctor_and_the_entry_use_the_same_rules`）。
- **日期比对用解析出来的日期，不是字符串**（Phase 5a）："2024/01/01" 与
  "2024-01-01" 是同一天（重复），拿字符串比大小会把先后判反
  （`test_two_spellings_of_the_same_day_are_a_duplicate`）。

**还差什么**：无 —— 这一条已经钉住（Phase 4a 缓存侧、4b 代理链侧、4c 汇率侧、
5a 输入契约侧）。

---

## INV-06 相同数据快照、策略版本、参数和引擎版本必须产生可复现结果

**禁止什么**：同样的输入跑两次得到不同结果；或者结果变了却说不清是数据变了还是代码变了。

**状态：半钉住**

**已覆盖**：

- **代码版本**有指纹：`src/vlab/report.py` 的 `code_fingerprint()` 对
  `FINGERPRINT_MODULES` 里的 10 个模块算 SHA-256 前 16 位，写进 `report.json`；
  `scripts/check_site_artifacts.py` 守着"产物与源码同版本"。
- **双引擎一致**：6,376 项前后端对拍断言（`scripts/parity_check.js`），
  同一份输入在 Python 与 JavaScript 里必须给出同一条曲线。
- **账本侧**：财富快照强制携带 `data_revision`（数据修订号）与
  `calculation_version`（计算口径版本）两个字符串
  （`test_a_snapshot_needs_both_version_strings`、
  `test_a_snapshot_records_where_the_balance_came_from`）。

**还差什么（这一条几乎完全没做）**：

1. **没有数据快照**。`data_revision` 是**外部填进来的字符串**，系统自己不计算、
   不校验它对应哪一份数据。同一份数据可以配任意 `data_revision`，
   不同的数据也可以配同一个。**这等于给可复现性发了一张没有照片的证件。**
2. **没有实验记录**。一次回测的"参数 + 代码指纹 + 数据指纹 + 结果"没有被
   记录成一个可查询的对象，所以"重跑一遍"只能靠人记得命令。

Phase 4 把行情迁进 SQLite 时，**数据快照哈希**要一起做；
Phase 5 的财富计算引擎要把它写进 `wealth_snapshots.data_revision`。
这是第二轮审查建议的 **Experiment Model** 的落点。

---

## INV-07 分段回测必须与等价的连续回测满足一致性条件

**禁止什么**：把一段历史切成若干段分别回测，结果不等于用同一策略连续跑完整段历史。

**状态：已钉住**（Phase 5c）—— 早先的第二轮审查点名了它。那时有账户状态了，
但没有"连续账户"：每折的起始仓位来自"用该参数重跑完整历史"的模拟结果，
切换那天的收益也被归一化抹掉了。现在账户会在折与折之间真的传下去。

**已覆盖**：

- **账户状态是一等公民**：`src/vlab/core/account.py` 的 `AccountState`
  （现金 + 持仓**份额**，不可变；负现金 / 非有限数 / 负份额 / 未知标的都会被拒）。
- **引擎收账户、也还账户**：`engine.backtest(..., initial_state=...)` 拿这个账户开户，
  返回值里的 `final_state` 是结束时那个账户（`test_the_initial_state_opens_the_account`、
  `test_the_final_state_comes_back`）。
- **窗口只管记账，不管视野**：`trade_window` 之外不调仓、不计息、不记账，
  但策略仍看得见完整历史 —— 预热不丢（`test_the_strategy_still_sees_the_earlier_history`）。
- **分段与连续逐点相同**：同一段历史，分段跑与连续跑给出的净值路径、结束账户
  完全一致（`test_the_equity_path_is_identical`、`test_the_final_account_is_identical`）。
- **walk-forward 是一个账户跨折连续**：第一折用现金开户，之后每折接着上一折
  **真的执行完**留下的持仓与现金往下走；拼接出来的是账户自己的净值路径
  （`test_each_fold_hands_the_account_to_the_next`、`test_the_composite_is_one_account_path`）。
- **边界日的涨跌不再丢**（`test_the_boundary_day_return_is_counted`）。

**还差什么**：

- **账本侧还没有同一个账户模型**。回测侧已经是连续账户了；账本侧（Phase 5d）
  的估值与净资产计算还没有"现金 + 持仓"这个显式契约，两边还没交叉对拍（INV-04）。
- **"连续跑"这条对照基准目前只覆盖回测侧**。`validate.holdout()` 仍然是
  "连续跑再取子集"，跟 `walk_forward()` 的"分段连续"是两种不同的东西 ——
  名字相近、语义不同，文档里必须说清楚。
- **边界日的量级不大**：审查给的实测是每折接缝差 +0.935% / −0.269% / +0.220%
  / +0.468%。这次修的是**状态不连续**这个大头 —— 它没有"正确值"可对照，
  所以只能靠"分段 = 连续"这条不变量来钉。

---

## INV-08 所有研究结论必须能够追溯到实验记录和计算证据

**禁止什么**：报告里出现一个数字，但没人说得出它是怎么算出来的、
用的是哪份数据、哪版代码。

**状态：半钉住**

**已覆盖**：

- 对外文档里的回测数字由 `scripts/sync_readme.py` **现算**后写入，
  不是手抄（`scripts/sync_readme.py --check` 守着）。
- `docs/GROWTH.md` 的"当前状态"块由 `scripts/status_snapshot.py` 现算。
- 静态方法学条目在构建期算出，不用手写死数字。
- 报告里区分"可投资口径"与"含指数代理的长口径"，并给出代理的接受/拒绝原因。
- **账本侧的表已经建好**（Phase 2）：`audit_events`（谁、什么时候、before/after、为什么）、
  `import_batches` / `import_rows`（导入留痕）、`wealth_snapshots`（快照带版本号）。
- **账本侧开始写审计事件了**（Phase 3）：`src/vlab/application/ledger.py` 的
  `_audit()` 在每次写入时留下 entity/action/before/after/reason，
  交易、冲正、归档、投影重建、导入的每一步都能回放
  （`test_every_write_leaves_an_audit_trail`、
  `test_a_reversal_is_audited`、`test_the_commit_is_audited`）。

**还差什么**：审计事件只记在**账本侧**，回测侧仍然没有"参数 + 代码指纹 + 数据指纹 + 结果"
这样的实验记录对象（Phase 4/5）。`market_quotes.provenance` 也是设计好了、Phase 4 才有数据。
另外审计事件本身**没有独立的完整性校验** —— 谁要是能改历史行，账本不会自己发现
（Phase 7 的加固项）。

---

## INV-09 策略决策必须显式声明，不许用缺省值去猜

**禁止什么**：策略函数没把话说清楚时，系统替它猜一个含义继续跑 —— 尤其是
把"还没想好"猜成"清仓"。

**状态：已钉住**（Phase 5b）

**已覆盖**：

- **三个动作显式分开**（Phase 5b）：`HOLD`（不动）/ `REBALANCE`（调到目标权重）/
  `LIQUIDATE`（清仓），由 `src/vlab/core/decision.py` 的 `StrategyDecision` 表达
  （`test_the_three_actions_are_different_things`）。
- **`None` 被拒，不许猜**（Phase 5b）：策略返回 `None` → 抛
  `core.errors.ValidationError`，消息里说清该用哪个动作
  （`test_none_is_refused`、`test_a_none_returning_strategy_is_refused`）。
- **旧写法留一个版本**（Phase 5b）：直接返回权重字典仍然可用，但打
  `FutureWarning`（`test_the_old_dictionary_still_works_but_warns`）。
- **一个名字只能挂一种量纲**（Phase 5b）：`REBALANCE` 必须带权重，
  `HOLD` / `LIQUIDATE` 必须不带 —— "再平衡到空"与"清仓"不是一件事
  （`test_a_rebalance_without_weights_is_refused`、
  `test_a_hold_cannot_carry_weights`）。
- **引擎真的听动作**（Phase 5b）：`HOLD` 不卖、`LIQUIDATE` 全卖，而且
  **两条净值曲线必须不同**（`test_hold_and_liquidate_are_not_the_same_thing`、
  `test_a_hold_after_a_buy_keeps_the_position`、
  `test_a_liquidate_sells_everything`）。
- **预热期是"不动"，不是"清仓"**（Phase 5b）：动量策略凑不满 lookback 天数时
  返回 `HOLD`（`test_a_warm_up_strategy_holds_instead_of_liquidating`）。
- **决策要计数**（Phase 5b）：`backtest()` 回报 hold / rebalance / liquidate
  各多少次（`test_the_decisions_are_counted`）。
- **无法识别的返回值被拒**（Phase 5b）：既不是决策也不是字典 → 报错，
  不许当成清仓（`test_something_else_is_refused`）。

**还差什么**：无 —— 这一条已钉住（Phase 5b）。但要注意：这一条钉住的是
**引擎侧不许猜**；**策略作者自己写错**（比如想调仓却返回 `HOLD`）仍然只能靠
代码评审发现 —— 引擎分得出"你说了不动"，分不出"你说的是不是心里想的"。

---

## 状态一览

| 不变量 | 一句话 | 状态 | 主要缺口 |
|---|---|---|---|
| INV-01 | 追加未来行情不改写历史 | **已钉住** | 回测侧与账本侧还没在同一份数据上对照 |
| INV-02 | 交易发生在可交易时点 | 半钉住 | 缺真实交易日历（休市日仍会成交） |
| INV-03 | 决策只消费当时可得信息 | 半钉住 | 第三种语义已落地（4d），后见差 0.79pp 已现算现报；落库接线已做（`vlab land` 逐行带来源）；残留：裁边界的时点仍是事后定的（差值是下界）、可投与时点在今天缓存上同一批行 |
| INV-04 | 权益变化可被解释 | **已钉住** | 交叉对拍与变化归因已落地（Phase 5d）；还差"自动从上一份快照取基线"的归因流水线 |
| INV-05 | 数据缺失不静默改语义 | 已钉住 | 缓存侧 Phase 4a、代理链侧 Phase 4b、汇率侧 Phase 4c、输入契约侧 Phase 5a 全部钉住 |
| INV-06 | 相同输入可复现 | 半钉住 | 账本侧的 `data_revision` 已落地（Phase 5d）；**回测侧还没有数据快照哈希** |
| INV-07 | 分段与连续一致 | **已钉住** | 回测侧已是连续账户（Phase 5c）；账本侧也有了同一个账户模型（Phase 5d 的资产负债表）；两边已交叉对拍（INV-04） |
| INV-08 | 结论可追溯到证据 | 半钉住 | 审计只覆盖账本侧；回测侧还没有实验记录 |
| INV-09 | 决策必须显式声明 | **已钉住** | 引擎不许猜了；策略作者自己写错（想调仓却返回 HOLD）仍只能靠代码评审发现 |

**九条里完全钉住的有五条（INV-01 两侧都补上了、INV-04 回测↔账本交叉对拍、
INV-05 全部闭合、INV-07 连续账户、INV-09 决策不许猜），剩下四条半开，没有完全空白的了。**
这个表不是成绩单，是待办清单 —— 它应该随代码一起更新，
而不是写完就算。

## 与阶段计划的关系

| 不变量 | 归哪个阶段 |
|---|---|
| INV-01 | 回测侧已完成（0ac2f1b）；账本侧推广 → Phase 3 ✅ 已完成 |
| INV-02 | Phase 4（交易日历） |
| INV-03 | Phase 4d（Point-in-time 语义 + 行级 provenance）✅ · Phase 5d（账本侧双时间轴：Actual / Restated 两个视图）✅ 已完成 |
| INV-04 | Phase 5d（回测 ↔ 账本交叉对拍 + 变化归因）✅ 已完成 |
| INV-05 | Phase 4a（缓存覆盖闸 + 原子写 + 打标隔离）✅ · Phase 4b（代理链过清洗 + 接缝预测/观测分字段 + 风险侧七项）✅ · Phase 4c（汇率多币种对表 + 缺失显式报告）✅ · Phase 5a（引擎入口校验 + 数据体检）✅ → 已闭合 |
| INV-06 | Phase 4（数据快照哈希）+ Phase 5d（账本侧写进 `data_revision`）✅ · 回测侧快照哈希 ⬜ |
| INV-07 | Phase 5c（Account Model + 连续账户模拟）✅ 已完成 · Phase 5d（账本侧同一账户模型：资产负债表）✅ 已完成 |
| INV-08 | Phase 3（写审计事件）✅ 已完成 + Phase 4（行情 provenance） |
| INV-09 | Phase 5b（`StrategyDecision` 显式决策契约）✅ 已完成 |

阶段细节见 [`architecture/MIGRATION_PLAN.md`](architecture/MIGRATION_PLAN.md)。
