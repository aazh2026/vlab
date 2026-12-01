/* 数据可信度 —— 回测面板里的一个区块。
 *
 * 回答一个问题：**这个回测的结果，数据到底有多新、来源是哪儿、有没有缺**。
 *
 * 用的是报告里**真实存在**的字段（docs/report.json 的顶层键）：
 *   行情   → universe_table[] / data_quality / lineage
 *   汇率   → fx（含 fx.status / fx.pairs）
 *   房产   → property.base.assumptions / property.base.assumption_rows
 *   财报   → 报告里**没有**这类字段，所以这一行必须老实写"缺失"
 *
 * 状态判定规则（界面上也写出来，别让用户猜）：
 *   最新   —— 时间戳等于今天
 *   过期   —— 时间戳早于今天（黄色）
 *   缺失   —— 这一类根本没有时间戳（灰色）
 * 房产假设没有市场时间戳，只能拿报告生成时间代替，所以"依据"列会写明。
 *
 * 数字一条都不许编：字段不存在就写"没有数据"，不写 0。
 */
import React from "react";
import { useApp } from "../state.jsx";
import { pct } from "../lib/format.js";

function todayISO() {
  return new Date().toISOString().slice(0, 10);
}

/* 距今多少天；日期解析不出来就返回 null（不猜） */
function daysSince(dateStr) {
  if (!dateStr) return null;
  const a = Date.parse(String(dateStr).slice(0, 10) + "T00:00:00Z");
  const b = Date.parse(todayISO() + "T00:00:00Z");
  if (isNaN(a) || isNaN(b)) return null;
  return Math.round((b - a) / 86400000);
}

/* 时间戳 → 状态键；没有时间戳就是缺失 */
function classify(dateStr) {
  if (!dateStr) return "missing";
  const t = String(dateStr).slice(0, 10);
  return t >= todayISO() ? "latest" : "stale";
}

export function DataConfidence() {
  const { state, i18n } = useApp();
  const { t } = i18n;
  const L = state.lang === "zh";
  const D = state.data;

  if (!D) {
    return (
      <section className="panel vf-confidence">
        <h2>{t("数据可信度", "Data confidence")}</h2>
        <div className="empty">
          {t("还没有报告数据，无法判断数据新旧。", "No report data yet — freshness cannot be judged.")}
        </div>
      </section>
    );
  }

  const ut = Array.isArray(D.universe_table) ? D.universe_table : [];
  const dq = D.data_quality || {};
  const lin = D.lineage || {};
  const fx = D.fx || {};
  const propBase = (D.property && D.property.base) || {};
  const assumptions = propBase.assumptions || {};
  const arows = Array.isArray(propBase.assumption_rows) ? propBase.assumption_rows : [];
  const proxy = D.proxy || {};
  const cov = D.coverage || {};
  const pit = D.point_in_time || {};

  /* 行情的最新一天：所有标的可用区间的最晚端 */
  let marketLast = "";
  ut.forEach((u) => {
    const d = u && u.usable_last;
    if (d && d > marketLast) marketLast = d;
  });
  /* 汇率的最新一天：优先用 fx.end，没有就用各标的状态里的 rate_date_last */
  let fxLast = fx.end || "";
  const fxStatus = fx.status || {};
  Object.keys(fxStatus).forEach((k) => {
    const s = fxStatus[k] || {};
    const d = s.rate_date_last;
    if (d && d > fxLast) fxLast = d;
  });
  /* 房产假设没有市场时间戳，只能用报告生成时间 */
  const reportDate = String(D.generated_at || "").slice(0, 10);

  const STATUS = {
    latest: { zh: "最新", en: "up to date", cls: "vf-chip-ok" },
    stale: { zh: "过期", en: "stale", cls: "vf-chip-warn" },
    missing: { zh: "缺失", en: "missing", cls: "vf-chip-miss" },
  };

  const proxyAccepted = Array.isArray(proxy.accepted) ? proxy.accepted : [];
  const fxPairs = Object.keys(fx.pairs || {});
  const dqi = dq.assets && dq.assets.length ? dq.assets : [];

  const rows = [
    {
      key: "market",
      cat: t("行情（价格序列）", "Market data (price series)"),
      source: t(
        "报告内嵌行情：交易所日线（实际）＋必要时用指数代理补齐",
        "Report-embedded market data: exchange daily bars (actual), index proxy backfill where needed"
      ),
      date: marketLast,
      basis: t(
        "取所有标的可用区间的最晚一天（universe_table.usable_last）",
        "Latest end of the usable range across all symbols (universe_table.usable_last)"
      ),
      note: [
        t("标的", "symbols") + " " + ut.length,
        t("代理补齐", "proxy-filled") + " " + proxyAccepted.length,
        t("代理行数", "proxy rows") + " " + ((lin.totals && lin.totals.proxy) || 0),
        t("异常极端变动", "extreme moves") + " " + (dq.n_extreme != null ? dq.n_extreme : "—"),
      ].join(" · "),
    },
    {
      key: "fx",
      cat: t("汇率", "FX rates"),
      source: fx.source
        ? t("外部汇率源：", "External FX source: ") + String(fx.source)
        : t("报告里没有汇率来源信息", "No FX source in the report"),
      date: fxLast,
      basis: t("取汇率序列的结束日（fx.end）", "End of the FX series (fx.end)"),
      note: [
        t("币对", "pairs") + " " + fxPairs.length,
        t("跳过行", "skipped rows") + " " + (fx.n_skipped_rows != null ? fx.n_skipped_rows : "—"),
        t("缺失", "missing") + " " + (fx.n_missing_total != null ? fx.n_missing_total : "—"),
        t("陈旧", "stale") + " " + (fx.n_stale_total != null ? fx.n_stale_total : "—"),
      ].join(" · "),
    },
    {
      key: "property",
      cat: t("房产假设", "Property assumptions"),
      source: t("模型假设（不是市场数据）", "Model assumptions (not market data)"),
      date: reportDate,
      basis: t(
        "这一类没有市场时间戳，用报告生成时间代替",
        "No market timestamp for this category — the report generation time is used instead"
      ),
      note: [
        t("假设条数", "assumptions") + " " + arows.length,
        t("场景", "scenario") +
          " " +
          t(
            propBase.scenario_label || propBase.scenario || "—",
            propBase.scenario_label_en || propBase.scenario || "—"
          ),
      ].join(" · "),
    },
    {
      key: "fundamentals",
      cat: t("财报 / 基本面", "Financials / fundamentals"),
      source: t(
        "报告未包含财报/基本面数据",
        "The report contains no financial-statement or fundamental data"
      ),
      date: "",
      basis: t(
        "报告里没有这一类的时间戳字段",
        "The report has no timestamp field for this category"
      ),
      note: t(
        "本次回测只用价格序列与模型假设，所以这一类是确实没有，不是丢失",
        "This backtest uses price series and model assumptions only — the category is genuinely absent, not lost"
      ),
    },
  ];

  /* 每个标的的来源构成：从 lineage.assets 里找 actual / proxy 行数 */
  const linByCode = {};
  (lin.assets || []).forEach((a) => {
    if (a && a.code) linByCode[a.code] = a;
  });

  return (
    <section className="panel vf-confidence">
      <h2>
        {t("数据可信度", "Data confidence")}
        <span className="en">{t("来源 · 新鲜度 · 缺口", "Source · freshness · gaps")}</span>
      </h2>

      <p className="cap vf-note">
        {t(
          "状态规则：把该项的最新时间戳和今天比 —— 等于今天算「最新」，早于今天算「过期」（黄色），没有时间戳算「缺失」（灰色）。",
          "Status rule: compare the item's latest timestamp with today — equal to today is “up to date”, earlier is “stale” (amber), no timestamp is “missing” (grey)."
        )}
      </p>

      {/* 宽表必须包 .tbl-wrap —— 窄屏上它自己横向滚，
          而不是把整页撑出横向滚动条（老页面就是靠这个约定才过的移动端检查）。 */}
      <div className="tbl-wrap">
        <table className="vf-table">
          <thead>
            <tr>
              <th>{t("数据类别", "Category")}</th>
              <th>{t("来源", "Source")}</th>
              <th>{t("状态", "Status")}</th>
              <th>{t("最近更新时间", "Last updated")}</th>
              <th>{t("依据与备注", "Basis and notes")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const st = classify(r.date);
              const meta = STATUS[st];
              const d = daysSince(r.date);
              return (
                <tr key={r.key}>
                  <td className="vf-strong">{r.cat}</td>
                  <td className="vf-muted">{r.source}</td>
                  <td>
                    <span className={"vf-chip " + meta.cls}>{t(meta.zh, meta.en)}</span>
                  </td>
                  <td>
                    {r.date || t("没有数据", "no data")}
                    {d != null && d > 0 ? (
                      <span className="vf-muted">
                        {" "}
                        {t("（距今", "(")} {d} {t("天）", "d)")}
                      </span>
                    ) : null}
                  </td>
                  <td className="vf-muted">
                    {r.basis}
                    {r.note ? <div className="vf-sub">{r.note}</div> : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* ---- 逐标的行情明细（真实数据，不是示意图） ---- */}
      {ut.length > 0 && (
        <details className="vf-details">
          <summary>
            {t("逐标的行情明细", "Per-symbol market data")}
            {" ("}
            {ut.length}
            {")"}
          </summary>
          <div className="tbl-wrap">
            <table className="vf-table vf-table-sm">
              <thead>
                <tr>
                  <th>{t("标的", "Symbol")}</th>
                  <th>{t("可用区间", "Usable range")}</th>
                  <th>{t("行数", "Rows")}</th>
                  <th>{t("来源构成", "Provenance")}</th>
                  <th>{t("说明", "Notes")}</th>
                </tr>
              </thead>
              <tbody>
                {ut.map((u) => {
                  const la = linByCode[u.code] || {};
                  const counts = la.counts || {};
                  const notes = L ? u.notes : u.notes_en || u.notes;
                  return (
                    <tr key={u.code}>
                      <td className="vf-strong">{i18n.assetName(u)}</td>
                      <td>
                        {u.usable_first || "—"} → {u.usable_last || "—"}
                      </td>
                      <td>{u.usable_n != null ? u.usable_n : "—"}</td>
                      <td className="vf-muted">
                        {t("实际", "actual")} {counts.actual != null ? counts.actual : "—"} ·{" "}
                        {t("代理", "proxy")} {counts.proxy != null ? counts.proxy : "—"}
                      </td>
                      <td className="vf-muted">
                        {Array.isArray(notes) && notes.length
                          ? notes.join("；")
                          : u.missing
                          ? t("数据缺失", "data missing")
                          : t("没有数据", "no data")}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </details>
      )}

      {/* ---- 窗口覆盖率：数据在窗口内到底齐不齐 ---- */}
      {(cov.A || cov.B) && (
        <details className="vf-details">
          <summary>{t("窗口覆盖率", "Window coverage")}</summary>
          <div className="tbl-wrap">
            <table className="vf-table vf-table-sm">
              <thead>
                <tr>
                  <th>{t("窗口", "Window")}</th>
                  <th>{t("平均覆盖率", "Mean coverage")}</th>
                  <th>{t("最低覆盖率", "Min coverage")}</th>
                  <th>{t("低于 90% 的天数占比", "Share of days below 90%")}</th>
                  <th>{t("首个满覆盖日", "First fully covered day")}</th>
                </tr>
              </thead>
              <tbody>
                {["A", "B"].map((w) => {
                  const c = cov[w];
                  if (!c) return null;
                  return (
                    <tr key={w}>
                      <td className="vf-strong">{w}</td>
                      <td>{c.mean != null ? pct(c.mean) : t("没有数据", "no data")}</td>
                      <td>{c.min != null ? pct(c.min) : t("没有数据", "no data")}</td>
                      <td>{c.share_below_90 != null ? pct(c.share_below_90) : t("没有数据", "no data")}</td>
                      <td>{c.first_full_date || t("没有数据", "no data")}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {pit.n_proxy_rows != null && (
            <p className="cap vf-sub">
              {t("时点一致检查：涉及代理补齐的行数 ", "Point-in-time check: rows touched by proxy backfill ")}
              {pit.n_proxy_rows}
            </p>
          )}
        </details>
      )}

      {/* ---- 数据质量与房产假设的原始读数（都是报告里真实存在的字段） ---- */}
      <details className="vf-details">
        <summary>{t("原始读数", "Raw readings")}</summary>
        <div className="vf-summary">
          <div className="item">
            <div className="l">{t("报告生成时间", "Report generated at")}</div>
            <div className="r">{D.generated_at || t("没有数据", "no data")}</div>
          </div>
          <div className="item">
            <div className="l">{t("代码指纹", "Code fingerprint")}</div>
            <div className="r">{D.code_fingerprint || t("没有数据", "no data")}</div>
          </div>
          <div className="item">
            <div className="l">{t("纳入质量检查的标的", "Symbols in quality check")}</div>
            <div className="r">{dq.n_assets != null ? dq.n_assets : t("没有数据", "no data")}</div>
          </div>
          <div className="item">
            <div className="l">{t("极端变动告警", "Extreme-move alerts")}</div>
            <div className="r">
              {dq.n_extreme != null ? dq.n_extreme : t("没有数据", "no data")}
              {dq.extreme_moves && dq.extreme_moves.length
                ? " · " + dq.extreme_moves.map((m) => m.code || "").join(", ")
                : ""}
            </div>
          </div>
          <div className="item">
            <div className="l">{t("行情首日（最早标的）", "Earliest market day")}</div>
            <div className="r">
              {dqi.length
                ? dqi.reduce(
                    (m, x) => (x && x.first && x.first < m ? x.first : m),
                    dqi[0].first || ""
                  )
                : t("没有数据", "no data")}
            </div>
          </div>
          <div className="item">
            <div className="l">{t("房价假设面积", "Assumed floor area")}</div>
            <div className="r">
              {assumptions.area_sqm != null
                ? assumptions.area_sqm + (L ? " ㎡" : " m²")
                : t("没有数据", "no data")}
            </div>
          </div>
        </div>

        {arows.length > 0 && (
          <div className="tbl-wrap">
            <table className="vf-table vf-table-sm">
              <thead>
                <tr>
                  <th>{t("假设", "Assumption")}</th>
                  <th>{t("取值", "Value")}</th>
                  <th>{t("单位", "Unit")}</th>
                  <th>{t("说明", "Why")}</th>
                </tr>
              </thead>
              <tbody>
                {arows.map((r) => {
                  const lab = (L ? r.label_zh : r.label_en) || r.label_en || r.label_zh || r.key;
                  const val = L
                    ? r.value
                    : r.value_en_key
                    ? assumptions[r.value_en_key] != null
                      ? assumptions[r.value_en_key]
                      : r.value_en
                    : r.value_en != null
                    ? r.value_en
                    : r.value;
                  const unit = (L ? r.unit_zh : r.unit_en) || "";
                  const why = (L ? r.why_zh : r.why_en) || "";
                  return (
                    <tr key={r.key}>
                      <td className="vf-strong">{lab}</td>
                      <td>{val != null && val !== "" ? String(val) : t("没有数据", "no data")}</td>
                      <td className="vf-muted">{unit}</td>
                      <td className="vf-muted">{why || t("没有数据", "no data")}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </section>
  );
}

export default DataConfidence;
