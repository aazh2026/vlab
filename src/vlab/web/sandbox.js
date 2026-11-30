/* vlab 纯前端回测引擎 / pure-frontend backtest engine.
 *
 * 为什么存在这个文件
 * ------------------
 * GitHub Pages 是纯静态站，没有后端。原来的沙盒走
 * ``fetch("api/sandbox")``，在 Pages 上必然 404 —— 陌生人点开面板
 * 点「跑回测」只会看到一个报错。这个文件把回测引擎搬到浏览器里，
 * 数据来自随站点发布的 ``market.js``。
 *
 * 口径必须与 Python 引擎**逐位一致**
 * ----------------------------------
 * 这是本项目最不能出错的地方：同一个配置，静态站和后端版如果给出
 * 不同数字，项目立意（"诚实的回测"）就没了。
 * 因此下面每个函数都是 ``src/vlab/engine.py`` / ``metrics.py`` /
 * ``sandbox.py`` / ``windows.py`` 的逐行复刻，并用
 * ``scripts/parity_check.js``（node 对拍）锁死一致性。
 *
 * 复刻时最容易错的三处（都已在 Python 端有回归测试钉死）：
 *
 *   1. ``normalizeWeights`` —— 剔除非正权重与**当日无价**资产；
 *      总权重 > 1 时按比例缩放到 1，**剩余留现金，绝不归一化分配**
 *      （BUG-3 的教训）。
 *   2. 现金计息在**调仓之后**发生，日息 ``(1+apy)^(1/244)-1``。
 *   3. 净值在**调仓之后**记录 —— 成交价即当日收盘价，净值不受调仓
 *      影响，只体现交易成本。
 */
(function (global) {
  "use strict";

  var TRADING_DAYS = 244;
  var DEFAULT_RF = 0.018;
  var DEFAULT_FEE_BPS = 5.0;
  var DEFAULT_SLIP_BPS = 3.0;
  var CURVE_POINTS = 520;

  // ---- 与 Python engine.UNIVERSE 保持一致（名称用于交易记录展示） ----
  var UNIVERSE = [
    ["sh510300", "沪深300ETF", "cn_equity"],
    ["sh510880", "红利ETF", "dividend"],
    ["sh512890", "红利低波", "dividend"],
    ["sh512800", "银行ETF", "dividend"],
    ["sh518880", "黄金ETF", "gold"],
    ["sh511010", "国债ETF", "bond"],
    ["sh511990", "货币ETF", "cash"],
    ["sh513100", "纳指ETF", "us_equity"],
    ["usSPY.OQ", "标普500", "us_equity"],
    ["usXLF.OQ", "美股金融", "dividend"],
    ["usQQQ.OQ", "纳指100", "us_equity"],
    ["usAGG.OQ", "美债", "bond"],
    ["usGLD.OQ", "美股黄金", "gold"],
    ["usSLV.OQ", "白银", "metal"],
    ["usIWM.OQ", "罗素2000", "us_equity"],
    ["usUUP.OQ", "美元指数", "fx"],
    ["ixsh000300", "沪深300指数", "index"],
    ["ixsh000922", "中证红利", "index"],
    ["ixsh000015", "上证红利", "index"],
    ["ixsh000905", "中证500", "index"]
  ];

  // 英文名：EN 模式下标的列表不该露出中文（与 src/vlab/report.py 的
  // ASSET_NAMES_EN 保持一致；一致性由 scripts/verify_site.py 校验）
  var NAME_EN = {
    "sh510300": "CSI 300 ETF", "sh510880": "Dividend ETF",
    "sh512890": "Dividend low-vol ETF", "sh512800": "Bank ETF",
    "sh518880": "Gold ETF", "sh511010": "Treasury bond ETF",
    "sh511990": "Money-market ETF", "sh513100": "Nasdaq-100 ETF",
    "usSPY.OQ": "S&P 500", "usXLF.OQ": "US financials",
    "usQQQ.OQ": "Nasdaq-100", "usAGG.OQ": "US aggregate bonds",
    "usGLD.OQ": "US gold", "usSLV.OQ": "Silver",
    "usIWM.OQ": "Russell 2000", "usUUP.OQ": "US dollar index",
    "ixsh000300": "CSI 300 index", "ixsh000922": "CSI Dividend index",
    "ixsh000015": "SSE Dividend index", "ixsh000905": "CSI 500 index"
  };

  var NAME = {};
  var CLS = {};
  UNIVERSE.forEach(function (r) { NAME[r[0]] = r[1]; CLS[r[0]] = r[2]; });

  // ---- 与 Python vlab.windows.WINDOWS 保持一致 ----
  // end 写成空串 = **到最新可得交易日为止**。写死一个结束日会静默丢掉
  // 最后那个交易日（数据多一天，窗口还停在旧日期上），标签里的年份也会
  // 从此开始漂移。
  var WINDOWS = {
    A: {
      start: "2019-01-18",
      end: "",
      label: "投资现实口径 2019–至今",
      note: "起点为所有可投标的均已上市的最早交易日（红利低波 ETF 上市日）。" +
            "这是现实中可执行的主口径。"
    },
    B: {
      start: "2008-07-01",
      end: "",
      label: "长口径 2008–至今（含同口径指数代理）",
      note: "对上市较晚的 ETF，用同一指数的同口径历史代理补齐上市前那段" +
            "（逐个检验相对漂移与接缝连续性），覆盖 2008 金融危机；" +
            "红利低波、国债、货币 ETF 没有可用的同口径代理，" +
            "它们在 2008–2013 的权重留在现金里。" +
            "用于检验极端行情下的抗跌能力，不代表可直接执行。"
    }
  };
  var DEFAULT_WINDOW = "A";

  var REBAL_MODES = {
    monthly: ["每月", "Monthly"],
    quarterly: ["每季", "Quarterly"],
    yearly: ["每年", "Yearly"],
    hold: ["买入持有（仅一次）", "Buy & hold (once)"]
  };

  // ======================================================================
  // 数据准备
  // ======================================================================

  /**
   * 把稀疏行情对齐到统一交易日轴（复刻 engine.align）。
   *
   * - 当日有报价 → 用当日价格
   * - 当日休市 → forward-fill 上一个有效价格
   * - 上市之前   → null（不可投资，不参与估值也不参与成交）
   *
   * @param {Object} market window.VLAB_MARKET
   * @param {Array<string>} dates 交易日轴
   * @returns {Object<string, Array<number|null>>}
   */
  function alignSparse(market, dates) {
    var mat = {};
    var assets = (market && market.assets) || {};
    Object.keys(assets).forEach(function (code) {
      var a = assets[code];
      var idx = a.i || [];
      var px = a.p || [];
      var col = new Array(dates.length);
      var last = null;
      var k = 0;
      for (var t = 0; t < dates.length; t++) {
        while (k < idx.length && idx[k] <= t) {
          last = px[k];
          k++;
        }
        col[t] = last;
      }
      mat[code] = col;
    });
    return mat;
  }

  /**
   * 每个自然月的最后一个交易日（复刻 engine.month_ends）。
   *
   * 月末必须按**日历**判断，不能按被截断的序列判断：早先的实现把序列
   * 的最后一天无条件当成月末，于是"历史截断在哪里"会凭空造出一次
   * 调仓 —— 同一段历史里已经发生的交易随抓取进度变了。
   *
   * @param {Array<string>} dates  被回测的那段交易日
   * @param {Array<string>} [calendar] 完整交易日历（可以比 dates 长）
   */
  function monthEnds(dates, calendar) {
    var cal = (calendar && calendar.length ? calendar : dates).slice().sort();
    var keep = {};
    dates.forEach(function (d) { keep[d] = true; });
    var out = {};
    for (var i = 0; i < cal.length - 1; i++) {
      if (cal[i].slice(0, 7) !== cal[i + 1].slice(0, 7) && keep[cal[i]]) {
        out[cal[i]] = true;
      }
    }
    return out;
  }

  /** 按频率挑出调仓日（复刻 sandbox._rebal_dates）。 */
  function rebalDates(mode, dates, calendar) {
    var me = monthEnds(dates, calendar);
    var out = {};
    if (mode === "monthly") {
      Object.keys(me).forEach(function (d) { out[d] = true; });
      return out;
    }
    if (mode === "quarterly") {
      Object.keys(me).forEach(function (d) {
        var mm = d.slice(5, 7);
        if (mm === "03" || mm === "06" || mm === "09" || mm === "12") out[d] = true;
      });
      return out;
    }
    if (mode === "yearly") {
      Object.keys(me).forEach(function (d) {
        if (d.slice(5, 7) === "12") out[d] = true;
      });
      return out;
    }
    // hold: 只在第一天调仓一次
    var first = dates.length ? dates[0] : null;
    if (!first) return out;
    Object.keys(me).forEach(function (d) {
      if (d === first || d.slice(0, 7) === first.slice(0, 7)) out[d] = true;
    });
    return out;
  }

  /** 把统一交易日轴切到指定窗口（复刻 windows.slice_window）。 */
  function sliceWindow(dates, mat, key) {
    var w = WINDOWS[key] || WINDOWS[DEFAULT_WINDOW];
    // 窗口右端 = 最新可得交易日（end 为空串时不限）
    var end = w.end || (dates.length ? dates[dates.length - 1] : "");
    var idx = [];
    for (var i = 0; i < dates.length; i++) {
      if (dates[i] >= w.start && dates[i] <= end) idx.push(i);
    }
    var D = idx.map(function (i) { return dates[i]; });
    var M = {};
    Object.keys(mat).forEach(function (c) {
      M[c] = idx.map(function (i) { return mat[c][i]; });
    });
    return { dates: D, mat: M };
  }

  // ======================================================================
  // 权重处理
  // ======================================================================

  /**
   * 剔除非正权重与当日无价资产，并把总权重收敛到 <= 1（复刻
   * engine.normalize_weights，BUG-3 修复）。
   *
   * **关键语义**：剔除后总权重仍 > 1 时按比例缩放到 1，
   * **剩余部分留在现金**，而不是强行分配给可交易资产。
   */
  function normalizeWeights(weights, mat, i) {
    var w = {};
    var tot = 0;
    Object.keys(weights || {}).forEach(function (c) {
      var v = weights[c];
      if (!(c in mat)) return;
      if (!(v > 0)) return;
      if (mat[c][i] === null || mat[c][i] === undefined) return;
      w[c] = v;
      tot += v;
    });
    if (!(tot > 0)) return {};
    if (tot > 1.0) {
      Object.keys(w).forEach(function (c) { w[c] = w[c] / tot; });
    }
    return w;
  }

  // ======================================================================
  // 回测主循环
  // ======================================================================

  /** 防御性：价格为 0 或负时不允许成交（会除零）。 */
  function pxxGuard(px) {
    return (px && px > 0) ? px : 1e-12;
  }

  /**
   * 执行一次带回测（复刻 engine.backtest）。
   *
   * 约定：
   * - 调仓在**调仓日当日收盘价**成交。
   * - 佣金 fee_bps + 滑点 slip_bps，买入上浮、卖出下压。
   * - 现金不足以完成全部买入时，按比例缩放买入金额。
   * - 权重偏离目标 2% 以内不交易。
   * - cash_apy 是**闲置现金的年化利率**（默认 0，不计息）。
   */
  function backtest(weights, mat, dates, opt) {
    opt = opt || {};
    var startCash = opt.startCash === undefined ? 1000000.0 : opt.startCash;
    var feeBps = opt.feeBps === undefined ? DEFAULT_FEE_BPS : opt.feeBps;
    var slipBps = opt.slipBps === undefined ? DEFAULT_SLIP_BPS : opt.slipBps;
    var tolerance = opt.tolerance === undefined ? 0.02 : opt.tolerance;
    var cashApy = opt.cashApy === undefined ? 0.0 : opt.cashApy;
    var rdates = opt.rebalDates || rebalDates("monthly", dates, opt.calendar);

    var fee = feeBps / 1e4;
    var slip = slipBps / 1e4;

    var cash = startCash;
    var pos = {};          // code -> 份额
    var curve = [];
    var trades = [];
    var interestEarned = 0.0;

    // 现金按 (1+apy)^(1/244)-1 的日息复利，与 metrics 的 244 交易日/年一致
    var dailyCashRate = cashApy > 0
      ? (Math.pow(1.0 + cashApy, 1.0 / TRADING_DAYS) - 1.0)
      : 0.0;

    for (var i = 0; i < dates.length; i++) {
      var d = dates[i];
      var val = cash;
      Object.keys(pos).forEach(function (c) {
        var p = mat[c][i];
        val += pos[c] * (p === null || p === undefined ? 0.0 : p);
      });

      if (rdates[d]) {
        var w = normalizeWeights(weights, mat, i);
        // 空权重也要调仓：策略返回空 = "清仓持币"（见 engine.backtest）
        cash = rebalance(cash, pos, mat, dates, i, w, val, fee, slip,
                          tolerance, trades);
      }

      // 闲置现金计息（在调仓之后 —— 当日的钱已经花在头寸上了）
      if (dailyCashRate) {
        var interest = cash * dailyCashRate;
        cash += interest;
        interestEarned += interest;
      }

      // 净值在调仓之后记录：成交价即当日收盘价，净值不受调仓影响，
      // 只体现交易成本。
      val = cash;
      Object.keys(pos).forEach(function (c) {
        var p = mat[c][i];
        val += pos[c] * (p === null || p === undefined ? 0.0 : p);
      });
      curve.push({ d: d, eq: val });
    }

    return {
      curve: curve,
      trades: trades,
      interest_earned: interestEarned,
      cash_apy: cashApy
    };
  }

  /** 在 i 日以收盘价调仓（复刻 engine._rebalance）。 */
  function rebalance(cash, pos, mat, dates, i, w, targetVal, fee, slip,
                     tolerance, trades) {
    // 1) 卖出超配
    var held = Object.keys(pos);
    for (var k = 0; k < held.length; k++) {
      var c = held[k];
      var pxv = mat[c][i];
      if (pxv === null || pxv === undefined) continue;
      var cur = pos[c] * pxv;
      var tgt = targetVal * (w[c] === undefined ? 0.0 : w[c]);
      if (cur <= tgt * (1.0 + tolerance)) continue;
      // 残余若小到会成为"粉尘"，连同残余一起卖掉、折现回现金
      // （早先的版本把残余直接 delete 掉，市值凭空蒸发）
      var sellV = (tgt < targetVal * 0.001) ? cur : (cur - tgt);
      var sellSh = sellV / pxv;
      cash += sellSh * pxv * (1.0 - fee - slip);
      trades.push({
        d: dates[i], code: c, name: NAME[c] || c,
        side: "sell", px: pxv, value: sellV
      });
      pos[c] -= sellSh;
      if (pos[c] * pxv < targetVal * 0.001) delete pos[c];
    }

    // 2) 买入低配（现金不足按比例缩放）
    var buys = [];
    var wc = Object.keys(w);
    for (var b = 0; b < wc.length; b++) {
      var code = wc[b];
      var px = mat[code][i];
      if (px === null || px === undefined) continue;
      var curV = (pos[code] === undefined ? 0.0 : pos[code]) * px;
      var tgtV = targetVal * w[code];
      if (tgtV > curV * (1.0 + tolerance)) {
        buys.push([code, px, tgtV - curV]);
      }
    }
    var need = 0;
    for (var n = 0; n < buys.length; n++) need += buys[n][2];
    var scale = 1.0;
    if (need > cash * 0.995) {
      scale = need > 0 ? (cash * 0.995 / need) : 1.0;
    }
    for (var m = 0; m < buys.length; m++) {
      var cc = buys[m][0];
      var ppx = buys[m][1];
      var amt = buys[m][2] * scale;
      if (!(amt > 0)) continue;
      var shares = amt / (pxxGuard(ppx) * (1.0 + fee + slip));
      var cost = shares * ppx * (1.0 + fee + slip);
      if (cost > cash) continue;
      cash -= cost;
      pos[cc] = (pos[cc] === undefined ? 0.0 : pos[cc]) + shares;
      trades.push({
        d: dates[i], code: cc, name: NAME[cc] || cc,
        side: "buy", px: ppx, value: amt
      });
    }
    return cash;
  }

  // ======================================================================
  // 指标（复刻 metrics.py）
  // ======================================================================

  function dailyReturns(equity) {
    var out = [];
    for (var i = 1; i < equity.length; i++) {
      if (equity[i - 1] > 0) out.push(equity[i] / equity[i - 1] - 1.0);
    }
    return out;
  }

  function cagr(equity) {
    var e = clean(equity);
    if (e.length < 2) return 0.0;
    var years = (e.length - 1) / TRADING_DAYS;
    if (!(years > 0) || !(e[0] > 0)) return 0.0;
    return Math.pow(e[e.length - 1] / e[0], 1.0 / years) - 1.0;
  }

  function volatility(returns) {
    if (returns.length < 2) return 0.0;
    var mu = 0;
    for (var i = 0; i < returns.length; i++) mu += returns[i];
    mu /= returns.length;
    var varr = 0;
    for (var j = 0; j < returns.length; j++) varr += Math.pow(returns[j] - mu, 2);
    varr /= (returns.length - 1);
    return Math.sqrt(varr) * Math.sqrt(TRADING_DAYS);
  }

  // 下行标准差 —— Sortino 的分母。对全部 N 期取 min(r,0)² 的均值再开方，
  // 分母是 N（总期数）而不是负收益天数。见 metrics.py 里的同一段说明。
  function downsideDeviation(returns) {
    if (!returns.length) return 0.0;
    var varr = 0;
    for (var i = 0; i < returns.length; i++) {
      var x = returns[i] < 0 ? returns[i] : 0;
      varr += x * x;
    }
    varr /= returns.length;
    return Math.sqrt(varr) * Math.sqrt(TRADING_DAYS);
  }

  // 返回 {maxdd, peakIdx, troughIdx}。troughIdx 是净值跌得最深的那天
  // （"最大回撤发生在什么时候"的答案），peakIdx 只是那一段回撤的起点。
  function maxDrawdown(equity) {
    if (!equity.length) return { maxdd: 0.0, peakIdx: null, troughIdx: null };
    var peak = equity[0];
    var mdd = 0.0;
    var mddPeakIdx = null;
    var mddTroughIdx = null;
    var curPeakIdx = 0;
    for (var i = 0; i < equity.length; i++) {
      if (equity[i] > peak) { peak = equity[i]; curPeakIdx = i; }
      var dd = peak > 0 ? equity[i] / peak - 1.0 : 0.0;
      if (dd < mdd) { mdd = dd; mddPeakIdx = curPeakIdx; mddTroughIdx = i; }
    }
    return { maxdd: mdd, peakIdx: mddPeakIdx, troughIdx: mddTroughIdx };
  }

  function drawdownSeries(equity) {
    var out = [];
    var peak = null;
    for (var i = 0; i < equity.length; i++) {
      peak = (peak === null) ? equity[i] : Math.max(peak, equity[i]);
      out.push(peak > 0 ? equity[i] / peak - 1.0 : 0.0);
    }
    return out;
  }

  function clean(equity) {
    var out = [];
    for (var i = 0; i < equity.length; i++) {
      var x = equity[i];
      if (x !== null && x !== undefined && x > 0) out.push(x);
    }
    return out;
  }

  function yearlyReturns(equity, dates) {
    var buckets = {};
    var order = [];
    for (var i = 0; i < dates.length; i++) {
      var y = String(dates[i]).slice(0, 4);
      if (!buckets[y]) { buckets[y] = []; order.push(y); }
      buckets[y].push(equity[i]);
    }
    order.sort();
    var out = {};
    var prevClose = null;
    for (var j = 0; j < order.length; j++) {
      var yy = order[j];
      var vals = buckets[yy];
      var base = prevClose === null ? vals[0] : prevClose;
      out[yy] = base > 0 ? (vals[vals.length - 1] / base - 1.0) : 0.0;
      prevClose = vals[vals.length - 1];
    }
    return out;
  }

  /** 一次性算出全部常用指标（复刻 metrics.summarize）。 */
  function summarize(equity, dates, rf) {
    if (rf === undefined) rf = DEFAULT_RF;
    var e = equity.map(Number);
    var r = dailyReturns(e);
    var c = cagr(e);
    var v = volatility(r);
    var mddInfo = maxDrawdown(e);
    var mdd = mddInfo.maxdd;
    var mddDate = (mddInfo.troughIdx !== null && dates && dates.length)
      ? dates[mddInfo.troughIdx] : null;
    var mddPeakDate = (mddInfo.peakIdx !== null && dates && dates.length)
      ? dates[mddInfo.peakIdx] : null;
    var dn = downsideDeviation(r);
    var y = yearlyReturns(e, dates);
    var negYears = Object.keys(y).filter(function (k) { return y[k] < 0; });
    var winCount = r.filter(function (x) { return x > 0; }).length;
    return {
      total: (e.length && e[0] > 0) ? e[e.length - 1] / e[0] - 1.0 : 0.0,
      cagr: c,
      vol: v,
      sharpe: v > 0 ? (c - rf) / v : 0.0,
      sortino: dn > 0 ? (c - rf) / dn : 0.0,
      maxdd: mdd,
      maxdd_date: mddDate,
      maxdd_peak_date: mddPeakDate,
      calmar: mdd >= 0 ? 0.0 : c / Math.abs(mdd),
      win_rate: r.length ? winCount / r.length : 0.0,
      days: Math.max(e.length - 1, 0),
      start: dates && dates.length ? dates[0] : null,
      end: dates && dates.length ? dates[dates.length - 1] : null,
      yearly: y,
      loss_years: negYears
    };
  }

  // ======================================================================
  // 曲线打包（复刻 sandbox._pack_curve）
  // ======================================================================

  /** 等距降采样索引，保留首尾（复刻 sandbox._downsample）。 */
  function downsample(n, target) {
    target = target || CURVE_POINTS;
    if (n <= target) {
      var all = [];
      for (var i = 0; i < n; i++) all.push(i);
      return all;
    }
    var step = (n - 1) / (target - 1);
    var seen = {};
    var idx = [];
    for (var j = 0; j < target; j++) {
      var v = Math.round(j * step);
      if (!seen[v]) { seen[v] = true; idx.push(v); }
    }
    idx.sort(function (a, b) { return a - b; });
    idx[0] = 0;
    idx[idx.length - 1] = n - 1;
    return idx;
  }

  function packCurve(curve) {
    var eq = curve.map(function (c) { return c.eq; });
    var dates = curve.map(function (c) { return c.d; });
    var idx = downsample(eq.length);
    var dd = drawdownSeries(eq);
    return {
      dates: idx.map(function (i) { return dates[i]; }),
      eq: idx.map(function (i) { return eq[i]; }),
      dd: {
        dates: idx.map(function (i) { return dates[i]; }),
        v: idx.map(function (i) { return dd[i]; })
      },
      final_eq: eq.length ? eq[eq.length - 1] : 0.0
    };
  }

  function metricsOf(curve) {
    var eq = curve.map(function (c) { return c.eq; });
    var dates = curve.map(function (c) { return c.d; });
    var m = summarize(eq, dates);
    return {
      total: m.total, cagr: m.cagr, vol: m.vol,
      sharpe: m.sharpe, sortino: m.sortino,
      maxdd: m.maxdd, maxdd_date: m.maxdd_date,
      maxdd_peak_date: m.maxdd_peak_date,
      calmar: m.calmar, win_rate: m.win_rate,
      days: m.days, start: m.start, end: m.end
    };
  }

  // ======================================================================
  // 样本内 / 样本外（复刻 validate.holdout）
  // ======================================================================

  /**
   * 切一段历史做样本外检验。
   *
   * 注意：与 Python 端一致 —— 样本内/外**各跑一次完整回测**，
   * 不是从全样本曲线上切两段（否则样本外的起点权益不是 100 万，
   * 指标不可比）。
   */
  function holdout(weights, mat, dates, splitRatio, opt) {
    opt = opt || {};
    var r = splitRatio === undefined ? 0.7 : splitRatio;
    var curve = backtest(weights, mat, dates, opt).curve;
    if (!curve.length) return null;

    var idx = Math.max(1, Math.floor(curve.length * r));
    if (idx > curve.length - 1) idx = curve.length - 1;
    var cut = curve[idx].d;

    var isCurve = curve.slice(0, idx);
    var oosCurve = curve.slice(idx);
    var mIs = summarize(isCurve.map(function (c) { return c.eq; }),
                         isCurve.map(function (c) { return c.d; }));
    var mOos = summarize(oosCurve.map(function (c) { return c.eq; }),
                          oosCurve.map(function (c) { return c.d; }));
    var deg = {};
    ["cagr", "sharpe", "maxdd", "calmar"].forEach(function (key) {
      deg[key] = mOos[key] - mIs[key];
    });
    return {
      split_date: cut,
      is: mIs,
      oos: mOos,
      degradation: deg,
      n_is: isCurve.length,
      n_oos: oosCurve.length
    };
  }

  // ======================================================================
  // 对外主入口（复刻 sandbox.analyze_weights）
  // ======================================================================

  /**
   * 跑一次自定义配置：回测 + 样本内/样本外切分。
   *
   * @param {Object} market window.VLAB_MARKET
   * @param {Object} weights {code: weight}
   * @param {Object} opt {window, rebal, cash0, feeBps, slipBps, splitRatio, cashApy}
   */
  function analyzeWeights(market, weights, opt) {
    opt = opt || {};
    var windowKey = WINDOWS[opt.window] ? opt.window : DEFAULT_WINDOW;
    var rebal = REBAL_MODES[opt.rebal] ? opt.rebal : "monthly";
    var cash0 = opt.cash0 === undefined ? 1000000.0 : opt.cash0;
    var feeBps = opt.feeBps === undefined ? DEFAULT_FEE_BPS : opt.feeBps;
    var slipBps = opt.slipBps === undefined ? DEFAULT_SLIP_BPS : opt.slipBps;
    var splitRatio = opt.splitRatio === undefined ? 0.7 : opt.splitRatio;
    var cashApy = opt.cashApy === undefined ? 0.0 : opt.cashApy;

    if (!market || !market.dates || !market.dates.length) {
      return { error: "no market data" };
    }

    var dates = market.dates;
    var mat = alignSparse(market, dates);
    var sl = sliceWindow(dates, mat, windowKey);
    var D = sl.dates;
    var M = sl.mat;
    if (D.length < 30) {
      return { error: "window " + windowKey + " has too few trading days (" +
                      D.length + ")" };
    }

    // ---- 清洗用户输入的权重 ----
    var cleanW = {};
    Object.keys(weights || {}).forEach(function (c) {
      var fv = Number(weights[c]);
      if (!isFinite(fv)) return;
      if (fv > 0 && c in M) cleanW[c] = fv;
    });
    if (!Object.keys(cleanW).length) {
      return { error: "no valid positive weights" };
    }

    var requestedTotal = 0;
    Object.keys(cleanW).forEach(function (c) { requestedTotal += cleanW[c]; });
    var scaled = requestedTotal > 1.0;

    // ---- 不可投资标的：权重留在现金，不转嫁 ----
    var notListed = [];
    Object.keys(cleanW).forEach(function (c) {
      var v = M[c][0];
      if (v === null || v === undefined || !(v > 0)) notListed.push(c);
    });
    var investableTotal = 0;
    Object.keys(cleanW).forEach(function (c) {
      if (notListed.indexOf(c) === -1) investableTotal += cleanW[c];
    });
    var cashWeight = Math.max(
      0.0,
      1.0 - (scaled ? Math.min(investableTotal, 1.0) : investableTotal));

    var bt = {
      startCash: cash0,
      feeBps: feeBps,
      slipBps: slipBps,
      rebalDates: rebalDates(rebal, D, dates),
      cashApy: cashApy
    };

    var res = backtest(cleanW, M, D, bt);
    var curve = res.curve;

    var out = {
      ok: true,
      window: windowKey,
      window_label: WINDOWS[windowKey].label,
      window_note: WINDOWS[windowKey].note,
      rebal: rebal,
      rebal_label: REBAL_MODES[rebal][0],
      weights: cleanW,
      requested_total: requestedTotal,
      scaled_to_one: scaled,
      not_listed: notListed,
      cash_weight: cashWeight,
      investable_total: investableTotal,
      metrics: metricsOf(curve),
      curve: packCurve(curve),
      trade_count: res.trades.length,
      fee_bps: feeBps,
      slip_bps: slipBps,
      cash_apy: cashApy,
      interest_earned: res.interest_earned
    };

    // ---- 样本内 / 样本外 ----
    try {
      var ho = holdout(cleanW, M, D, splitRatio, bt);
      if (ho) {
        out.holdout = {
          split_date: ho.split_date,
          n_is: ho.n_is,
          n_oos: ho.n_oos,
          is: ho.is,
          oos: ho.oos,
          degradation: ho.degradation
        };
      }
    } catch (e) {
      out.holdout_error = String(e && e.message ? e.message : e);
    }

    return out;
  }

  /** 每个标的在给定窗口内的可投资状态（复刻 sandbox.universe_availability）。 */
  function universeAvailability(market, windowKey) {
    if (!market || !market.dates) return [];
    var dates = market.dates;
    var mat = alignSparse(market, dates);
    var sl = sliceWindow(dates, mat,
                          WINDOWS[windowKey] ? windowKey : DEFAULT_WINDOW);
    var D = sl.dates;
    var M = sl.mat;
    var out = [];
    UNIVERSE.forEach(function (row) {
      var code = row[0];
      var col = M[code];
      var listed = !!col && col[0] !== null && col[0] !== undefined && col[0] > 0;
      var first = null;
      var hasData = false;
      if (col) {
        for (var i = 0; i < col.length; i++) {
          var v = col[i];
          if (v !== null && v !== undefined && v > 0) {
            if (first === null) first = D[i];
            hasData = true;
          }
        }
      }
      out.push({
        code: code, name: row[1], name_en: NAME_EN[code] || row[1], class: row[2],
        listed_at_start: listed, first_date: first,
        has_data: hasData
      });
    });
    return out;
  }

  // ======================================================================
  // 导出
  // ======================================================================
  var api = {
    TRADING_DAYS: TRADING_DAYS,
    DEFAULT_RF: DEFAULT_RF,
    DEFAULT_FEE_BPS: DEFAULT_FEE_BPS,
    DEFAULT_SLIP_BPS: DEFAULT_SLIP_BPS,
    WINDOWS: WINDOWS,
    DEFAULT_WINDOW: DEFAULT_WINDOW,
    REBAL_MODES: REBAL_MODES,
    UNIVERSE: UNIVERSE,
    NAME: NAME,
    CLS: CLS,
    // 内部函数也导出，供 node 对拍逐项验证
    _internal: {
      alignSparse: alignSparse,
      monthEnds: monthEnds,
      rebalDates: rebalDates,
      sliceWindow: sliceWindow,
      normalizeWeights: normalizeWeights,
      backtest: backtest,
      summarize: summarize,
      downsample: downsample,
      packCurve: packCurve,
      metricsOf: metricsOf,
      holdout: holdout
    },
    analyzeWeights: analyzeWeights,
    universeAvailability: universeAvailability
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  global.VLAB_SANDBOX = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
