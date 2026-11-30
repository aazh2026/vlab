# 汇率换算规范

> 状态：Phase 0 设计基线，尚未实现。

## 1. 目标

让每一笔资产、负债、现金流在**本位币**下可加总，且**换算过程可追溯、可复算、缺失可见**。

## 2. 现状与差距（实测）

| 现状 | 位置 | 差距 |
|---|---|---|
| 只有 USD→CNY 一对 | `data/fx_usdcny.json` | 缺多币种对 |
| 币种靠代码前缀 `"us"` 推断 | `engine.py:189` `FX_PREFIXES = ("us",)` | 没有显式币种字段 |
| 汇率前向填充 | `engine.py:243-256` `_fx_series` | 可接受，但必须记录**真实汇率日期** |
| **汇率缺失时静默不换算** | `engine.py:473` `conv.append((d, px * rate) if rate else (d, px))` | 美元价格原样混入人民币组合，**无任何报告** |
| 汇率为 0 被当成缺失 | 同上（`if rate` 真值判断） | 0 不是合法汇率，但也不该被静默吞掉 |
| 只有一套元数据 | `data/fx_usdcny_meta.json` | 其余序列没有任何来源/时间信息 |

**当前状态一句话**：汇率是"隐式的前缀约定 + 静默降级"，账面数字可能因此是错的，而且看不出来。

## 3. V1.0 的模型

### 3.1 汇率是"某时点的值"，不是币种的属性

```python
@dataclass(frozen=True)
class FxRate:
    base_currency: str      # 原币
    quote_currency: str     # 目标币
    rate_date: date
    rate: Decimal
    source_id: str
    quality_status: str     # OK | STALE | SUSPECT
    retrieved_at: datetime
```

存储在 `fx_rates(base_currency, quote_currency, rate_date, rate, source_id, quality_status, retrieved_at)`。

### 3.2 显式币种

- `assets.currency`、`holdings.currency`、`transactions.currency`、`cash_flows.currency`、
  `liabilities.currency` 全部是 ISO 4217 三字码，**NOT NULL + CHECK**。
- **代码前缀推断只作为导入时的默认值建议**，不作为运行时依据。
- 任何金额没有币种 → 拒绝入库（不是一个"默认币种"）。

### 3.3 汇率对来自行情源

继续复用现有两个源：

| 源 | 用途 | 现状 |
|---|---|---|
| Frankfurter / ECB 参考汇率 | 主源 | 工作日频率；周末/假日沿用上一日（`datasource.py:191-195` 已注明） |
| Yahoo `CNY=X`（离岸） | 兜底 | 4 次尝试 + 429 退避（`datasource.py:233-242`） |

新增货币对时按需扩展取数；**每个汇率行都带 `source_id` 与 `retrieved_at`**。

## 4. 取汇率的规则

给定原币 `c`、目标币 `b`、日期 `t`：

```
1. 若 c == b → rate = 1，rate_date = t，source = "identity"
2. 查 fx_rates 中 (c, b) 且 rate_date <= t 的最近一条
3. 若无直接对 → 尝试三角兑换（经 USD 或本位币），取 2 跳路径，记录 path
4. 仍无 → 返回 None（**不返回 0，不返回 1**）
```

**取到的汇率必须携带它自己的 `rate_date`**，因为它可能不是 `t` 当天的价。

### 4.1 三角兑换

```
rate(c → b) = rate(c → u) × rate(u → b)
```

- 中间币固定选 USD 或本位币（可配置）。
- 三角兑换得到的汇率 `quality_status` 至少是 `STALE` 提示，并在快照里记录 `fx_path`。

## 5. 缺失的处理（核心）

### 5.1 绝不做的事

- 不用 1 代替缺失汇率（那是"假设币种相同"）。
- 不用 0 代替缺失汇率。
- 不把未换算的外币金额静默并入本位币合计。

### 5.2 正确的做法

| 场景 | 处理 | 呈现 |
|---|---|---|
| 估值日无汇率且无更早的 | 该项**不计入**合计 | 列入 `unvalued_assets`，原因 `missing_fx` |
| 汇率陈旧（超过 `STALE_AFTER`） | 用最后已知汇率计算 | 标注 `STALE` + 显示 `rate_date` 与滞后天数 |
| 汇率质量可疑（异常跳变） | 标记 `SUSPECT`，仍计算但告警 | 数据质量面板列出 |
| 汇率来源不可用（网络失败） | 沿用缓存，并更新 `retrieved_at` 不动 | 报告显示"来源未刷新" |

`STALE_AFTER` 建议：主要货币对 7 天，周末/长假顺延。阈值可配置（放 `app_settings`）。

## 6. 换算发生在哪一层

**只发生在计算引擎里**（`engines/currency`），不在领域对象里、不在 UI 里。

- 领域对象保存**本币金额 + 币种**。
- 计算引擎按估值日取汇率并换算，结果带上 `fx_rate` / `fx_rate_date` / `fx_source_id`。
- 快照里**存本位币合计 + 逐项本币与汇率**，可反算。

这保证"换一个本位币"只需要重算，不需要改历史数据。

## 7. 汇率影响必须被量化

现有项目已经有这个思路：`report["fx_check"]` 跑两遍回测（换汇 / 不换汇）并报告 CAGR 差。
V1.0 沿用并扩展：

| 检查 | 内容 |
|---|---|
| 汇率影响 | 换汇 / 不换汇的净资产差 |
| 汇率新鲜度 | 各货币对最后更新日期与滞后天数 |
| 三角兑换路径 | 哪些资产走了三角路径，路径是什么 |
| 缺失清单 | 哪些资产/负债在当前估值日无法换算 |

## 8. 数据质量披露

每一项自动估值在 UI 与 API 上都要能回答：

- 用的是哪一天的汇率？
- 哪个来源？
- 是直接对还是三角兑换？
- 滞后几天？

现有前端已有数据质量面板与 pass/warn/fail 三态（`report.py:888-918` 一带），
V1.0 复用同一套呈现方式，不另起一套。

## 9. 测试清单

| # | 情形 | 期望 |
|---|---|---|
| X1 | 同币种 | `rate == 1`，不查表 |
| X2 | 直接对存在 | 取到，携带 `rate_date` |
| X3 | 只有更早的汇率 | 取到最近一条，标 `STALE` |
| X4 | 完全无汇率 | 返回 `None`；**不产生 0 或 1** |
| X5 | 三角兑换 | 结果正确，`fx_path` 被记录 |
| X6 | 汇率跳变异常 | 标 `SUSPECT` 并告警 |
| X7 | 缺失汇率的资产 | 列入 `unvalued_assets`，**不进入合计** |
| X8 | 汇率源为 0 的行 | 视为**坏数据**，不得被当作"有效汇率" |
| X9 | 换本位币重算 | 原始金额不变，历史按新本位币重算 |
| X10 | 汇率元数据 | 每条汇率都有 `source_id` 与 `retrieved_at` |
