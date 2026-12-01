/* 已修复的引擎缺陷面板 —— 对应原实现 buildBugsPanel(D)
 * （src/vlab/web/index.html 第 882 行起）。
 *
 * 结构照抄原实现：标题 + 一句说明 + grid3 三列卡片，
 * 每张卡片是 <div class="bug"><div class="t">…</div><div class="d">…</div></div>。
 *
 * 一处与原实现不同的地方（有意为之）
 * --------------------------------
 * 原实现无条件把英文孪生句再挂一遍：
 *     <div class='d'>正文<span class='en'>impact_en</span></div>
 * 正文在 EN 模式下已经是英文，于是英文模式下同一句话显示两遍。
 * 这里改成：中文模式下补英文孪生句（ZH 模式 DOM 与原实现一致），
 * 英文模式下不再重复。
 */
import React from "react";
import { useApp } from "../state.jsx";

export function BugsPanel() {
  const { state, i18n } = useApp();
  const { t, lang } = i18n;
  const D = state.data;
  if (!D) return null;

  const zh = lang === "zh";

  return (
    <div className="panel">
      <h2>
        {t("已修复的引擎缺陷", "Engine bugs fixed")}{" "}
        <span className="en">each one is pinned by a regression test</span>
      </h2>
      <p className="cap">
        {t(
          "开发过程中出现过三个足以让结论完全反转的缺陷。每一个现在都有专门的回归测试。",
          "Three bugs that each inverted the conclusions. Each now has a dedicated regression test.",
        )}
      </p>

      <div className="grid3">
        {(D.bugs_fixed || []).map((b, i) => (
          <div className="bug" key={i}>
            {/* ✓ 与标题之间原来没有空格，靠 CSS 的 margin-right 撑开 */}
            <div className="t">
              <span className="ok">✓</span>
              {t(b.title_zh, b.title_en)}
            </div>
            <div className="d">
              {t(b.impact_zh, b.impact_en)}
              {zh && b.impact_en ? <span className="en">{b.impact_en}</span> : null}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default BugsPanel;
