/* 数据中心 —— 静态行情包状态与缓存重载、快照历史、备份导出与恢复 */
import React, { useState } from "react";
import { useApp } from "../state.jsx";
import { money } from "../lib/format.js";
import { ChartFrame } from "../lib/charts.jsx";
import { AuthGatePanel } from "../components/AuthGatePanel.jsx";
import * as api from "../api/client.js";
import {
  useApiMutation,
  useApiQuery,
  useHousehold,
  useHouseholds,
  errorText,
} from "../api/useApi.js";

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
  const { households, reload: reloadHh } = useHouseholds();
  const { householdId, select } = useHousehold();

  const [codesText, setCodesText] = useState("");
  const [note, setNote] = useState(null);
  const [tick, setTick] = useState(0);
  const [restoreMode, setRestoreMode] = useState("merge");
  const [restoreFile, setRestoreFile] = useState(null);
  const [restoreNote, setRestoreNote] = useState(null);

  const md = useApiQuery(() => api.getMarketDataStatus(), [tick]);
  const hist = useApiQuery(
    () => api.getWealthHistory(householdId),
    [householdId, tick],
    { enabled: !!householdId },
  );

  const refreshM = useApiMutation(async (codes) => api.refreshMarketData(codes));
  const snapM = useApiMutation(async (hhId, dt) => api.createSnapshot(hhId, dt));
  const delSnapM = useApiMutation(async (id) => api.deleteSnapshot(id));
  const backupM = useApiMutation(async (id) => api.exportBackup(id));
  const restoreM = useApiMutation(async ({ payload, mode }) => api.restoreBackup(payload, mode));

  const rows = (md.data && md.data.rows) || [];
  const bundleGeneratedAt = md.data && md.data.bundle_generated_at;

  const amountText = (v) => {
    const n = api.amountToNumber(v);
    if (n == null) return t("没有数据", "no data");
    return money(n);
  };

  const resolveCodes = () => {
    const typed = codesText
      .split(/[,\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (typed.length) return typed;
    return rows.map((r) => r && r.code).filter(Boolean);
  };

  const runReloadCache = async (codes) => {
    setNote(null);
    const list = (codes || []).filter(Boolean);
    if (!list.length) {
      setNote({
        kind: "err",
        text: t("没有可校验的标的代码。", "No symbols available to reload."),
      });
      return;
    }
    const res = await refreshM.run(list);
    if (!res) return;
    setNote({
      kind: "ok",
      text: res.cache_reloaded
        ? t(
            `已从本地静态行情包重载 ${(res.reloaded || []).length} 个标的缓存。Node 服务运行在离线快照模式，拉取最新上游日线请运行 Python 管线。`,
            `Reloaded ${(res.reloaded || []).length} symbol(s) from the bundled market snapshot. Live upstream fetches require running the Python data pipeline.`,
          )
        : t("本地缓存未变动。", "No market cache reload occurred."),
    });
    setTick((n) => n + 1);
  };

  const runSnapshot = async () => {
    setNote(null);
    const res = await snapM.run(householdId, new Date().toISOString().slice(0, 10));
    if (!res) return;
    setNote({ kind: "ok", text: t("快照已生成。", "Snapshot created.") });
    setTick((n) => n + 1);
  };

  const onDeleteSnapshot = async (s) => {
    const res = await delSnapM.run(s.id);
    if (!res) return;
    setNote({ kind: "ok", text: t(`快照 ${s.as_of} 已删除。`, `Deleted snapshot ${s.as_of}.`) });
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
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      setNote({
        kind: "ok",
        text: t(
          `备份已开始下载（${res.filename || "vlab-backup.json"}）。`,
          `Backup download started (${res.filename || "vlab-backup.json"}).`,
        ),
      });
    } catch (e) {
      setNote({
        kind: "err",
        text: t(
          "备份文件拿到了，但浏览器没能开始下载。",
          "The backup was fetched but the browser could not start the download.",
        ),
      });
    }
  };

  const runRestore = async () => {
    setRestoreNote(null);
    if (!restoreFile) {
      setRestoreNote({
        kind: "err",
        text: t("请先选择一个备份 JSON 文件。", "Please pick a backup JSON file first."),
      });
      return;
    }
    try {
      const text = await restoreFile.text();
      const parsed = JSON.parse(text);
      const res = await restoreM.run({ payload: parsed, mode: restoreMode });
      if (!res) return;
      const r = res.restored || {};
      reloadHh();
      setTick((n) => n + 1);
      setRestoreNote({
        kind: "ok",
        text: t(
          `恢复成功（${restoreMode === "replace" ? "覆盖" : "合并"}）：家庭 ${r.households || 0}、资产 ${r.assets || 0}、快照 ${r.wealth_snapshots || 0}。`,
          `Restore succeeded (${restoreMode}): ${r.households || 0} households, ${r.assets || 0} assets, ${r.wealth_snapshots || 0} snapshots.`,
        ),
      });
    } catch (e) {
      setRestoreNote({
        kind: "err",
        text: t("备份文件解析失败，请确认是有效的 vlab JSON 备份。", "Could not parse backup JSON file."),
      });
    }
  };

  return (
    <div className="vf-datacenter">
      <AuthGatePanel onUnlocked={() => setTick((n) => n + 1)} />

      {/* ---------- 行情数据（静态随包口径） ---------- */}
      <section className="panel">
        <h2>
          {t("行情数据包状态", "Market bundle status")}
          <span className="en">
            {t("本地静态随包行情（零外部依赖）", "Bundled static market series (offline reproducible)")}
          </span>
        </h2>
        <p className="cap">
          {t(
            `当前为离线静态行情包模式${bundleGeneratedAt ? `（生成于 ${bundleGeneratedAt}）` : ""}。节点服务支持校验并重载本地缓存；如需抓取引进最新实时行情，请运行 Python 更新管线。`,
            `Serving bundled offline market series${bundleGeneratedAt ? ` (built ${bundleGeneratedAt})` : ""}. Reload refreshes local cache; fetching new upstream quotes requires running the Python pipeline.`,
          )}
        </p>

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
              "后端没有返回任何行情标的 —— 本地静态行情包可能未构建。",
              "The backend returned no market symbols — the static bundle may be empty.",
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
                        <span className="vf-muted">{t("没有数据", "no data")}</span>
                      )}
                    </td>
                    <td className="num">
                      {r && r.rows != null ? String(r.rows) : t("没有数据", "no data")}
                    </td>
                    <td>
                      <button
                        className="btn ghost"
                        disabled={refreshM.loading}
                        onClick={() => runReloadCache([r.code])}
                      >
                        {t("校验", "Verify")}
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
                "要校验的代码（逗号分隔；留空=全部）",
                "Symbols to reload from bundle (comma separated; empty = all)",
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
              onClick={() => runReloadCache(resolveCodes())}
            >
              {refreshM.loading ? t("重载中…", "Reloading…") : t("重载本地缓存", "Reload bundle cache")}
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

        {(snapM.error || delSnapM.error) && (
          <div className="sb-msg err">{errorText(snapM.error || delSnapM.error, t)}</div>
        )}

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
        ) : hist.data && hist.data.snapshots && hist.data.snapshots.length ? (
          <>
            {(() => {
              const sorted = [...hist.data.snapshots].sort((a, b) =>
                String(a.as_of || "").localeCompare(String(b.as_of || "")),
              );
              if (sorted.length < 2) return null;
              const nw = sorted.map((s) => api.amountToNumber(s.net_worth) ?? 0);
              const ta = sorted.map((s) => api.amountToNumber(s.total_assets) ?? 0);
              const dates = sorted.map((s) => String(s.as_of || "").slice(0, 10));
              const xs = dates.map((_, i) => i);
              return (
                <div className="vf-chart-box">
                  <div className="cap" style={{ marginBottom: 8 }}>
                    {t("净资产与总资产走势", "Net worth & total assets trend")}
                  </div>
                  <ChartFrame
                    height={210}
                    xs={xs}
                    ys={nw.concat(ta)}
                    yFmt={(v) =>
                      Math.abs(v) >= 1e4
                        ? (v / 1e4).toFixed(0) + (i18n.lang === "zh" ? "万" : "w")
                        : String(Math.round(v))
                    }
                    xLabels={dates}
                    renderTooltip={(idx) => (
                      <>
                        <div className="chart-tooltip-date">{dates[idx] || ""}</div>
                        <div className="chart-tooltip-row">
                          <span style={{ color: "var(--up)" }}>{t("净资产", "Net worth")}</span>
                          <span>{money(nw[idx])}</span>
                        </div>
                        <div className="chart-tooltip-row">
                          <span style={{ color: "var(--acc)" }}>{t("总资产", "Total assets")}</span>
                          <span>{money(ta[idx])}</span>
                        </div>
                      </>
                    )}
                  >
                    {({ X, Y }) => (
                      <>
                        <polyline
                          points={ta.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}
                          fill="none"
                          stroke="var(--acc)"
                          strokeWidth={1.8}
                          strokeDasharray="4 4"
                        />
                        <polyline
                          points={nw.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}
                          fill="none"
                          stroke="var(--up)"
                          strokeWidth={2.4}
                        />
                      </>
                    )}
                  </ChartFrame>
                </div>
              );
            })()}
            <div className="tbl-wrap">
              <table className="dt">
                <thead>
                  <tr>
                    {SNAP_FIELDS.map((f) => (
                      <th key={f[0]}>{t(f[2], f[1])}</th>
                    ))}
                    <th>{t("操作", "Action")}</th>
                  </tr>
                </thead>
                <tbody>
                  {hist.data.snapshots.map((s, i) => (
                    <tr key={(s && s.id) || i}>
                      {SNAP_FIELDS.map((f) => {
                        const v = s ? s[f[0]] : null;
                        if (
                          f[0] === "net_worth" ||
                          f[0] === "total_assets" ||
                          f[0] === "total_liabilities"
                        ) {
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
                      <td>
                        <button
                          type="button"
                          className="btn ghost"
                          disabled={delSnapM.loading}
                          onClick={() => onDeleteSnapshot(s)}
                        >
                          {t("删除", "Delete")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <div className="empty">
            {t(
              "这个家庭还没有快照。点「生成今天的快照」或去账本登记资产。",
              "This household has no snapshots yet. Press “Snapshot today” or add assets in the Ledger.",
            )}
          </div>
        )}
      </section>

      {/* ---------- 备份导出与恢复 ---------- */}
      <section className="panel">
        <h2>
          {t("备份与恢复", "Backup & restore")}
          <span className="en">{t("导出 JSON 备份或从备份文件恢复账本", "Export JSON backup or restore from file")}</span>
        </h2>
        <p className="cap">
          {t(
            "导出的 JSON 包含后端全部账本数据，且后端写入后会自动持久化到本地 data/ledger.json。",
            "Exported JSON contains backend ledger data, which is also persisted automatically to data/ledger.json.",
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

        <div className="vf-restore-box">
          <div className="vf-strong">{t("从备份 JSON 恢复", "Restore from JSON backup")}</div>
          <p className="vf-note" style={{ marginTop: 4 }}>
            {t(
              "支持选择之前导出的 vlab-backup-*.json 文件，按「合并」或「覆盖」方式恢复到账本。",
              "Select a previously exported vlab-backup-*.json file and restore in merge or replace mode.",
            )}
          </p>
          {restoreNote && (
            <div className={"sb-msg " + (restoreNote.kind === "err" ? "err" : "ok")}>
              {restoreNote.text}
            </div>
          )}
          {restoreM.error && <div className="sb-msg err">{errorText(restoreM.error, t)}</div>}
          <div className="vf-restore-row">
            <input
              type="file"
              accept=".json,application/json"
              onChange={(e) => setRestoreFile((e.target.files && e.target.files[0]) || null)}
            />
            <select value={restoreMode} onChange={(e) => setRestoreMode(e.target.value)}>
              <option value="merge">{t("合并恢复（保留现有）", "Merge (keep existing)")}</option>
              <option value="replace">{t("覆盖恢复（替换全部）", "Replace (overwrite all)")}</option>
            </select>
            <button
              type="button"
              className="btn"
              disabled={!restoreFile || restoreM.loading}
              onClick={runRestore}
            >
              {restoreM.loading ? t("恢复中…", "Restoring…") : t("执行恢复", "Restore backup")}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}

export default DataCenterView;
