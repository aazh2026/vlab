/* 方法论与已知局限面板 —— 对应原实现 buildMethodPanel(D)
 * （src/vlab/web/index.html 第 904 行起）。
 *
 * 每条方法论是一个 <div class="meth">：左边一个状态圆点
 * （st + pass/fail/warn），右边是标题与说明（.m > .t + .d）。
 * scripts/browser_check.js 数 .meth 的个数，所以这个 class 不能改。
 *
 * 条目全部来自报告（D.methodology），面板**不自己写死任何一条** ——
 * 报告里算出来的切分日、夏普对数字段都要原样露出来。
 *
 * 与原实现的一处差异：英文孪生句只在中文模式下补（见 BugsPanel.jsx 的说明）。
 */
import React from "react";
import { useApp } from "../state.jsx";

export function MethodPanel() {
  const { state, i18n } = useApp();
  const { t, lang } = i18n;
  const D = state.data;
  if (!D) return null;

  const zh = lang === "zh";

  return (
    <div className="panel">
      <h2>
        {t("方法论与已知局限", "Methodology & known limitations")}{" "}
        <span className="en">what this backtest does and does not prove</span>
      </h2>

      {(D.methodology || []).map((m, i) => (
        <div className="meth" key={i}>
          <span className={"st " + (m.status || "warn")} />
          <div className="m">
            <div className="t">{t(m.title_zh, m.title_en)}</div>
            <div className="d">
              {t(m.detail_zh, m.detail_en)}
              {zh && m.detail_en ? <span className="en">{m.detail_en}</span> : null}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

export default MethodPanel;
