/* 数据中心 —— 行情数据、快照历史、备份导出。
 *
 * 这个视图管的是"喂给回测与账本的数据本身"：
 *   · 行情缓存到哪天了、每个标的存了多少行（market-data/status）
 *   · 一键让后端去刷新（market-data/refresh，注意它是**异步发起**的）
 *   · 财富快照的历史（wealth/history）
 *   · 导出备份文件（backup/export）
 *
 * 失败时怎么表现
 * --------------
 * 这三个端点很可能还没实现（501）：那就明说"这个功能还没上线"，
 * 别的表格照常显示 —— 一个端点挂掉不能把整个数据中心拖黑。
 */
import React, { useState } from "react";
import { useApp } from "../state.jsx";
import { money } from "../lib/format.js";
import * as api from "../api/client.js";
import {
  useApiMutation,
  useApiQuery,
  useHousehold,
  useHouseholds,
  errorText,
} from "../api/useApi.js";

/* 快照表格里要显示的字段（后端快照对象的键名）。 */
const SNAP_FIELDS = [
  ["as_of", "as of", "估值日"],
  ["net_worth", "net worth", "净资产"],
  ["total_assets", "total assets", "总资产"],
  ["total_liabilities", "total liabilities", "总负债"],
  ["data_revision", "data revision", "数据版本"],
  ["calculation_version", "calc version", "计算版本"],
  ["created_at", "created at", "创建时间"],
];

export function DataCenterView() {
  const { i18n } = useApp();
  const { t } = i18n;
  const { households } = useHouseholds();
  const { householdId, select } = useHousehold();

  const [codesText, setCodesText] = useState("");
  const [note, setNote] = useState(null);
  const [tick, setTick] = useState(0);

  const md = useApiQuery(() => api.getMarketDataStatus(), [tick]);
  const hist = useApiQuery(
    () => api.getWealthHistory(householdId),
    [householdId, tick],
    { enabled: !!householdId }
  );

  const refreshM = useApiMutation(async (codes) => api.refreshMarketData(codes));
  const snapM = useApiMutation(async (payload) => api.createSnapshot(payload));
  const backupM = useApiMutation(async (id) => api.exportBackup(id));

  const rows = (md.data && md.data.rows) || [];

  /* 金额 → 文本；没有就是"没有数据"，不写 0。 */
  const amountText = (v) => {
    const n = api.amountToNumber(v);
    if (n == null) return t("没有数据", "no data");
    return money(n);
  };

  /* 用户填了代码就用填的；留空 = 状态表里的全部（后端要求 codes 非空）。 */
  const resolveCodes = () => {
    const typed = codesText
      .split(/[,\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (typed.length) return typed;
    return rows.map((r) => r && r.code).filter(Boolean);
  };

  const runRefresh = async (codes) => {
    setNote(null);
    /* 后端要求 codes 是非空数组（空数组直接 400）→ 留空时用状态表里的全部代码 */
    const list = (codes || []).filter(Boolean);
    if (!list.length) {
      setNote({
        kind: "err",
        text: t(
          "没有可刷新的代码：先在上面填几个代码，或等行情数据落盘后再来。",
          "No codes to refresh: type a few codes above, or wait until some market data lands."
        ),
      });
      return;
    }
    const res = await refreshM.run(list);
    if (!res) return;
    setNote({
      kind: "ok",
      text: res.started
        ? t(
            `已发起刷新：${(res.codes || []).length ? (res.codes || []).join(", ") : "全部标的"}。刷新是后台异步的，过一会儿再点「重新读取状态」。`,
            `Refresh started for ${(res.codes || []).length ? (res.codes || []).join(", ") : "all symbols"}. It runs in the background — re-read the status in a moment.`
          )
        : t(
            "后端没有开始刷新（可能没有可刷新的标的）。",
            "The backend did not start a refresh (there may be nothing to refresh)."
          ),
    });
    setTick((n) => n + 1);
  };

  const runSnapshot = async () => {
    setNote(null);
    const res = await snapM.run({
      household_id: householdId,
      as_of: new Date().toISOString().slice(0, 10),
    });
    if (!res) return;
    setNote({ kind: "ok", text: t("快照已生成。", "Snapshot created.") });
    setTick((n) => n + 1);
  };

  const runBackup = async () => {
    setNote(null);
    const res = await backupM.run(householdId);
    if (!res) return;
    try {
      const url = URL.createObjectURL(res.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename || "vlab-backup.json";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      /* 立刻 revoke 会让部分浏览器下载失败，延后一拍 */
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      setNote({
        kind: "ok",
        text: t(
          `备份已开始下载（${res.filename || "vlab-backup.json"}）。`,
          `Backup download started (${res.filename || "vlab-backup.json"}).`
        ),
      });
    } catch (e) {
      setNote({
        kind: "err",
        text: t(
          "备份文件拿到了，但浏览器没能开始下载。",
          "The backup was fetched but the browser could not start the download."
        ),
      });
    }
  };

  return (
    <div className="wrap vf-datacenter">
      {/* ---------- 行情数据 ---------- */}
      <section className="panel">
        <h2>
          {t("行情数据", "Market data")}
          <span className="en">
            {t("缓存到哪天了？每个标的存了多少行？", "How fresh, and how many rows?")}
          </span>
        </h2>

        {md.loading ? (
          <div className="loading">{t("正在读取…", "Loading…")}</div>
        ) : md.error ? (
          <div className="sb-msg err">
            {errorText(md.error, t)}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={md.reload}>
                {t("重试", "Retry")}
              </button>
            </div>
          </div>
        ) : rows.length === 0 ? (
          <div className="empty">
            {t(
              "后端没有返回任何行情标的 —— 可能行情还没拉下来。",
              "The backend returned no market symbols — the cache may be empty."
            )}
          </div>
        ) : (
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  <th>{t("代码", "Code")}</th>
                  <th>{t("名称", "Name")}</th>
                  <th>{t("最后日期", "Last date")}</th>
                  <th>{t("行数", "Rows")}</th>
                  <th>{t("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={(r && r.code) || i}>
                    <td className="code">{(r && r.code) || "—"}</td>
                    <td>{(r && r.name) || "—"}</td>
                    <td>
                      {(r && r.last_date) || (
                        <span className="vf-muted">
                          {t("没有数据", "no data")}
                        </span>
                      )}
                    </td>
                    <td className="num">
                      {r && r.rows != null ? String(r.rows) : t("没有数据", "no data")}
                    </td>
                    <td>
                      <button
                        className="btn ghost"
                        disabled={refreshM.loading}
                        onClick={() => runRefresh([r.code])}
                      >
                        {t("刷新", "Refresh")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {note && (
          <div className={"sb-msg " + (note.kind === "err" ? "err" : "ok")}>{note.text}</div>
        )}
        {refreshM.error && <div className="sb-msg err">{errorText(refreshM.error, t)}</div>}

        <div className="vf-toolbar">
          <div className="sb-field">
            <label>
              {t(
                "要刷新的代码（逗号分隔；留空=状态表里的全部）",
                "Codes to refresh (comma separated; empty = everything in the table)"
              )}
            </label>
            <input
              type="text"
              value={codesText}
              onChange={(e) => setCodesText(e.target.value)}
              placeholder="sh510300,usXLF.OQ"
            />
          </div>
          <div className="sb-actions vf-toolbar-actions">
            <button
              className="btn"
              disabled={refreshM.loading}
              onClick={() => runRefresh(resolveCodes())}
            >
              {refreshM.loading ? t("发起中…", "Starting…") : t("刷新行情", "Refresh market data")}
            </button>
            <button className="btn ghost" onClick={() => setTick((n) => n + 1)}>
              {t("重新读取状态", "Re-read status")}
            </button>
          </div>
        </div>
      </section>

      {/* ---------- 快照历史 ---------- */}
      <section className="panel">
        <h2>
          {t("快照历史", "Snapshot history")}
          <span className="en">{t("每一次算账都留痕", "Every calculation leaves a trace")}</span>
        </h2>

        <div className="vf-toolbar">
          <div className="sb-field">
            <label>{t("家庭", "Household")}</label>
            <select
              value={householdId || ""}
              onChange={(e) => select(e.target.value)}
              disabled={households.length === 0}
            >
              {households.length === 0 ? (
                <option value="">{t("还没有家庭", "no household yet")}</option>
              ) : null}
              {households.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.name} · {h.base_currency}
                </option>
              ))}
            </select>
          </div>
          <div className="sb-actions vf-toolbar-actions">
            <button
              className="btn ghost"
              disabled={!householdId || snapM.loading}
              onClick={runSnapshot}
            >
              {snapM.loading ? t("生成中…", "Working…") : t("生成今天的快照", "Snapshot today")}
            </button>
          </div>
        </div>

        {snapM.error && <div className="sb-msg err">{errorText(snapM.error, t)}</div>}

        {!householdId ? (
          <div className="empty">
            {t("先选一个家庭（或去账本建一个）。", "Pick a household first (or create one in the Ledger).")}
          </div>
        ) : hist.loading ? (
          <div className="loading">{t("正在读取…", "Loading…")}</div>
        ) : hist.error ? (
          <div className="sb-msg err">
            {errorText(hist.error, t)}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={hist.reload}>
                {t("重试", "Retry")}
              </button>
            </div>
          </div>
        ) : (hist.data && hist.data.snapshots && hist.data.snapshots.length) ? (
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  {SNAP_FIELDS.map((f) => (
                    <th key={f[0]}>{t(f[2], f[1])}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {hist.data.snapshots.map((s, i) => (
                  <tr key={(s && s.id) || i}>
                    {SNAP_FIELDS.map((f) => {
                      const v = s ? s[f[0]] : null;
                      if (f[0] === "net_worth" || f[0] === "total_assets" || f[0] === "total_liabilities") {
                        return (
                          <td key={f[0]} className="num">
                            {amountText(v)}
                          </td>
                        );
                      }
                      return (
                        <td key={f[0]}>
                          {v == null || v === "" ? (
                            <span className="vf-muted">{t("没有数据", "no data")}</span>
                          ) : (
                            String(v)
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty">
            {t(
              "这个家庭还没有快照。点「生成今天的快照」或去账本登记资产。",
              "This household has no snapshots yet. Press “Snapshot today” or add assets in the Ledger."
            )}
          </div>
        )}
      </section>

      {/* ---------- 备份导出 ---------- */}
      <section className="panel">
        <h2>
          {t("备份", "Backup")}
          <span className="en">{t("把账本导出成文件", "Export the ledger to a file")}</span>
        </h2>
        <p className="cap">
          {t(
            "导出会下载一个文件（后端决定格式，通常是 JSON）。导出的是后端的数据，不含浏览器里的界面偏好。",
            "The export downloads a file (the backend decides the format, usually JSON). It contains backend data, not browser-side UI preferences."
          )}
        </p>
        {backupM.error && <div className="sb-msg err">{errorText(backupM.error, t)}</div>}
        <div className="sb-actions">
          <button
            className="btn"
            disabled={!householdId || backupM.loading}
            onClick={runBackup}
          >
            {backupM.loading ? t("导出中…", "Exporting…") : t("导出备份", "Export backup")}
          </button>
        </div>
        {!householdId && (
          <div className="empty">
            {t("先选一个家庭再导出。", "Pick a household before exporting.")}
          </div>
        )}
      </section>
    </div>
  );
}

export default DataCenterView;
