/* 数据来源与覆盖面板 —— 对应原实现 buildDataPanel(D)
 * （src/vlab/web/index.html 第 933 行起）。
 *
 * 为什么单独有这一节
 * ----------------
 * 面板以前**只给结论，不给数据来源**：陌生人看到的是一屏年化/回撤，
 * 却看不到这些结论站在什么样的数据上 —— 每个标的**真正能用**的起点
 * 是哪天、哪一段被裁掉了、汇率来自哪个源、缓存有没有缺口。
 * 报告里一直有这些事实（universe_table / fx / missing_assets），
 * 这一节把它们摆出来。
 *
 * EN 模式下一律不许露中文（browser_check.js 有守卫），
 * 所以每条备注都按语言取对应的那一份。
 *
 * 数据缺失就不渲染这一节（沿用原实现：universe_table 为空时返回 null）。
 */
import React from "react";
import { useApp } from "../state.jsx";

export function DataPanel() {
  const { state, i18n } = useApp();
  const { t, lang } = i18n;
  const D = state.data;
  const rows = (D && D.universe_table) || [];
  /* 原实现：没有 universe_table 就不渲染这个面板 */
  if (!rows.length) return null;

  const zh = lang === "zh";

  /* 摘要行：多少个标的、数据到哪天、汇率来自哪 —— 三件读者最该先知道的事 */
  const usableFirst = rows.map((r) => r.usable_first).filter(Boolean).sort();
  const usableLast = rows.map((r) => r.usable_last).filter(Boolean).sort();
  const fx = (D && D.fx) || {};
  const fxLabel =
    fx.source === "ecb"
      ? t("ECB 参考汇率（frankfurter）", "ECB reference rates (frankfurter)")
      : fx.source === "yahoo"
        ? "Yahoo CNY=X"
        : t("来源未记录", "source not recorded");

  /* 缓存缺口：这是最要紧的一条 —— 缺一个标的，它的权重就变成现金，
     数字会和完整资产池不同，而且没有任何地方会报错。 */
  const miss = (D && D.missing_assets) || [];

  return (
    <div className="panel" id="data">
      <h2>
        {t("数据来源与覆盖", "Data provenance & coverage")}
        <span className="en">{t("回测结论依赖的底层行情起点与来源", "what the numbers are built on")}</span>
      </h2>

      <div className="dt-cap">
        <span>
          <b>{rows.length}</b>
          {t(" 个标的", " assets")}
        </span>
        <span>
          {t("引擎真正可用的起点 ", "first usable day ")}
          <b>{usableFirst[0] || "—"}</b>
        </span>
        <span>
          {t("数据到 ", "data through ")}
          <b>{usableLast[usableLast.length - 1] || "—"}</b>
        </span>
        <span>
          {t("美元资产按 ", "USD assets converted at ")}
          <b>{fxLabel}</b>
          {t(" 折算成人民币", "")}
        </span>
      </div>

      {miss.length ? (
        <div className="note">
          <b>{t("缓存有缺口：", "The cache has gaps:")}</b>
          {t(
            "%d 个标的没有可用行情，它们的目标权重会变成现金 —— 这份数字和完整资产池不同。",
            "%d assets have no usable quotes; their target weight turns into cash, "
              + "so these numbers differ from the full universe.",
          ).replace("%d", String(miss.length))}{" "}
          {miss
            .map((x) =>
              zh
                ? x.name + "（" + (x.reason_zh || x.reason) + "）"
                : (x.name_en || x.name) + " (" + (x.reason_en || x.reason) + ")",
            )
            .join("; ")}
        </div>
      ) : null}

      <div className="tbl-wrap">
        <table className="dt">
          <thead>
            <tr>
              <th>{t("标的", "Asset")}</th>
              <th>{t("类别", "Class")}</th>
              <th>{t("可用起点", "Usable from")}</th>
              <th>{t("可用终点", "Usable to")}</th>
              <th>{t("交易日", "Trading days")}</th>
              <th>{t("裁掉", "Dropped")}</th>
              <th>{t("做过什么手脚", "What was done to it")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const name = zh ? r.name || r.code : r.name_en || r.code;
              const cls = zh ? r.class_zh || r.class : r.class_en || r.class;
              /* 备注是报告自带的整段话，中英各一份；缺英文时回退中文 */
              const notes = zh ? r.notes || [] : r.notes_en || [];
              /* 中文用全角分号分隔、英文用分号 —— 原实现就是这个分隔符 */
              const noteText = notes.join(zh ? "；" : "; ") || "—";
              return (
                <tr className={r.missing ? "gap" : ""} key={r.code || i}>
                  <td className="code">{name + " " + r.code}</td>
                  <td>{cls}</td>
                  <td>{r.usable_first || "—"}</td>
                  <td>{r.usable_last || "—"}</td>
                  <td>{r.usable_n == null ? "—" : String(r.usable_n)}</td>
                  <td>{r.dropped ? String(r.dropped) : "0"}</td>
                  <td className="nt">{noteText}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <p className="cap">
        {t(
          "「可用起点」是引擎真正有价的第一天 —— 早于它的那段要么没上市、要么被裁掉了，"
            + "两种情况都不会被当成没有历史而悄悄填上。",
          "'Usable from' is the first day the engine actually has a price for. "
            + "Anything earlier either did not exist yet or was cut; neither is "
            + "quietly back-filled as if it had been there.",
        )}
      </p>
    </div>
  );
}

export default DataPanel;
