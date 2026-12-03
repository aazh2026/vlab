/* 当前建议配置面板 —— 对应原实现 buildAllocationPanel(D)
 * （src/vlab/web/index.html 第 826 行起）。
 *
 * 原实现是命令式的：el() 建节点、innerHTML 拼字符串。
 * 这里改成声明式：DOM 结构照抄，innerHTML 里的 <b> / <small> 变成 JSX 标签；
 * 文本节点交给 React 自动转义（原实现那一堆 escapeHtml 不再需要，
 * 也不会再出现"忘了转义"的漏洞）。
 *
 * 口径注意
 * --------
 * 权重百分比一律走 format.js 的 pctR（入参是"已经是百分数"的值），
 * 原实现也是 pctR(a.weight * 100)，不要改成 pct（那是小数的口径）。
 */
import React from "react";
import { useApp } from "../state.jsx";
import { pctR } from "../lib/format.js";

export function AllocationPanel() {
  const { state, i18n } = useApp();
  const { t, lang } = i18n;
  const D = state.data;
  /* 报告没加载出来时整个面板不渲染（原实现由 render() 提前 return 兜住） */
  if (!D) return null;

  const zh = lang === "zh";

  return (
    <div className="panel">
      <h2>
        {t("当前建议配置", "Current allocation")}
        <span className="en">{t("正在评估的静态基准权重", "the allocation being evaluated")}</span>
      </h2>
      <p className="cap">
        {t(
          "这是被回测的那一组权重（Steve 配置，静态）。",
          "This is the allocation under test.",
        )}
      </p>

      <div className="grid2">
        {/* 左栏：权重明细（名称 + 分层·代码 + 权重条） */}
        <div>
          <h2>{t("权重明细", "Weights")}</h2>
          {(D.allocation || []).map((a, i) => (
            <div className="item" key={a.code || i}>
              <div className="l">
                {i18n.assetName(a)}{" "}
                <small>
                  {zh ? a.layer : a.layer_en || a.layer} · {a.code}
                </small>
                {/* 原实现把进度条挂在 .l 里（不是 .item 里），这里保持一致 */}
                <div className="bar">
                  <i
                    style={{
                      width: a.weight * 100 * 4 + "%",
                      background:
                        a.weight >= 0.2
                          ? "var(--acc)"
                          : a.weight >= 0.1
                            ? "var(--up)"
                            : "var(--tx3)",
                    }}
                  />
                </div>
              </div>
              <div className="r">
                <b>{pctR(a.weight * 100)}</b>
              </div>
            </div>
          ))}
        </div>

        {/* 右栏：黄金分档择时规则（价格上限 → 对应权重） */}
        <div>
          <h2>{t("黄金分档择时规则", "Gold banding rule")}</h2>
          {(D.gold_bands || []).map((b, i) => (
            <div className="item" key={i}>
              <div className="l">
                {t("金价 ≤ ", "Gold ≤ ")}${b.max_price.toLocaleString()}
              </div>
              <div className="r">
                <b>{pctR(b.weight * 100)}</b> {t("黄金", "gold")}
              </div>
            </div>
          ))}
          <div className="note">
            <b>{t("说明：", "Note:")}</b>
            {t(
              "金价越低黄金仓位越高，超过 $4,000 清零。回测显示该层仅小幅提升年化（约 +0.3pp），回撤改善有限。",
              "Lower gold price → higher weight; above $4,000 the sleeve is zeroed. "
                + "Backtests show only ~+0.3pp CAGR with limited drawdown benefit.",
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default AllocationPanel;
