/* 自证面板 —— 对应原实现 buildSelfCheckPanel(D)
 * （src/vlab/web/index.html 第 1223 行起）。
 *
 * 这一节回答一个问题：**这些数字经得起参数选择吗？**
 * 以前整块留在报告 JSON 里（网格搜索的三行、样本内选中的参数、先知基线、
 * overfit gap、样本外退化；cash_check / fx_check 是引擎自己跑的两组对照回测），
 * README 把「参数网格搜索（含 overfit gap 与先知基线）」写成卖点，
 * 可打开站点的人一个数字都看不到。
 *
 * 这里把它们摆上页面。外键、正文都来自报告的现算值 ——
 * 面板不自己算任何指标，只负责渲染。
 *
 * 数据缺失就不渲染这一节（沿用原实现的判断：网格搜索、现金对照、
 * 汇率对照三样都没有就返回 null）。
 */
import React from "react";
import { useApp } from "../state.jsx";
import { num3, pct } from "../lib/format.js";

export function SelfCheckPanel() {
  const { state, i18n } = useApp();
  const { t, lang } = i18n;
  const D = state.data;
  const demo = (D && D.momentum_demo) || {};
  const rows = demo.rows || [];
  const cash = (D && D.cash_check) || {};
  const fx = (D && D.fx_check) || {};
  /* 原实现：三样都没有就不渲染这个面板 */
  if (!rows.length && !Object.keys(cash.windows || {}).length && !fx.off) return null;

  const zh = lang === "zh";

  /* 成本假设：页面上每一条曲线都扣了这些钱，不说等于没说 */
  const fee = D.fee_bps;
  const slip = D.slip_bps;
  const feeTxt = String(fee == null ? "—" : fee);
  const slipTxt = String(slip == null ? "—" : slip);

  /* 现算出来的结论句：面板只渲染，不重算 */
  const notes = [
    [demo.summary_zh, demo.summary_en],
    [demo.holdout_zh, demo.holdout_en],
  ];

  return (
    <div className="panel" id="selfcheck">
      <h2>
        {t("自证：这些数字经得起参数选择吗", "Self-check: do these numbers survive parameter choice?")}{" "}
        <span className="en">
          {t(
            "网格搜索、先知基线、现金与汇率对照",
            "grid search, oracle baseline, cash and FX cross-checks",
          )}
        </span>
      </h2>

      <div className="dt-cap">
        <span>
          {t("所有曲线都扣了佣金 ", "every curve is net of ")}
          <b>{feeTxt}</b>
          {t("bp + 滑点 ", "bp commission + ")}
          <b>{slipTxt}</b>
          {t("bp", "bp slippage")}
        </span>
        {demo.split_date ? (
          <span>
            {t("样本内结束日 ", "in-sample ends ")}
            <b>{demo.split_date}</b>
          </span>
        ) : null}
      </div>

      {/* ---- 参数网格 ---- */}
      {rows.length ? (
        <div className="tbl-wrap">
          <table className="dt">
            <thead>
              <tr>
                <th>{t("参数", "Parameters")}</th>
                <th>{t("样本内夏普", "In-sample Sharpe")}</th>
                <th>{t("样本外夏普", "Out-of-sample Sharpe")}</th>
                <th>{t("样本外年化", "Out-of-sample CAGR")}</th>
                <th>{t("样本外最大回撤", "Out-of-sample max DD")}</th>
                <th>{t("角色", "Role")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const roles = r.roles || [];
                const badge = [];
                if (roles.indexOf("selected") >= 0) {
                  badge.push(t("样本内选中", "in-sample pick"));
                }
                if (roles.indexOf("oracle") >= 0) {
                  badge.push(t("先知基线", "oracle baseline"));
                }
                const params = Object.keys(r.params || {})
                  .map((k) => k + "=" + r.params[k])
                  .join(", ");
                return (
                  <tr className={roles.length ? "hl" : ""} key={i}>
                    <td className="label">{params}</td>
                    <td className="n">{num3(r.is_metric)}</td>
                    <td className="n">{num3(r.oos_metric)}</td>
                    <td className="n">{pct(r.oos_cagr)}</td>
                    <td className="n">{pct(r.oos_maxdd)}</td>
                    <td className="role">{badge.join(" / ")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}

      {rows.length
        ? notes.map((pair, i) => {
            const s = zh ? pair[0] : pair[1];
            if (!s) return null;
            /* 原实现是 textContent（纯文本，不含标记） */
            return (
              <div className="note" key={i}>
                {s}
              </div>
            );
          })
        : null}

      {/* ---- 引擎自己的两组对照回测 ---- */}
      {cash.note_zh ? (
        <div className="note">
          <b>{t("现金计息对照：", "Cash interest cross-check:")}</b>
          {zh ? cash.note_zh : cash.note_en || cash.note_zh}
        </div>
      ) : null}
      {fx.note_zh ? (
        <div className="note">
          <b>{t("汇率换算对照：", "FX conversion cross-check:")}</b>
          {zh ? fx.note_zh : fx.note_en || fx.note_zh}
        </div>
      ) : null}
    </div>
  );
}

export default SelfCheckPanel;
