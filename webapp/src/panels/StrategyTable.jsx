/* 策略绩效对比表 —— 对应原实现 buildTable() + COLS
 * （src/vlab/web/index.html 第 757–823 行）。
 *
 * 与原实现一一对应的地方：
 *   · 列定义（COLS）逐条照搬：key / 中文表头 / 英文表头 / 取值函数 / 是否数字列
 *   · 点表头排序：同一列再点一次就反向；换一列则默认按数值降序，
 *     只有"策略"这一列默认升序（原实现：dir = k === "label" ? 1 : -1）
 *   · 点任意一行 = 把 focus 切到该策略（原实现：S.focus = s.key）
 *   · 核心策略：行加 core 样式，名字后面挂一个"核心/core"角标
 *   · 总收益 / 年化 按正负上色（sgn），最大回撤固定标 neg
 *
 * COLS 里 label 列的取值依赖当前语言（nm 会按 label / label_en 切换），
 * 所以 f 的第二个参数把 i18n.nm 传进来 —— COLS 本身仍是模块级常量。
 */
import React from "react";
import { useApp } from "../state.jsx";
import { CORE, SB_PRESETS, pct, money, sgn } from "../lib/format.js";

const COLS = [
  { k: "label", zh: "策略", en: "Strategy", f: (s, nm) => nm(s), num: false },
  { k: "total", zh: "总收益", en: "Total", f: (s) => pct(s.metrics.total), num: true },
  { k: "cagr", zh: "年化", en: "CAGR", f: (s) => pct(s.metrics.cagr), num: true },
  { k: "vol", zh: "波动", en: "Vol", f: (s) => pct(s.metrics.vol), num: true },
  { k: "sharpe", zh: "夏普", en: "Sharpe", f: (s) => s.metrics.sharpe.toFixed(2), num: true },
  { k: "sortino", zh: "索提诺", en: "Sortino", f: (s) => s.metrics.sortino.toFixed(2), num: true },
  { k: "maxdd", zh: "最大回撤", en: "Max DD", f: (s) => pct(s.metrics.maxdd), num: true },
  { k: "calmar", zh: "卡玛", en: "Calmar", f: (s) => s.metrics.calmar.toFixed(2), num: true },
  { k: "win_rate", zh: "日胜率", en: "Win rate", f: (s) => pct(s.metrics.win_rate), num: true },
  { k: "final_eq", zh: "期末净值", en: "Final", f: (s) => money(s.final_eq), num: true },
];

export function StrategyTable() {
  const { state, dispatch, i18n } = useApp();
  const { t, nm } = i18n;
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;
  if (!W) return null;

  const strategies = W.strategies || {};
  /* 当前排序列（取不到就退回第 3 列 = 年化，与原实现一致） */
  const col = COLS.find((c) => c.k === state.sortKey) || COLS[2];
  /* 排序取值规则与原实现逐字对应：label 排名字，final_eq 排期末净值，其余排 metrics */
  const valueOf = (s) =>
    col.k === "label" ? nm(s) : col.k === "final_eq" ? s.final_eq : s.metrics[col.k];
  const rows = Object.values(strategies)
    .slice()
    .sort((a, b) => {
      const va = valueOf(a);
      const vb = valueOf(b);
      if (typeof va === "string") return state.sortDir * va.localeCompare(vb);
      return state.sortDir * (va - vb);
    });

  /* 点表头：同一列反向，换列则数值列默认降序、名称列默认升序 */
  const onSort = (c) => {
    if (state.sortKey === c.k) {
      dispatch({ type: "setSort", key: c.k, dir: -state.sortDir });
    } else {
      dispatch({ type: "setSort", key: c.k, dir: c.k === "label" ? 1 : -1 });
    }
  };

  const presetKeyFor = (k) => {
    if (k === "steve") return "steve";
    if (k === "6040") return "60/40";
    if (k === "money") return "cash";
    return null;
  };

  const loadInSandbox = (e, k) => {
    e.stopPropagation();
    const pk = presetKeyFor(k);
    if (!pk || !SB_PRESETS[pk]) return;
    dispatch({ type: "setSb", patch: { weights: { ...SB_PRESETS[pk] }, win: state.win, result: null } });
    dispatch({ type: "setDashTab", tab: "sandbox" });
  };

  return (
    <div className="panel" id="table">
      <h2>
        {t("策略绩效对比", "Strategy comparison")}
        <span className="en">{t("点击表头排序 · 点击行切换焦点指标", "click header to sort · click row to focus")}</span>
      </h2>
      <p className="cap">
        {t(
          "含 5bp 佣金 + 3bp 滑点。核心策略高亮显示。",
          "Includes 5bp commission + 3bp slippage. Core strategies highlighted.",
        )}
      </p>

      <div className="tbl-wrap">
        <table className="dt">
          <thead>
            <tr>
              {COLS.map((c) => (
                <th
                  key={c.k}
                  className={c.k === state.sortKey ? "sorted" : ""}
                  onClick={() => onSort(c)}
                >
                  {t(c.zh, c.en)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => {
              const isFocused = s.key === state.focus;
              const pk = presetKeyFor(s.key);
              return (
                <tr
                  key={s.key}
                  className={(CORE.has(s.key) ? "core" : "") + (isFocused ? " focused" : "")}
                  onClick={() => dispatch({ type: "setFocus", focus: s.key })}
                >
                  {COLS.map((c) => {
                    /* 数字列加 num；总收益/年化 按正负上色；最大回撤固定 neg */
                    let cls = c.num ? "num" : "";
                    if (c.k === "cagr" || c.k === "total") cls += " " + sgn(s.metrics[c.k]);
                    if (c.k === "maxdd") cls += " neg";
                    return (
                      <td key={c.k} className={cls}>
                        {c.f(s, nm)}
                        {c.k === "label" && CORE.has(s.key) ? (
                          <span className="chip">{t("核心", "core")}</span>
                        ) : null}
                        {c.k === "label" && pk ? (
                          <button
                            type="button"
                            className="ghost tbl-inline-btn"
                            onClick={(e) => loadInSandbox(e, s.key)}
                            title={t("载入此策略权重到策略沙盒", "Load weights into sandbox")}
                          >
                            {t("入沙盒", "Sandbox")}
                          </button>
                        ) : null}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default StrategyTable;
