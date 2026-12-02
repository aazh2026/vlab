/* 方法论与已知局限面板 —— 用带语义文字的徽标替代纯色圆点 */
import React from "react";
import { useApp } from "../state.jsx";

export function MethodPanel() {
  const { state, i18n } = useApp();
  const { t, lang } = i18n;
  const D = state.data;
  if (!D) return null;

  const zh = lang === "zh";

  const statusMeta = {
    pass: { zh: "✓ 通过", en: "✓ PASS" },
    fail: { zh: "× 风险", en: "× FAIL" },
    warn: { zh: "! 留意", en: "! NOTE" },
  };

  return (
    <div className="panel">
      <h2>
        {t("方法论与已知局限", "Methodology & known limitations")}{" "}
        <span className="en">what this backtest does and does not prove</span>
      </h2>

      {(D.methodology || []).map((m, i) => {
        const st = m.status === "pass" || m.status === "fail" ? m.status : "warn";
        const badge = statusMeta[st];
        return (
          <div className="meth" key={i}>
            <span className={"meth-badge " + st}>{t(badge.zh, badge.en)}</span>
            <div className="m">
              <div className="t">{t(m.title_zh, m.title_en)}</div>
              <div className="d">
                {t(m.detail_zh, m.detail_en)}
                {zh && m.detail_en ? <span className="en">{m.detail_en}</span> : null}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default MethodPanel;
