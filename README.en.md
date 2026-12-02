<div align="center">

# 📊 vlab — Local-First Portfolio Backtesting Lab

**An honest backtesting lab, not a pretty drawdown curve.**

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

<p align="center"><sub>18 <!-- vlab:demo-seconds=18 -->-second tour: dual windows, 8 <!-- vlab:kpi-count=8 --> KPIs, equity &amp; drawdown curves, yearly returns, sortable performance table.</sub></p>

<p align="center">
  <a href="https://github.com/aazh2026/vlab/stargazers"><img alt="Star vlab on GitHub" src="https://img.shields.io/github/stars/aazh2026/vlab?style=social&label=%E2%9C%95%20Star"></a>
  <a href="https://github.com/aazh2026/vlab/issues/new?template=bug_report.yml"><img alt="Report a bug" src="https://img.shields.io/badge/bugs-welcome-ff6b6b?style=social&label=%F0%9F%90%9B%20Report%20a%20bug"></a>
  <a href="https://github.com/aazh2026/vlab/discussions"><img alt="Join the discussion" src="https://img.shields.io/badge/discussions-ask%20me-blueviolet?style=social&label=%F0%9F%A9%B8%20Discuss"></a>
</p>

<p align="center"><sub>
[Chinese version](README.md) · [Blog post](docs/POST_zh.md) · [Live demo](https://postcodeengineering.com/vlab/)
</sub></p>

</div>

---

## ⚠️ Disclaimer

> **For research and education only. All results are backtests on historical data. Past performance does not predict future returns, and nothing here constitutes investment advice, an offer, or a recommendation. Investing involves risk — you are solely responsible for your own decisions.**

---

## 👀 Who should star this

If **any** of these apply, this repo is directly useful to you:

- **You have written your own backtest script** — the 801 <!-- vlab:test-count=801 --> regression tests are effectively a checklist of the traps; diff your code against it
- **You believe "backtest numbers" but not the measurement conventions** — dual windows, uninvestable weight stays in cash, excess weight is never renormalised: each of these three will change your conclusion
- **You build portfolio dashboards** — 26 <!-- vlab:n-strategies=26 --> strategy curves, a sortable performance table and chained yearly returns you can copy into an internal board
- **You are deciding whether to write your own engine** — don't. The Python side of this repo is pure standard library with zero third-party runtime dependencies, so `git clone` and run still works
- **You care about the bug rate of backtesting software** — the public bug log below is a case study in its own right
- **You run parameter grids or screen factors** — the `overfit gap` tells you how much of the "in-sample optimum" was luck; `oracle_oos` is the upper bound you could have had but did not
- **You worry your strategy peeked into the future** — the guard makes `mat[c][i+1]` raise instead of quietly returning a future price
- **You want to embed a backtester in a web page** — `src/vlab/web/sandbox.js` is a zero-dependency browser-side engine that is **bit-for-bit identical** to the Python engine (CI runs a node parity check on every push)

**If you only want one number:** the value of this allocation is cutting the drawdown to roughly −10%, at the cost of about 5.43 percentage points of annual return. It is not a better way to make money; it is a way to stay solvent.

---

## What the backtest actually says

Initial capital ¥1,000,000, 5bp commission + 3bp slippage, monthly rebalancing.

**Window A (2019–to date, the investable one)**

<!-- vlab:win-a-table:start -->
| Strategy | CAGR | Max drawdown | Sharpe | Final equity |
|---|---|---|---|---|
| S&P 500 only | **13.82%** | -33.07% | 0.65 | ¥2,952,877 |
| Gold ETF only | 12.17% | -39.73% | 0.63 | ¥2,612,641 |
| Dividend low-vol only | 11.26% | -16.53% | 0.59 | ¥2,440,704 |
| 12-asset equal weight | 10.27% | -16.15% | **1.01** | ¥2,266,124 |
| **Steve allocation + gold timing** | 8.31% | **-8.86%** | 0.92 | ¥1,949,107 |
| **Steve allocation (static)** | 8.00% | **-8.91%** | 0.88 | ¥1,904,160 |
| 60/40 portfolio | 6.83% | -10.47% | 0.59 | ¥1,737,257 |
| CSI 300 ETF only | 5.52% | -44.64% | 0.19 | ¥1,567,053 |

<!-- vlab:win-a-table:end -->

**Window B (2008–to date, includes the financial crisis)**

<!-- vlab:win-b-table:start -->
| Strategy | CAGR | Max drawdown | Sharpe | Final equity |
|---|---|---|---|---|
| S&P 500 only | **10.49%** | -47.40% | 0.46 | ¥7,055,245 |
| 12-asset equal weight | 7.50% | -16.15% | **0.71** | ¥4,122,081 |
| 7-asset equal weight (index proxy) | 5.26% | -33.19% | 0.26 | ¥2,730,261 |
| **Steve allocation + gold timing** | 5.20% | **-10.56%** | 0.57 | ¥2,699,622 |
| **Steve allocation (static)** | 5.03% | **-10.08%** | 0.54 | ¥2,617,023 |
| CSI 300 ETF only | 4.24% | -52.86% | 0.10 | ¥2,258,160 |

<!-- vlab:win-b-table:end -->

### The honest conclusion

<!-- vlab:conclusion:start -->
- Window B spans 18 years and includes the 2008 crash: the Steve allocation draws down **-10.08%**, while pure CSI 300 is **-52.86%** and pure S&P 500 is **-47.40%**
- The price is **5.45 percentage points** of CAGR (5.03% vs 10.49%)
- **Gold banding barely helps** (+0.30 pp of CAGR, drawdown -8.91% → -8.86%)

<!-- vlab:conclusion:end -->

If you want the highest return, this allocation is the wrong answer. If you want to survive 18 years without being taken out, it might be the right one.

---

## What this repo is actually about

Most backtest bugs are not in the code — they are in the **measurement conventions**:

| Trap | What it does to your conclusion |
|---|---|
| **Calendar alignment** | A trading holiday in one market is valued at zero in the other, which manufactures a −90% drawdown and a 1618% volatility |
| **Cash that is not cash** | A money-market ETF whose yield is distributed instead of reflected in its price shows a 0% CAGR for an all-cash portfolio |
| **Renormalised weights** | Weight belonging to an asset that was not listed yet spills onto the assets that were, faking a −30% single year |
| **Look-ahead** | Reading `mat[c][i+1]` at decision time is silent cheating; the guard turns it into a loud error |
| **Window bias** | Backtesting from 2001 with ETFs that listed in 2014 lets assets enter before they existed |
| **Selection bias** | The best parameter found in-sample is not the best parameter out-of-sample, and the gap is measurable |
| **Copying numbers instead of measuring** | Every figure in this README is regenerated from `docs/report.json`; a hand-copied number is a number that starts lying the day the data refreshes |

---

## 🌐 Backtesting in the browser

The live demo is a GitHub Pages site — **fully static, no backend**. That means the dashboard's "custom strategy sandbox" cannot depend on `POST /api/sandbox`: a stranger clicking *run backtest* would get a 404.

The fix is to publish the **processed price matrix** with the site and let the browser do the backtest:

```
docs/market.js           the price matrix
                        — money-market synthesis, dividend approximation and USD→CNY conversion already applied
src/vlab/web/sandbox.js  the browser-side backtest engine (zero dependencies, plain JS)
```

The dashboard probes for a backend once at start-up: if there is one, it uses it; if not, it falls back to the in-browser engine. **Both paths produce identical numbers** — not "roughly the same", but bit-for-bit.

That claim is not taken on trust, it is enforced by CI:

```bash
python3 scripts/parity_fixture.py   # generate the parity fixture
node    scripts/parity_check.js      # node parity check: JS engine ≡ Python engine
```

Open `docs/index.html` directly from disk and the dashboard still works offline (`file://` blocks `fetch`, so it falls back to the sibling `data.js`).

---

## Features

- **Zero third-party *runtime* dependencies on the Python side** — the compute core is pure standard library; the front end is React (build-time only, see [ADR-008](docs/decisions/ADR-008-react-frontend.md))
- **Zero-CDN front end** — React components plus hand-written SVG charts, nothing loaded from a CDN; **double-clicking `docs/index.html` works offline**
- **Real market data** — Tencent ifzq (A-shares) and Sina (full US history), auto-paginated and cached locally
- **Full performance metrics** — CAGR / volatility / Sharpe / Sortino / Calmar / drawdown interval location / chained yearly returns
- **Two honest windows** — "investable" and "long window with same-basis index proxies" are never mixed
- **Regression tests pin every historical defect** — 801 tests (strategy 59 + property 48 + validation 30 + sandbox 29 + parity 32 + proxy 30 + fx 24 + provenance 32 + input-contract 28 + decision-contract 30 + account-state 28 + data 15 + docs 58 + time-consistency 14 + domain-core 35 + wealth-model 59 + wealth-engine 47 + api-contract 47 + persistence 43 + ledger 26 + imports 21 + market-data 32 + security 27 + performance 7) <!-- vlab:test-breakdown=801 tests (strategy 59 + property 48 + validation 30 + sandbox 29 + parity 32 + proxy 30 + fx 24 + provenance 32 + input-contract 28 + decision-contract 30 + account-state 28 + data 15 + docs 58 + time-consistency 14 + domain-core 35 + wealth-model 59 + wealth-engine 47 + api-contract 47 + persistence 43 + ledger 26 + imports 21 + market-data 32 + security 27 + performance 7) --> in a few seconds
- **Interactive dashboard** — every strategy of both windows side by side, toggleable legend, sortable table, and a full English mode (strategy names, window names, asset names, allocation tiers and scenario notes all switch; CI has an assertion that forbids a single Chinese character in the English UI)
- **The dashboard shows where the numbers come from** — a new "Data provenance & coverage" section: for every asset, the first day the engine actually has a price (not the listing day, not the day the crawl started), the last one, how many days were cut, which proxy filled the gap, which FX source converted the USD assets, and whether the cache has gaps — all computed live, with English twins for the English mode
- **The sandbox runs on the static site** — a browser-side engine that is bit-for-bit identical to the Python one, so GitHub Pages without a backend is fine
- **Property module: cash vs house** — mortgage amortisation, rent and taxes, vacancy loss, transaction taxes; it reports the break-even rent, the break-even price growth and a sensitivity grid over price × rent × rate
- **The property panel spells out its assumptions** — "what is holding this conclusion up" has to be visible: rent, mortgage rate, vacancy loss, taxes and management fees are listed one by one, and any assumption that did **not** enter the calculation is flagged as *not applied* with the reason (selling costs, for instance: the model marks to market and never sells, so they were never charged — quietly listing them as applied would be a lie)
- **The property panel says which years the numbers cover** — a "final value" needs a horizon: the projection window (which day to which day), the number of years, and the **assumed annual house-price growth** are all on the page, and the cash-side note ("this is an extrapolation, not a forecast") moved from the report JSON onto the page — a disclosure nobody can see is not a disclosure
- **The dashboard shows its own evidence** — the three grid-search rows, the in-sample pick, the **oracle baseline**, the **overfit gap**, the out-of-sample degradation, the **cost assumptions** (5bp commission + 3bp slippage) and the cash-interest / FX-conversion cross-checks all moved from the report JSON onto the page — the answer to "can these numbers survive parameter choice?" belongs to the reader, not to a JSON file
- **Look-ahead guard** — a strategy can only read data up to the current day; `mat[c][i+1]` raises `LookAheadError`
- **Strategy validation** — in-sample/out-of-sample split, parameter grid search (with the overfit gap and an oracle baseline), walk-forward; one CLI command produces the report
- **CI on Python 3.9–3.12** plus the GitHub Pages static site

---

## Use it as a library

```python
from vlab import engine, strategies, windows

series = engine.load_series()
dates  = engine.trading_dates(series)
mat    = engine.align(series, dates)

# switch to the investable window
D, M = windows.slice_window(dates, mat, "A")

# run a strategy
res = engine.backtest(strategies.STRATEGIES["steve"].fn, M, D,
                       start_cash=1_000_000, fee_bps=5, slip_bps=3)
metrics = engine.metrics_of(res["curve"])
print(engine.fmt(metrics, "Steve"))
```

Writing your own strategy is one function:

```python
from vlab.core.decision import StrategyDecision

def my_strategy(date, mat, dates, i):
    # only data up to and including the current day is visible
    return StrategyDecision.rebalance(
        {"sh512890": 0.5, "sh518880": 0.3, "sh511990": 0.2})
```

A strategy has to say what it means (Phase 5b): `StrategyDecision.hold()`
(do nothing), `.liquidate()` (sell everything) or `.rebalance(weights)` (move to
the target weights). Returning a plain weight dictionary still works — it
raises one deprecation warning — but returning `None` is refused: before,
`None` and `{}` both meant "liquidate", so a strategy that forgot its `return`
became a silent full liquidation on some rebalancing day.

---

## Quick start

**From source (nothing to install, no network needed for the tests)**

```bash
git clone https://github.com/aazh2026/vlab.git
cd vlab

# run the regression suite (no dependencies, no network)
python3 -m unittest discover -s tests -v

# fetch market data (~9MB, cached into data/)
PYTHONPATH=src python3 -m vlab fetch

# build the backtest report
PYTHONPATH=src python3 -m vlab report

# land the quotes into a database (row by row, with their provenance)
PYTHONPATH=src python3 -m vlab land --db vlab.db

# doctor: find every dirty point in the cache (zero / NaN prices, repeated
# or reversed dates, mismatched lengths) before a backtest trips over it
PYTHONPATH=src python3 -m vlab doctor

# serve the local dashboard → http://127.0.0.1:8765
PYTHONPATH=src python3 -m vlab serve
```

**Homebrew (live, zero dependencies)**

```bash
brew tap aazh2026/vlab
brew install aazh2026/vlab/vlab

vlab test          # run the regression suite
vlab fetch && vlab report && vlab serve
```

**pip (zero dependencies, Python 3.9+)**

The wheel and sdist are built and verified by CI (`dependencies = []`). **PyPI publication is in progress**; until then you can install from GitHub Releases:

```bash
pip install https://github.com/aazh2026/vlab/releases/download/v1.1.1/vlab-1.1.1-py3-none-any.whl

vlab --help
```

Once it is on PyPI this becomes `pip install vlab`.

> All three routes run the same engine, the same metrics and the same dashboard — only the installation differs.

**Live demo**: <https://postcodeengineering.com/vlab/>

---

## Layout

```
src/vlab/
  engine.py       backtest engine: weight normalisation, fills, cash conservation
  metrics.py      metrics: CAGR / Sharpe / Sortino / drawdown intervals / yearly returns
  strategies.py   strategy registry
  windows.py      the two windows and how to slice them
  datasource.py   multi-source market data (Tencent → Sina → Yahoo)
  report.py       report builder (disclaimer, methodology, bug log)
  property.py     property module: amortisation, cash vs house, sensitivity grid
  guard.py        look-ahead guard: strategies may only read [0, i]
  validate.py     validation: holdout / parameter_sweep / walk_forward
  web/            dashboard: server.py (stdlib HTTP) + api_v1.py (/api/v1 ledger API)
                    + app.js / app.css (built React bundle) + index.html (shell)
                    + sandbox.js (browser-side engine, bit-for-bit equal to Python)
webapp/           front-end source (React components; npm install, then npm run build)
  src/App.jsx       view shell: dashboard / ledger / import center / data center / settings
  src/panels/       panel components (equity curve, drawdown, yearly returns, data confidence…)
  src/views/        the five views
  src/lib/          formatting, i18n, SVG chart primitives, report loading
  src/state.jsx     global state + localStorage persistence
  build.mjs         esbuild bundle → src/vlab/web/{app.js,app.css,index.html}
tests/
  test_regressions.py   historical defects, cash conservation, no look-ahead
  test_property.py      amortisation, break-even, sensitivity grid
  test_validate.py      guard interception, holdout split, walk-forward
  test_sandbox.py       sandbox weight semantics: cash, no shifting, over-weight flags
  test_parity.py        front-end/back-end parity + static site completeness
  test_api_v1.py        /api/v1 contract + the three security fixes
  test_docs.py          the numbers in the docs must match reality
scripts/
  build_site.py         build the static site (docs/ is the Pages publish directory)
  parity_fixture.py     generate the parity fixture
  parity_check.js       node parity check: JS engine ≡ Python engine
  browser_check.js      real browser check (static server, no backend)
  mobile_check.js       narrow-screen check (no horizontal overflow, single column, tappable)
  live_check.js         real browser check against the public URL
  sync_readme.py        regenerate the numbers in this file from report.json
examples/
  momentum_rotation.py  a runnable custom-strategy example
```

### Rebuilding the front end

The front-end source lives in `webapp/`; the **build output** lands in
`src/vlab/web/app.js` and `app.css` (shipped inside the wheel, so
`pip install vlab` gives you the dashboard too). After editing anything under
`webapp/src/**` you must rebuild, otherwise the site still runs the old code:

```bash
cd webapp && npm install && npm run build && cd ..
python3 scripts/build_site.py     # refresh site/ and docs/
```

`scripts/build_site.py` checks the **front-end fingerprint** baked into the
bundle (the sha256 of `webapp/src/**`) against the current sources — if you
forgot to rebuild it fails loudly instead of quietly publishing stale code.
CI adds `npm ci && npm run build && git diff --exit-code`: the committed
bundle must be byte-for-byte reproducible from source.

---

## The bugs this lab found (and fixed)

| # | Bug | What it did | Fix |
|---|---|---|---|
| 1 | **Cross-market holidays not aligned** | A holiday gap valued at zero produced a −90% drawdown and 1618% volatility | Forward-fill alignment |
| 2 | **Money-market yield evaporated** | Constant NAV hid the yield, so an all-cash portfolio showed a 0% CAGR | Synthesise a 1.8% APY |
| 3 | **Weights over-normalised** | Unlisted assets' weight spilled onto tradable ones, faking a −30% single year | Excess weight stays in cash |
| 4 | **Sortino below Sharpe** | The downside deviation used the wrong denominator | Fixed formula, pinned by a test that Sortino ≥ Sharpe whenever excess return is positive |
| 5 | **Front-adjustment artefacts in the price series** | Early ETF history showed impossible jumps (one year +4503%), which would have been booked as strategy alpha | Non-positive prices and impossible one-day moves are dropped whole, and every ETF is reconciled against its tracked index year by year before any proxy is used |
| 6 | **A dashboard that promised interest it never paid** | The UI claimed "idle cash earns the money-fund rate" while the engine used 0% | Removed the claim, replaced it with an explicit rate input (default 0%), and the report now discloses the interest actually earned |

Every one of these is pinned by a regression test.

---

## Methodology (as reported by the engine)

<!-- vlab:methodology:start -->
- **WARN** — The holdout verdict depends on where you split: Same config, two split points: at 2022-12-22 Sharpe 0.76→1.04 (+0.27), at 2024-07-18 0.93→0.74 (-0.19). The verdict flips with the split — a single holdout is not evidence of robustness.
- **FAIL** — Grid-search optimum shows a clear selection bias: In-sample best lookback=120 → out-of-sample Sharpe 0.126; oracle baseline lookback=20 → 0.407; overfit gap = 0.281.
- **PASS** — Fee sensitivity is acceptable: Doubling fees (5→10 bp) moves CAGR from 8.00% to 7.98% (-0.02 pp).
- **PASS** — Target weights were fully investable in Investable 2019–to date: Every target weight had a price on every trading day in Investable 2019–to date.
- **FAIL** — Target weights could not be filled on 57% of days: On 2740/4782 days (57%) in Long window 2008–to date (same-basis index proxies) some target weights had no listed price and stayed in cash; at worst only 40% of the target was actually invested. Drawdown in that window is therefore optimistic.
- **WARN** — Early history back-filled with same-scope index proxies, seam-checked: Accepted 4 same-scope proxies: sh510300<-ixsh000300 (drift -0.75%/yr, tracking error 7.42%, expected seam difference -7.0% by drift extrapolation, measured seam jump +3.25%), sh510880<-ixsh000922 (drift +0.02%/yr, tracking error 15.28%, expected seam difference +0.1% by drift extrapolation, measured seam jump +4.16%), sh513100<-usQQQ.OQ (drift -0.16%/yr, tracking error 18.86%, expected seam difference -2.0% by drift extrapolation, measured seam jump +0.56%), sh518880<-usGLD.OQ (drift -0.00%/yr, tracking error 13.52%, expected seam difference -0.0% by drift extrapolation, measured seam jump +0.10%). Risk-side view of the accepted proxies (a similar return does not mean a similar risk profile): sh510300 (return correlation 0.97, beta 1.19, downside beta 1.22, max drawdown difference +7.2%, tail correlation 0.93), sh510880 (return correlation 0.92, beta 1.42, downside beta 1.49, max drawdown difference +21.8%, tail correlation 0.86), sh513100 (return correlation 0.63, beta 0.63, downside beta 0.55, max drawdown difference +1.9%, tail correlation 0.07), sh518880 (return correlation 0.66, beta 0.61, downside beta 0.64, max drawdown difference +2.2%, tail correlation 0.46). Cross-market proxies are compared at the information time: usQQQ.OQ closes 1 trading session after the A-share ETF, usGLD.OQ closes 1 trading session after the A-share ETF, so each one is paired with the close that was already knowable when the ETF closed. Rejected 1: sh512890<-ixsh000922 (relative drift +3.38%/yr exceeds the ±2%/yr limit; the seam would fake a jump). 3 assets have no usable proxy at all (sh511010; sh511990; sh512800); their weights stay in cash in early windows. 2 ETF series did not reconcile with the index they track and were cut back to their trusted start: sh510300 from 2015-01-05 (dropped 633 days); sh510880 from 2015-01-05 (dropped 1448 days).
- **PASS** — Foreign assets are converted on their own pairs; missing rates are never filled in: FX comes from ecb with 6633 points cached (2000-12-29 to 2026-11-27); the rate table holds 1 pair(s): USD/CNY (6633 points, 2000-12-29 to 2026-11-27). Foreign-currency assets are converted to CNY on their own pairs: usAGG.OQ on USD/CNY (5510 days converted, 0 day(s) without a rate); usGLD.OQ on USD/CNY (5540 days converted, 0 day(s) without a rate); usIWM.OQ on USD/CNY (5400 days converted, 0 day(s) without a rate); usQQQ.OQ on USD/CNY (4922 days converted, 0 day(s) without a rate); usSLV.OQ on USD/CNY (4614 days converted, 0 day(s) without a rate); usSPY.OQ on USD/CNY (6514 days converted, 0 day(s) without a rate); usUUP.OQ on USD/CNY (4968 days converted, 0 day(s) without a rate); usXLF.OQ on USD/CNY (6514 days converted, 0 day(s) without a rate). No day was missing a rate in this conversion.
- **PASS** — Data health check: usable start dates and extreme moves: Usable start date per asset and every single-day move beyond ±50% are listed in the report; the dirty prefix of an adjusted series is dropped, never forward-filled.
- **WARN** — The long window is a reconstruction, not a point-in-time backtest: The Long window 2008–to date (same-basis index proxies) was run under both semantics on the same calendar: reconstructed CAGR +5.03%, max drawdown -10.1%; point-in-time CAGR +4.25%, max drawdown -9.7%; the gap is -0.79%. 7627 rows in the long window are proxy-stitched (8.1% of all rows); they are few, but they are what makes that history a reconstruction rather than point-in-time. Every one of the 94529 price rows carries a provenance tag: 54787 actual, 32115 model-synthesised, 7627 proxy-stitched.
- **FAIL** — MA200 trend overlay is ineffective: No drawdown improvement in 2008; adds complexity without benefit.
- **WARN** — US equities use a total-return approximation: Prices adjusted by a fixed annual dividend yield, not exact reinvestment.
- **WARN** — Trades execute at rebalance-day close: No intraday timing; no market-impact model beyond fixed slippage.
- **WARN** — Gold banding adds little: Banding moves CAGR 8.00% → 8.31% (+0.30 pp) and max drawdown -8.91% → -8.86% (+0.05 pp).

<!-- vlab:methodology:end -->

---

## Known limitations

| Item | Notes |
|---|---|
| **US assets use a total-return approximation** | Prices are adjusted by a fixed annual dividend rate rather than exact dividend reinvestment, which slightly overstates long-horizon US returns |
| **Fills use the rebalance day's close** | No intraday timing is modelled, and no market impact beyond the spread is modelled |
| **Gold banding barely helps** | About +0.29pp of CAGR and no meaningful drawdown improvement — probably not worth the complexity |
| **The MA200 trend layer is proven useless** | It does not improve the 2008 drawdown; it is kept only as a control and should be removed in real use |
| **The grid-search optimum carries a real selection bias** | The in-sample winner loses 0.281 Sharpe out-of-sample (the overfit gap); the oracle baseline is the real upper bound |
| **Early ETF history depends on index proxies** | Window B back-fills the pre-listing stretch with the **same index's** own history, and every pair is tested for relative drift and seam continuity. Accepted: `sh510300`←`ixsh000300`, `sh510880`←`ixsh000922`, `sh513100`←`usQQQ.OQ`, `sh518880`←`usGLD.OQ`. Rejected: `sh512890`←`ixsh000922` (relative drift +3.38%/yr exceeds the ±2%/yr threshold and the seam would fabricate a step). No proxy: `sh511010` (bond ETF — no long local bond index), `sh511990` (money-market ETF — it is cash, there is no risk exposure to proxy), `sh512800` (bank ETF — no local bank index history) |
| **No taxes** | A-share dividend tax, redemption fees and dividend withholding are not modelled |
| **Idle cash earns 0% by default** | The engine's default `cash_apy=0` is the conservative choice; the dashboard now has an explicit "idle cash rate" input (default 0%) and discloses the interest actually earned |
| **USD assets are converted** | `engine.load_series()` converts USD prices to CNY with the cached USDCNY series (ECB reference rates from frankfurter.app, 6633 daily points) | <!-- vlab:limit-fx-en -->
| **The FX series starts 2000-12-29** | Earlier than every US instrument's listing date (2001-01-02), so the current data contains no "missing FX, keep the USD price" mixture |
| **US dividends are still a flat annual approximation** | SPY 1.3% / XLF 2.2% / QQQ 0.6% / AGG 2.0% / IWM 1.4%. This is the largest remaining data approximation |
| **An incomplete cache changes the numbers** | If `vlab fetch` dies halfway you are left with a partial cache: the missing asset's target weight turns into cash, the numbers differ from the full universe, and **nothing fails**. The report now names them (`missing_assets`), the universe table flags the row, and `vlab report` says so out loud — but disclosure is not a substitute for a complete fetch |

---

## What's next: the V1.0 wealth ledger

Before a personal wealth ledger grows next to the backtest engine, the repository was
audited line by line: what can be reused as-is, which semantics collide with a ledger,
which paths are hard-coded, and which debts have to be paid first.

- [Codebase assessment](docs/architecture/CODEBASE_ASSESSMENT.md)
- [Migration plan](docs/architecture/MIGRATION_PLAN.md)
- [PRD](docs/prd/V1_PRD.md) · [Domain model](docs/domain/DOMAIN_MODEL.md)
- [SQLite schema](docs/database/SQLITE_SCHEMA.md) · [Net worth calculation](docs/methodology/NET_WORTH_CALCULATION.md)
- [Architecture decisions](docs/decisions/ADR-001-local-first.md)
- [Document index](docs/README.md) · [System invariants](docs/INVARIANTS.md)

**Progress so far**: Phase 0 (assessment and plan) is done — 17 design documents.
Phase 1 (domain foundation) landed in `src/vlab/core/` and `src/vlab/domains/`
(money as Decimal, no implicit cross-currency arithmetic, traceable valuation
sources, holdings rebuilt from transactions). Phase 2 (SQLite persistence)
landed in `src/vlab/infrastructure/` (foreign keys enforced on every connection,
ordered idempotent migrations, 19 repositories, backup and restore).
Phase 3 (wealth ledger) landed in `src/vlab/application/` (one operation one
transaction, mistakes are reversed instead of deleted, CSV import goes
staging → validate → commit, and importing the same file twice never counts a
transaction twice). Phase 4a (market data landing) landed in
`src/vlab/infrastructure/market_data/` (atomic cache writes, the cache is never
allowed to get shorter, a seam jump refuses the merge, dirty rows are
quarantined instead of deleted, and every quote row lands in `market_quotes`
with its provenance). Phase 4b (proxy quality) landed in
`src/vlab/core/risk_profile.py` (the proxy chain goes through the cleaning
pipeline too, the seam's predicted and measured values are two separate
fields, and the annualised tracking error plus six more risk-side metrics are
reported — a metric that cannot be computed is `None`, never 0; cross-market
proxies are compared at the **information time** they were knowable — a QDII
proxy is no longer measured against a close that had not happened yet, which
took the measured correlation from 0.17 back to 0.63). Phase 4c (FX) landed in
`src/vlab/core/currency.py` and `engine.load_fx_table()` (rates are now a
**multi-currency table** looked up by date, and every rate carries its own
date; a day without a rate carries **no** base-currency price instead of the
raw foreign price, and the report says how many days that was; currencies are
declared explicitly instead of being guessed from a code prefix). Phase 4d
(provenance and semantics) landed in `src/vlab/semantics.py` and
`core/provenance.py` (every price row now says where it came from — real
market data, model-synthesised, or proxy-stitched; and the backtest's data
availability is declared as one of **three experiment semantics** instead of a
single `use_proxy` switch: investable, reconstructed, or point-in-time. The
report runs the long window under both semantics on the same calendar and the
same window: +5.03% CAGR reconstructed versus +4.25% point-in-time, a gap of
0.79 percentage points — that is the part of the long window that came from
hindsight). The landing path is wired up too: `python3 -m vlab land` writes the
prices the engine actually used into `market_quotes`, **row by row** with their
provenance — a stitched proxy row lands as `proxy`, a synthesised one as
`synthetic` — and the row in the database is character-for-character the row in
the report.

New in this round, following the second external review: the investable start
date of window A is now computed from **real** market data instead of the
index-proxy-stitched matrix — using the stitched matrix would make "is this
instrument investable yet?" depend on a proxy admission decision made after
the fact. The guard that watches it was verified against a control group: break
the rule and the test goes red.

**Phase 5a (the input contract) landed** in `src/vlab/core/validation.py` plus a
`vlab doctor` command: bad data now fails at the **entry** instead of failing
silently further down. A zero price, a NaN, a repeated or reversed date, or rows
of mismatched lengths all raise `ValidationError` and say which instrument and
which day. Before, those cases were not crashes but **false results** — a zero
price was replaced by `1e-12` and the equity curve reached 1e19, while a NaN was
quietly dropped so that the CAGR and the maximum drawdown reported two numbers
that cannot both be true. The doctor command finds every dirty point in the
cache in one pass (measured: 22 files, 3 with issues, 0 unfixable) instead of
letting a backtest blow up in the middle of the night.

**Phase 5b (the decision contract) landed** in `src/vlab/core/decision.py`: a
strategy now has to say what it means — `HOLD` (do nothing), `REBALANCE` (move
to the target weights) or `LIQUIDATE` (sell everything). Before, returning
`None` and returning `{}` meant the same thing, and both meant "liquidate": a
strategy that **forgot its `return`** became a silent full liquidation on some
rebalancing day. Now `None` is refused outright (the error says which action to
use), while the old weight-dictionary form still works and raises one
deprecation warning. A real bug fell out of this too: the momentum strategy
used to return `{}` during its warm-up period, which under the old semantics
meant "liquidate" — it wiped out its own position right after opening it. The
warm-up is now a `HOLD`. **Not one number moved**: the CAGR, drawdown, Sharpe
and final equity of all 26 window × strategy combinations are item-for-item
identical to before, and the 6376 Python/JavaScript parity assertions are
unchanged.

**Phase 5c (the continuous account) landed** in `src/vlab/core/account.py`:
the walk-forward validation used to **replay the entire history** for every
fold and then cut out the out-of-sample slice, so each fold inherited "what this
parameter looks like across all history" instead of "the positions and cash the
previous fold actually left behind", and the segments were then re-anchored at
their own first day — which **erased the return on the switching day**. There is
now an explicit `AccountState` (cash plus position *shares*, immutable; a
negative cash balance and other broken states are refused), each fold hands its
**cash and holdings** to the next one, and the composite is a single equity
path instead of four separately normalised curves glued together. The **view**
is still the full history (outside the window nothing is traded, accrued or
booked, but the strategy still sees every price, so the warm-up survives) —
separating those two things is the key design decision of this round. Measured
on real data over window B with a 4-fold momentum grid: CAGR 7.98% → **7.43%**,
Sharpe 0.514 → **0.469**, total return 2.331 → **2.074**. The extra return the
old way produced was exactly the switching day's move, dropped and accumulated.
This round touched only the validation line: **not one number in the main
backtest engine moved**.
**Phase 5d (the ledger-side engine) landed** in
`src/vlab/domains/wealth/valuation.py` plus `src/vlab/application/wealth.py`:
net worth used to live only in a formula in the docs — the `wealth_snapshots`
table and its repository were there, but **nothing ever computed a balance
sheet**, and the backtest side and the ledger side had never been reconciled.
There is now a deterministic net-worth engine (a pure function: ledger +
valuations + FX rates -> balance sheet), a **two-time-axis** snapshot ("what we
knew at the time" and "what we compute today" are two numbers, and the gap
between them is measurable), and **change attribution** (change in net worth =
market move + external flow + residual; a trade is not a market move).
One convention was settled: **cash is counted once** — a bank deposit in the
ledger is an asset (amount taken from its valuation), and the cash derived from
the transaction log is only used to *check* it; when the two disagree the gap is
named per currency instead of silently picking one of them.
**Along the way we found the specification's own golden baseline was
arithmetically wrong by 210,000**: the inputs of section 7.1 imply total assets
of 8,660,000 and net worth of **6,660,000**, while the document said 6,870,000
— a number that had been in the repository since the PRD was first committed and
that **no implementation had ever checked** (net worth existed only in prose).
It is now corrected from the inputs: the inputs did not change, the total was
derived. This round again **did not touch a single line of the backtest engine**:
everything new is on the ledger side, and the two sides now have a cross-check —
for the same trade, the cash and the share count computed by the backtest and by
the ledger must be identical; when the ledger is short by 100,000 the two sides
must disagree.

Nothing in the backtest engine changes: the regression test suite and the 6376
Python/JavaScript parity assertions keep running as they are. The live test count
is generated, never hand-written — see `scripts/sync_readme.py`.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). There is only one hard requirement:

> **Prefer a conclusion being overturned over a wrong conclusion staying in the report.**

Any pull request that changes engine behaviour must also update the regression tests and state which existing conclusions it moves.

---

## License

MIT © 2026 [aazh2026](https://github.com/aazh2026)
