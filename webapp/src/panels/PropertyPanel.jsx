/* 房产面板 —— 对应原实现 buildPropertyPanel(P)
 * （src/vlab/web/index.html:1612-1856）。
 *
 * 这个面板**不算任何东西**：每个数字都来自 report.json 的 D.property
 * （base / steve 两个情景），面板只负责把它们摆出来 —— 图表、敏感性
 * 网格、假设清单。
 *
 * 与原实现有意为之的差别
 * ----------------------
 * 1) 原实现用 innerHTML 拼假设表、盈亏平衡卡片；这里改成 JSX 文本节点。
 *    React 本身就会转义，报告里的文本带 & < > 也不会出事
 *    （原来靠 escapeHtml 兜底，那层在 JSX 里不需要了）。
 * 2) 原实现的情景切换改的是全局 S.propScn；这里走 reducer 的
 *    {type:"setPropScn"}，刷新后仍然保留（state.jsx 负责持久化）。
 *
 * DOM 契约（scripts/browser_check.js 依赖）
 * -----------------------------------------
 *   #prop                 面板根
 *   #prop h2              标题
 *   .legend .lg           情景切换按钮（.core = 当前选中）
 *   .kpis .kpi            KPI 卡片
 *   .grid3 .bug           盈亏平衡卡片
 *   table.dt              假设清单表（EN: "Assumptions behind these numbers"）
 *   .tbl-wrap             表格外层容器
 */
import React from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { pct, f2, money } from "../lib/format.js";
import { DEFAULT_CNY_FX } from "../lib/ledgerToSandbox.js";
import * as api from "../api/client.js";
import { useApiQuery, useHousehold, useHouseholds } from "../api/useApi.js";

/**
 * 差额图（房 − 币）—— 对应原实现里第二段 makeChart(host2, 170)。
 *
 * 这张图**不能**用 ChartFrame：原实现在这里自己定义了一套刻度
 * （15% padding、5 条网格线、坐标轴单位是"万"），而且刻意不调用
 * axes()，所以没有 x 轴标签。这里逐位复刻：
 *   W=1200 H=170 PL=62 PR=16 PT=14 PB=30（与 makeChart 一致）
 *   dmin/dmax 各留 15% padding，5 条网格线，零线用虚线
 */
function DiffChart({ df, months, unitLabel, diffLabel }) {
  const wrapRef = React.useRef(null);
  const svgRef = React.useRef(null);
  const [boxWidth, setBoxWidth] = React.useState(960);
  const [hoverIdx, setHoverIdx] = React.useState(null);

  React.useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const measure = () => {
      const w = el.clientWidth;
      if (w && w > 120) setBoxWidth(Math.round(w));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const W = boxWidth;
  const H = 180;
  const PL = 62;
  const PR = 18;
  const PT = 14;
  const PB = 30;
  const iw = Math.max(80, W - PL - PR);
  const ih = Math.max(40, H - PT - PB);

  let dmin = Math.min.apply(null, df);
  let dmax = Math.max.apply(null, df);
  if (dmin === dmax) {
    dmin -= 1;
    dmax += 1;
  }
  const dpad = (dmax - dmin) * 0.15;
  dmin -= dpad;
  dmax += dpad;

  const X = (i) => PL + (df.length < 2 ? iw / 2 : (i / (df.length - 1)) * iw);
  const Y = (v) => PT + ih - ((v - dmin) / (dmax - dmin)) * ih;

  const grid = [];
  for (let i = 0; i <= 4; i++) {
    const v = dmin + (dmax - dmin) * i / 4;
    grid.push({ v, y: Y(v) });
  }

  const y0 = Y(0);
  const dpts = df.map((v, i) => `${X(i)},${Y(v)}`);
  const poly = [`${X(0)},${y0}`].concat(dpts).concat([`${X(df.length - 1)},${y0}`]).join(" ");
  const fill = df[df.length - 1] >= 0 ? "var(--up)" : "var(--dn)";

  const onMove = (e) => {
    if (!svgRef.current || df.length < 2) return;
    const rect = svgRef.current.getBoundingClientRect();
    if (!rect.width) return;
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(PL, Math.min(PL + iw, relX));
    const idx = Math.round(((clamped - PL) / iw) * (df.length - 1));
    if (idx >= 0 && idx < df.length) setHoverIdx(idx);
  };

  const hoverXPx = hoverIdx != null ? X(hoverIdx) : null;
  const flipLeft = hoverXPx != null && hoverXPx > W * 0.56;
  const tipStyle =
    hoverXPx != null
      ? flipLeft
        ? { right: Math.max(8, W - hoverXPx + 14), left: "auto", top: PT }
        : { left: Math.min(W - 190, hoverXPx + 14), right: "auto", top: PT }
      : undefined;

  return (
    <div ref={wrapRef} className="chart-wrap">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        onMouseMove={onMove}
        onMouseLeave={() => setHoverIdx(null)}
      >
        {grid.map((g, i) => (
          <g key={"g" + i}>
            <line
              x1={PL}
              x2={PL + iw}
              y1={g.y}
              y2={g.y}
              stroke="var(--chart-grid)"
              strokeWidth={1}
            />
            <text x={PL - 8} y={g.y + 4} fill="var(--chart-axis)" fontSize={11} textAnchor="end">
              {(g.v / 1e4).toFixed(0) + unitLabel}
            </text>
          </g>
        ))}
        <line
          x1={PL}
          x2={PL + iw}
          y1={y0}
          y2={y0}
          stroke="var(--chart-base)"
          strokeWidth={1}
          strokeDasharray="4 4"
        />
        <polygon points={poly} fill={fill} fillOpacity={0.14} />
        <polyline
          points={dpts.join(" ")}
          fill="none"
          stroke="var(--warn)"
          strokeWidth={2.2}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        {hoverIdx != null ? (
          <>
            <line
              x1={X(hoverIdx)}
              x2={X(hoverIdx)}
              y1={PT}
              y2={PT + ih}
              stroke="var(--chart-base)"
              strokeWidth={1}
              strokeDasharray="3 3"
            />
            <circle
              cx={X(hoverIdx)}
              cy={Y(df[hoverIdx])}
              r={3.5}
              fill="var(--warn)"
              stroke="var(--panel)"
              strokeWidth={1.2}
            />
          </>
        ) : null}
      </svg>
      {hoverIdx != null && df[hoverIdx] != null ? (
        <div className="chart-tooltip" style={tipStyle}>
          <div className="chart-tooltip-date">
            {(months && months[hoverIdx]) || `#${hoverIdx + 1}`}
          </div>
          <div className="chart-tooltip-row">
            <span>{diffLabel}</span>
            <span className={df[hoverIdx] >= 0 ? "pos" : "neg"}>
              {df[hoverIdx] >= 0 ? "+" : ""}
              {(df[hoverIdx] / 1e4).toFixed(1)}
              {unitLabel}
            </span>
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function PropertyPanel() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;
  const D = state.data;
  const P = D && D.property;
  const scn = state.propScn;

  if (!P) return null;

  const S0 = P[scn] || P.base;

  /* ---- 情景切换条（原实现里的 [["base", P.base], ["steve", P.steve]]） ---- */
  const scenarios = [
    ["base", P.base],
    ["steve", P.steve],
  ].filter(([, v]) => v);

  /* ---- 免责声明 ---- */
  const disclaimer = i18n.lang === "zh" ? P.disclaimer_zh : P.disclaimer_en;

  /* ---- 持币侧情景说明：报告里写着"这是外推，不是预测"，页面必须看得见 ---- */
  const sn = S0
    ? i18n.lang === "zh"
      ? S0.scenario_note
      : S0.scenario_note_en || ""
    : "";

  /* 报告里没有 base 情景时的兜底（正常不会发生，但别让面板整块崩掉） */
  if (!S0) {
    return (
      <div className="panel" id="prop">
        <h2>
          {t("持币 vs 持房", "Cash vs House")}
          <span className="en">
            {t("上海田林十一村案例框架（非预测）", "Shanghai Tianlin Shiyi Village · framework, not a prediction")}
          </span>
        </h2>
        <div className="legend">
          {scenarios.map(([k, v]) => (
            <div
              key={k}
              className={"lg" + (k === scn ? " core" : "")}
              onClick={() => dispatch({ type: "setPropScn", scn: k })}
            >
              <span>
                {i18n.lang === "zh" ? v.scenario_label : v.scenario_label_en || v.scenario_label}
              </span>
            </div>
          ))}
        </div>
        {disclaimer ? (
          <div className="note">
            <b>{t("注意：", "Note: ")}</b>
            {disclaimer}
          </div>
        ) : null}
        <div className="empty">—</div>
      </div>
    );
  }

  const diff = S0.final_diff;
  const A = S0.assumptions;

  /* ---- KPI 八项（顺序与原实现一致） ---- */
  const items = [
    [
      t("总房价", "Total price"),
      money(S0.price0),
      "flat",
      A.area_sqm + " m² × " + money(A.price_per_sqm) + "/m²",
    ],
    [
      t("首付 + 税费", "Down + costs"),
      money(S0.down_payment + S0.buy_cost),
      "flat",
      t("首付 ", "down ") + Math.round(A.down_ratio * 100) + "% + " + t("税费 ", "costs ") + money(S0.buy_cost),
    ],
    [
      t("月供", "Monthly payment"),
      money(S0.monthly_payment),
      "flat",
      Math.round(A.mortgage_years) + "y @ " + (A.mortgage_rate * 100).toFixed(2) + "%",
    ],
    [
      t("净租金回报", "Net rent yield"),
      pct(S0.net_rent_yield),
      "flat",
      t("毛 ", "gross ") + pct(S0.gross_rent_yield),
    ],
    [
      t("Carry（净租金-房贷利率）", "Carry"),
      pct(S0.carry),
      S0.carry >= 0 ? "pos" : "neg",
      S0.carry >= 0 ? t("正 carry", "positive carry") : t("负 carry", "negative carry"),
    ],
    [
      t("持币终值", "Cash final"),
      money(S0.final_cash),
      "flat",
      i18n.lang === "zh" ? S0.scenario_label : S0.scenario_label_en || S0.scenario_label,
    ],
    [
      t("持房终值", "House final"),
      money(S0.final_house),
      "flat",
      t("市值-贷款+净现金流", "value-loan+cashflow"),
    ],
    [
      t("差额（房-币）", "Difference"),
      money(diff),
      diff >= 0 ? "pos" : "neg",
      diff >= 0 ? t("持房占优", "house ahead") : t("持币占优", "cash ahead"),
    ],
  ];

  /* "终值"必须带时间跨度：不说清楚是几年、从哪天到哪天，读者只能脑补 */
  const period = (S0.start || "") + " → " + (S0.end || "");
  const span = S0.horizon_years
    ? t(period + "（" + S0.horizon_years + " 年）", period + " (" + S0.horizon_years + " yr)")
    : period;

  /* ---- 曲线数据 ---- */
  const months = S0.months_downsampled || [];
  const xs = months.map((_, i) => i);
  const cash = S0.cash_downsampled || [];
  const house = S0.house_downsampled || [];
  const df = S0.diff_downsampled || [];

  /* ---- 盈亏平衡三项 ---- */
  const beItems = [
    [
      t("保本月租金", "Break-even rent"),
      S0.breakeven_rent ? money(S0.breakeven_rent) : "—",
      t(
        "持房要持平所需租金（当前 " + money(S0.monthly_rent) + "）",
        "rent needed to break even (now " + money(S0.monthly_rent) + ")",
      ),
    ],
    [
      t("保本房价年化涨幅", "Break-even price growth"),
      S0.breakeven_price_growth != null ? pct(S0.breakeven_price_growth) : "—",
      t("假设 " + pct(S0.price_growth) + " 时", "vs assumed " + pct(S0.price_growth)),
    ],
    [
      t("房价需下跌", "Price drop to break even"),
      S0.price_drop_to_breakeven != null ? pct(S0.price_drop_to_breakeven) : "—",
      t("一次性下跌多少才持平", "one-off drop to break even"),
    ],
  ];

  /* ---- 敏感性网格 ---- */
  const sens = S0.sensitivity || {};

  /* ---- 假设清单：结论是被什么撑起来的，读者必须看得见 ----
     每一行都来自 report.json 的 assumption_rows（输入假设）+ model_rows
     （模型设定：房价涨幅假设、投影年数、投影区间）—— 少一行就等于藏一个假设；
     applied=false 的行会写明"为什么没计入"。 */
  const arows = (S0.assumption_rows || []).concat(S0.model_rows || []);

  /* 原实现用 lastGroup 变量在遍历时插入分组标题（"输入假设" / "模型设定"）。
     这里先摊平成一张列表，渲染时只管按顺序输出。 */
  const arowList = [];
  let lastGroup = null;
  arows.forEach((r, i) => {
    if (r.group && r.group !== lastGroup) {
      lastGroup = r.group;
      arowList.push({ kind: "group", group: r.group, id: "g" + i });
    }
    arowList.push({ kind: "row", row: r, id: "r" + i });
  });

  return (
    <div className="panel" id="prop">
      <h2>
        {t("持币 vs 持房", "Cash vs House")}
        <span className="en">
          {t("上海田林十一村案例框架（非预测）", "Shanghai Tianlin Shiyi Village · framework, not a prediction")}
        </span>
      </h2>
      <p className="cap">
        {t(
          "同一笔钱：持有资产配置/货币基金 vs 买一套房。含月供摊还、租金税费、空置损耗、物业费、买卖税费。",
          "Same money: hold assets vs buy a flat — with amortisation, rent tax, vacancy, management fees and transaction costs.",
        )}
      </p>

      {/* 情景切换 */}
      <div className="legend">
        {scenarios.map(([k, v]) => (
          <div
            key={k}
            className={"lg" + (k === scn ? " core" : "")}
            onClick={() => dispatch({ type: "setPropScn", scn: k })}
          >
            <span>
              {i18n.lang === "zh" ? v.scenario_label : v.scenario_label_en || v.scenario_label}
            </span>
          </div>
        ))}
      </div>

      {/* 免责声明 */}
      {disclaimer ? (
        <div className="note">
          <b>{t("注意：", "Note: ")}</b>
          {disclaimer}
        </div>
      ) : null}

      {/* 情景说明（外推声明） */}
      {sn ? (
        <div className="note">
          <b>{t("情景说明：", "Scenario: ")}</b>
          {String(sn).replace(/\*\*/g, "")}
        </div>
      ) : null}

      {/* KPI */}
      <div className="kpis">
        {items.map(([k, v, c, x]) => (
          <div className="kpi" key={k}>
            <div className="k">{k}</div>
            <div className={"v " + c}>{v}</div>
            <div className="x">{x || ""}</div>
          </div>
        ))}
      </div>
      <div className="cap">
        {t("投影区间：", "Projection window: ")}
        {span}
      </div>

      {/* 持币 / 持房 两条净值曲线 */}
      {cash.length && house.length ? (
        <div>
          <ChartFrame
            height={300}
            xs={xs}
            ys={cash.concat(house)}
            yFmt={(v) => (v / 1e6).toFixed(2) + "M"}
            xLabels={months}
            renderTooltip={(idx) => (
              <>
                <div className="chart-tooltip-date">{months[idx] || ""}</div>
                <div className="chart-tooltip-row">
                  <span style={{ color: "var(--up)" }}>{t("持币", "Cash")}</span>
                  <span>{(cash[idx] / 1e6).toFixed(2)}M</span>
                </div>
                <div className="chart-tooltip-row">
                  <span style={{ color: "var(--acc)" }}>{t("持房", "House")}</span>
                  <span>{(house[idx] / 1e6).toFixed(2)}M</span>
                </div>
              </>
            )}
          >
            {({ X, Y }) => (
              <>
                <polyline
                  points={cash.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}
                  fill="none"
                  stroke="var(--up)"
                  strokeWidth={2.4}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
                <polyline
                  points={house.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}
                  fill="none"
                  stroke="var(--acc)"
                  strokeWidth={2.4}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              </>
            )}
          </ChartFrame>
        </div>
      ) : null}

      <div className="cap">
        {t(
          "下图：差额 = 持房终值 − 持币终值。>0 表示持房占优。",
          "Below: difference = house − cash. Above zero means the house wins.",
        )}
      </div>

      {/* 差额带 */}
      {df.length ? (
        <div>
          <DiffChart
            df={df}
            months={months}
            unitLabel={i18n.lang === "zh" ? "万" : "w"}
            diffLabel={t("房 − 币", "House − Cash")}
          />
        </div>
      ) : null}

      {/* 盈亏平衡 */}
      <div className="grid3">
        {beItems.map(([k, v, x]) => (
          <div className="bug" key={k}>
            <div className="t">{k}</div>
            <div className="d" style={{ fontSize: "17px", color: "var(--tx)", fontWeight: 600 }}>
              {v}
            </div>
            <div className="d">{x}</div>
          </div>
        ))}
      </div>

      {/* 敏感性网格 */}
      {sens && sens.grid ? (
        <>
          <div className="cap">
            {t(
              "敏感性网格：房价 × 租金。差额 > 0 表示持房占优（房贷利率见下方假设表）。",
              "Sensitivity grid: price × rent. Difference > 0 means the house wins " +
                "(the mortgage rate is in the assumption table below).",
            )}
          </div>
          <div className="tbl-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("房价\\租金", "Price\\Rent")}</th>
                  {(sens.rents || []).map((r, ri) => (
                    <th key={ri}>{Math.round(r * 100)}%</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sens.grid.map((row, ri) => (
                  /* price_mult 会重复（每个租金档一行），所以 key 用行号 */
                  <tr key={ri}>
                    <td style={{ fontWeight: 600 }}>{Math.round(row.price_mult * 100)}%</td>
                    {(row.cells || []).map((c, i) => (
                      <td key={i} className={"num " + (c.final_diff >= 0 ? "pos" : "neg")}>
                        {money(c.final_diff)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="cap">
            {sens.all_same_sign
              ? t("结论稳健：整个网格符号一致。", "Robust: the whole grid has one sign.")
              : t(
                  "结论不稳健：" +
                    sens.sign_positive_count +
                    "/" +
                    sens.total +
                    " 个组合持房占优，结论会随假设翻转。",
                  "Not robust: " +
                    sens.sign_positive_count +
                    "/" +
                    sens.total +
                    " combinations favour the house; the conclusion flips with assumptions.",
                )}
            {t(
              " 差额区间 " + money(sens.min_diff) + " ~ " + money(sens.max_diff) + "。",
              " Range " + money(sens.min_diff) + " ~ " + money(sens.max_diff) + ".",
            )}
          </div>
        </>
      ) : null}

      {/* 假设清单 */}
      {arows.length ? (
        <>
          <div className="cap">
            {t(
              "假设清单（全部是占位值，未核验）：",
              "Assumptions behind these numbers (all placeholders, unverified):",
            )}
          </div>
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  <th>{t("假设 / 设定", "Assumption / setting")}</th>
                  <th>{t("取值", "Value")}</th>
                  <th>{t("是否计入", "Applied")}</th>
                </tr>
              </thead>
              <tbody>
                {arowList.map((it) => {
                  if (it.kind === "group") {
                    return (
                      <tr className="grp" key={it.id}>
                        <td colSpan={3}>
                          {it.group === "model"
                            ? t("模型设定", "Model settings")
                            : t("输入假设", "Input assumptions")}
                        </td>
                      </tr>
                    );
                  }
                  const r = it.row;
                  const label = i18n.lang === "zh" ? r.label_zh : r.label_en;
                  let v;
                  if (r.kind === "pct") v = pct(r.value);
                  else if (r.kind === "decimal") v = f2(r.value);
                  else if (r.kind === "text")
                    v = String((i18n.lang === "zh" ? r.value : r.value_en || r.value) || "");
                  else v = money(r.value);
                  const unit = i18n.lang === "zh" ? r.unit_zh || "" : r.unit_en || "";
                  return (
                    <tr className={r.applied ? null : "gap"} key={it.id}>
                      <td>{label}</td>
                      <td className="num">
                        {v}
                        {unit}
                      </td>
                      <td className="nt">
                        {r.applied
                          ? t("已计入", "yes")
                          : t("未计入 —— " + r.why_zh, "not applied — " + r.why_en)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      ) : null}

      {/* 家庭账本实盘对照 */}
      <HouseholdPropertyCompare t={t} />

      {/* 收尾提醒 */}
      <div className="cap">
        {t(
          "注意：以上全部基于未核验的占位假设。挂牌价 ≠ 成交价；" +
            "贷款额度、利率、税费须以银行预审与网签成交为准。",
          "Note: everything above uses unverified placeholder assumptions. " +
            "Asking prices are not transaction prices; loan terms and taxes must come " +
            "from bank pre-approval and registered contracts.",
        )}
      </div>
    </div>
  );
}

function HouseholdPropertyCompare({ t }) {
  const { households } = useHouseholds();
  const { householdId, select } = useHousehold();
  const activeId = householdId || (households[0] && households[0].id) || null;

  const fxQ = useApiQuery(() => api.getFxRates(), []);
  const assetsQ = useApiQuery(() => api.listAssets(activeId), [activeId], { enabled: !!activeId });
  const liabQ = useApiQuery(() => api.listLiabilities(activeId), [activeId], { enabled: !!activeId });

  const [mortRatePct, setMortRatePct] = React.useState(3.2);
  const [rentYieldPct, setRentYieldPct] = React.useState(1.8);
  const [portReturnPct, setPortReturnPct] = React.useState(5.5);
  const [years, setYears] = React.useState(10);

  if (!households.length) return null;

  const fxRates = { ...DEFAULT_CNY_FX, ...((fxQ.data && fxQ.data.rates) || {}) };
  const hh = households.find((h) => h.id === activeId) || households[0];
  const baseCcy = (hh && hh.base_currency) || "CNY";
  const baseRate = fxRates[baseCcy] || 1;
  const toBase = (amt, ccy) => amt * ((fxRates[String(ccy || baseCcy).toUpperCase()] || 1) / baseRate);

  const assets = (assetsQ.data && assetsQ.data.assets) || [];
  const liabs = (liabQ.data && liabQ.data.liabilities) || [];

  let propertyGross = 0;
  let liquidInvestable = 0;
  for (const a of assets) {
    if (!a || a.status === "closed" || !a.valuation) continue;
    const amt = api.amountToNumber(a.valuation.amount);
    if (amt == null || amt <= 0) continue;
    const ratio = Number(a.ownership_ratio != null ? a.ownership_ratio : 1);
    const valBase = toBase(amt * (Number.isFinite(ratio) ? ratio : 1), a.currency);
    if (String(a.asset_type).toLowerCase() === "property") propertyGross += valBase;
    else liquidInvestable += valBase;
  }

  let debtBalance = 0;
  for (const l of liabs) {
    if (!l || l.status === "closed") continue;
    const amt = api.amountToNumber(l.outstanding_principal);
    if (amt == null || amt <= 0) continue;
    const ratio = Number(l.ownership_ratio != null ? l.ownership_ratio : 1);
    debtBalance += toBase(amt * (Number.isFinite(ratio) ? ratio : 1), l.currency);
  }

  if (propertyGross <= 0 && debtBalance <= 0 && liquidInvestable <= 0) {
    return null;
  }

  const netPropertyEquity = Math.max(0, propertyGross - debtBalance);
  const carryDiff = (rentYieldPct - mortRatePct) / 100;
  const houseNetProj =
    propertyGross * Math.pow(1 + rentYieldPct / 100, years) -
    debtBalance * Math.pow(1 + mortRatePct / 100, years);
  const cashAltCapital = netPropertyEquity + liquidInvestable;
  const cashProj = cashAltCapital * Math.pow(1 + portReturnPct / 100, years);
  const spread = houseNetProj + liquidInvestable * Math.pow(1 + portReturnPct / 100, years) - cashProj;

  return (
    <div className="vf-form" style={{ marginTop: 18 }}>
      <div className="panel-head">
        <strong>
          {t("家庭账本实盘对照", "Live household balance-sheet comparison")}
        </strong>
        {households.length > 1 ? (
          <select value={activeId || ""} onChange={(e) => select(e.target.value)} style={{ maxWidth: 220 }}>
            {households.map((h) => (
              <option key={h.id} value={h.id}>
                {h.name} · {h.base_currency}
              </option>
            ))}
          </select>
        ) : (
          <span className="vf-muted">
            {hh.name} · {baseCcy}
          </span>
        )}
      </div>

      <div className="grid2" style={{ marginTop: 10 }}>
        <div className="sb-field">
          <label>{t("房贷年利率 (%)", "Mortgage rate (%)")}</label>
          <input
            type="number"
            step="0.1"
            min="0"
            max="15"
            value={mortRatePct}
            onChange={(e) => setMortRatePct(Number(e.target.value) || 0)}
          />
        </div>
        <div className="sb-field">
          <label>{t("房产净租售比 (%)", "Net rent yield (%)")}</label>
          <input
            type="number"
            step="0.1"
            min="-5"
            max="15"
            value={rentYieldPct}
            onChange={(e) => setRentYieldPct(Number(e.target.value) || 0)}
          />
        </div>
        <div className="sb-field">
          <label>{t("金融组合年化 (%)", "Financial portfolio return (%)")}</label>
          <input
            type="number"
            step="0.1"
            min="-10"
            max="25"
            value={portReturnPct}
            onChange={(e) => setPortReturnPct(Number(e.target.value) || 0)}
          />
        </div>
        <div className="sb-field">
          <label>{t("比较年限 (年)", "Horizon (years)")}</label>
          <input
            type="number"
            step="1"
            min="1"
            max="30"
            value={years}
            onChange={(e) => setYears(Math.max(1, Math.min(30, Number(e.target.value) || 10)))}
          />
        </div>
      </div>

      <div className="vf-summary" style={{ marginTop: 10 }}>
        <div className="item">
          <div className="l">{t("账本房产净权益", "Ledger property equity")}</div>
          <div className="r">
            {money(netPropertyEquity)} {baseCcy} ({money(propertyGross)} − {money(debtBalance)})
          </div>
        </div>
        <div className="item">
          <div className="l">{t("可投资金融资产", "Liquid & investable assets")}</div>
          <div className="r">
            {money(liquidInvestable)} {baseCcy}
          </div>
        </div>
        <div className="item">
          <div className="l">{t("实际利差（净租金 - 房贷）", "Net property carry")}</div>
          <div className={"r " + (carryDiff >= 0 ? "pos" : "neg")}>{pct(carryDiff)}</div>
        </div>
        <div className="item">
          <div className="l">{t(`${years} 年持有房产 vs 转配置组合差额`, `${years}y House vs Portfolio spread`)}</div>
          <div className={"r " + (spread >= 0 ? "pos" : "neg")}>
            {spread >= 0 ? "+" : ""}
            {money(spread)} {baseCcy}
          </div>
        </div>
      </div>
    </div>
  );
}

export default PropertyPanel;
