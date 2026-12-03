/* 导入中心 —— 把 CSV / JSON 变成账本里的资产、负债、流水。
 *
 * 三步走，每一步都有明确状态
 * ----------------------------
 *   1 贴数据 → 2 预览（后端逐行校验，返回列映射与逐行错误）→ 3 确认入库
 *
 * 为什么要"预览"这一步
 * --------------------
 * 后端 stage() 会把行**暂存**起来并逐行校验，坏的行会带着"第几行、为什么"
 * 留在暂存区里；commit 才真正写进业务表。所以预览这一步的价值是：
 * 让人在写库之前先看清"哪几行会被拒"，而不是导完一半才发现文件有问题。
 *
 * 后端契约里的 rows 是"每行一个字典"（列名 → 单元格文本），
 * 所以这里在浏览器里把 CSV 解析成这种形状再发出去
 * （见 src/vlab/application/imports.py 的 stage()）。
 */
import React, { useMemo, useRef, useState } from "react";
import { useApp } from "../state.jsx";
import { AuthGatePanel } from "../components/AuthGatePanel.jsx";
import * as api from "../api/client.js";
import {
  useApiMutation,
  useHousehold,
  useHouseholds,
  errorText,
} from "../api/useApi.js";

/* 后端 TEMPLATES 里的三种导入类型（transaction / asset / valuation）。
 * 附上必填列提示，省得用户对着空文本框猜。 */
const IMPORT_TYPES = [
  {
    id: "transaction",
    zh: "交易流水",
    en: "Transactions",
    requiredZh: "必填：date（日期）",
    requiredEn: "required: date",
    hintZh: "常用列：date, type(buy/sell/deposit/withdraw/dividend), symbol, quantity, price, amount, fee, currency, account",
    hintEn:
      "common columns: date, type (buy/sell/deposit/withdraw/dividend), symbol, quantity, price, amount, fee, currency, account",
  },
  {
    id: "asset",
    zh: "资产",
    en: "Assets",
    requiredZh: "必填：name（名称）",
    requiredEn: "required: name",
    hintZh:
      "常用列：name, type(cash/stock/fund/bond/metal/property/other), symbol, currency, category, account, quantity, cost",
    hintEn:
      "common columns: name, type (cash/stock/fund/bond/metal/property/other), symbol, currency, category, account, quantity, cost",
  },
  {
    id: "valuation",
    zh: "估值",
    en: "Valuations",
    requiredZh: "必填：amount（金额）",
    requiredEn: "required: amount",
    hintZh: "常用列：name, symbol, date, amount, currency, method, source",
    hintEn: "common columns: name, symbol, date, amount, currency, method, source",
  },
];

/* ------------------------------------------------------------------ *
 * CSV 解析（RFC4180 的一个够用子集）
 * ------------------------------------------------------------------ */

/**
 * 文本 → 二维数组。处理引号、""转义、\r\n / \n 换行、BOM。
 * 解析不了就返回空数组（不抛异常 —— 界面要显示空态，不是白屏）。
 */
export function parseCsv(text) {
  const src = String(text == null ? "" : text).replace(/^﻿/, "");
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"') {
        if (src[i + 1] === '"') {
          cell += '"';
          i += 2;
          continue;
        }
        quoted = false;
        i += 1;
        continue;
      }
      cell += ch;
      i += 1;
      continue;
    }
    if (ch === '"') {
      quoted = true;
      i += 1;
      continue;
    }
    if (ch === ",") {
      row.push(cell);
      cell = "";
      i += 1;
      continue;
    }
    if (ch === "\r") {
      i += 1;
      continue;
    }
    if (ch === "\n") {
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
      i += 1;
      continue;
    }
    cell += ch;
    i += 1;
  }
  if (cell !== "" || row.length) {
    row.push(cell);
    rows.push(row);
  }
  /* 丢掉完全空白的行 */
  return rows.filter(
    (r) => r.length > 1 || (r.length === 1 && String(r[0]).trim() !== "")
  );
}

/**
 * 二维数组 → {headers, records}。records 是"每行一个字典"，
 * 后端 stage() 正好吃这个形状。
 */
export function csvToRecords(rows) {
  if (!rows || !rows.length) return { headers: [], records: [] };
  const headers = rows[0].map((h, idx) => {
    const name = String(h == null ? "" : h).trim();
    return name || "col_" + (idx + 1);
  });
  const records = rows.slice(1).map((r) => {
    const rec = {};
    headers.forEach((h, idx) => {
      rec[h] = r[idx] == null ? "" : String(r[idx]);
    });
    /* 逗号比表头多的行：多出来的格子不丢，落到 col_N 上 */
    if (r.length > headers.length) {
      r.slice(headers.length).forEach((v, k) => {
        rec["col_" + (headers.length + k + 1)] = String(v);
      });
    }
    return rec;
  });
  return { headers, records };
}

/* 视图里用得上的一组小工具 ------------------------------------------------ */

/** 错误条目长什么样没定死 → 尽量多认几种字段名。 */
function errorLine(e) {
  if (e == null) return { row: "", msg: "" };
  if (typeof e === "string") return { row: "", msg: e };
  const row =
    e.row_number != null
      ? e.row_number
      : e.row != null
      ? e.row
      : e.line != null
      ? e.line
      : "";
  const msg =
    e.message != null
      ? e.message
      : e.error != null
      ? typeof e.error === "string"
        ? e.error
        : e.error.message
      : e.error_message != null
      ? e.error_message
      : e.detail != null
      ? e.detail
      : "";
  return { row, msg: String(msg == null ? "" : msg) };
}

/** 一行导入结果长什么样也没定死 → 认几种常见字段名。 */
function rowSummary(r) {
  if (r == null) return { no: "", status: "", msg: "", data: "" };
  const no =
    r.row_number != null
      ? r.row_number
      : r.row != null
      ? r.row
      : r.index != null
      ? r.index
      : "";
  const status = String(r.status || r.state || "");
  const msg = errorLine(r).msg;
  /* sample 行带的是原始数据（data）→ 摘几句给人看 */
  let data = "";
  if (r.data && typeof r.data === "object") {
    const parts = Object.keys(r.data)
      .slice(0, 6)
      .map((k) => {
        const v = r.data[k];
        return k + "=" + (v == null || v === "" ? "—" : String(v));
      });
    if (parts.length) data = parts.join("  ");
  }
  return { no, status, msg, data };
}

/**
 * 后端 summary 的形状：{total_rows, counts:{valid,invalid,duplicate,pending},
 * problem_count, status}。这里把认识的键翻成人话，不认识的原样列出来
 * （后端以后加字段也不会被前端吞掉）。
 */
function summaryItems(summary, t) {
  const out = [];
  const src = summary || {};
  const push = (key, label, value) => {
    if (value == null) return;
    out.push({ key, label, value: String(value) });
  };
  push("total_rows", t("总行数", "Total rows"), src.total_rows);
  const counts = src.counts;
  if (counts && typeof counts === "object") {
    push("valid", t("可入库", "valid"), counts.valid);
    push("invalid", t("有错", "invalid"), counts.invalid);
    push("duplicate", t("重复", "duplicate"), counts.duplicate);
    push("pending", t("待定", "pending"), counts.pending);
  }
  push("problem_count", t("有问题的行", "problem rows"), src.problem_count);
  push("status", t("批次状态", "batch status"), src.status);
  /* 不认识的键照列出来，别装作没看见 */
  Object.keys(src).forEach((k) => {
    if (["total_rows", "counts", "problem_count", "status"].indexOf(k) >= 0) return;
    const v = src[k];
    if (v && typeof v === "object") return;
    push(k, k, v);
  });
  return out;
}

/* ------------------------------------------------------------------ *
 * 视图
 * ------------------------------------------------------------------ */
export function ImportView() {
  const { i18n } = useApp();
  const { t } = i18n;
  const { households } = useHouseholds();
  const { householdId, select } = useHousehold();

  const [typeId, setTypeId] = useState("transaction");
  const [customType, setCustomType] = useState("");
  const [fileName, setFileName] = useState("");
  const [text, setText] = useState("");
  const [preview, setPreview] = useState(null);
  const [done, setDone] = useState(null);
  const fileRef = useRef(null);

  const meta = IMPORT_TYPES.find((x) => x.id === typeId) || IMPORT_TYPES[0];
  const importType = typeId === "__custom__" ? customType.trim() : typeId;

  const parsed = useMemo(() => csvToRecords(parseCsv(text)), [text]);
  const hasText = text.trim().length > 0;

  const previewM = useApiMutation(async (payload) => api.previewImport(payload));
  const commitM = useApiMutation(async (payload) => api.commitImport(payload.batch_id, payload.household_id));

  const runPreview = async () => {
    setDone(null);
    if (!importType) {
      previewM.reset();
      return;
    }
    if (!hasText) return;
    /* 后端 preview 也要 household_id（归属校验与重复判定）→ 没选家庭就别发 */
    if (!householdId) return;
    const res = await previewM.run({
      file_name: fileName.trim() || "pasted.csv",
      import_type: importType,
      household_id: householdId,
      rows: parsed.records,
    });
    if (!res) return;
    setPreview(res);
  };

  const runCommit = async () => {
    if (!preview || !preview.batch_id) return;
    if (!householdId) return;
    const res = await commitM.run({
      batch_id: preview.batch_id,
      household_id: householdId,
    });
    if (!res) return;
    setDone(res);
  };

  const onPickFile = (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    setFileName(f.name);
    const reader = new FileReader();
    reader.onload = () => setText(String(reader.result || ""));
    reader.onerror = () => setText("");
    reader.readAsText(f);
    /* 允许重复选同一个文件 */
    if (fileRef.current) fileRef.current.value = "";
  };

  const mapping = (preview && preview.detected_mapping) || {};
  const mappingPairs = Object.keys(mapping).map((k) => [k, mapping[k]]);
  const errors = (preview && preview.errors) || [];
  const previewRows = (preview && preview.rows) || [];
  const summary = (preview && preview.summary) || null;
  /* 当前选中的家庭（步骤 1 选的，步骤 3 只是显示它） */
  const targetHousehold =
    households.filter((h) => h && h.id === householdId)[0] || null;

  return (
    <div className="vf-import">
      <AuthGatePanel />
      {/* ---------- 第一步：选类型 + 贴数据 ---------- */}
      <section className="panel">
        <h2>
          {t("导入中心", "Import center")}
          <span className="en">
            {t("先预览，确认无误再入库", "Preview first, commit second")}
          </span>
        </h2>

        <div className="vf-steps">
          <span className={"chip" + (preview ? " vf-chip-ok" : " vf-chip-on")}>
            {t("1 选类型与数据", "1 type & data")}
          </span>
          <span className={"chip" + (preview ? " vf-chip-on" : "")}>
            {t("2 预览校验", "2 preview")}
          </span>
          <span className={"chip" + (done ? " vf-chip-ok" : "")}>
            {t("3 入库", "3 commit")}
          </span>
        </div>

        <div className="grid2">
          <div className="sb-field">
            <label>{t("导入类型", "Import type")}</label>
            <select
              value={typeId}
              onChange={(e) => {
                setTypeId(e.target.value);
                setPreview(null);
                setDone(null);
              }}
            >
              {IMPORT_TYPES.map((x) => (
                <option key={x.id} value={x.id}>
                  {t(x.zh, x.en)}
                </option>
              ))}
              <option value="__custom__">{t("其他（手填类型名）", "Other (type it in)")}</option>
            </select>
          </div>
          <div className="sb-field">
            <label>{t("文件名", "File name")}</label>
            <input
              type="text"
              value={fileName}
              onChange={(e) => setFileName(e.target.value)}
              placeholder={t("例如：2026-11-流水.csv", "e.g. 2026-11-transactions.csv")}
            />
          </div>
        </div>

        {/* 家庭：预览与入库都要它（后端 preview 也要求 household_id） */}
        <div className="sb-field">
          <label>{t("导入到哪个家庭", "Import into which household")}</label>
          {households.length === 0 ? (
            <div className="empty">
              {t(
                "还没有家庭 —— 先去账本建一个家庭再来导入。",
                "No household yet — create one in the Ledger first."
              )}
            </div>
          ) : (
            <select
              value={householdId || ""}
              onChange={(e) => {
                select(e.target.value);
                setPreview(null);
                setDone(null);
              }}
            >
              <option value="">{t("请选择", "pick one")}</option>
              {households.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.name} · {h.base_currency}
                </option>
              ))}
            </select>
          )}
        </div>

        {typeId === "__custom__" && (
          <div className="sb-field">
            <label>{t("类型名（后端认识什么就填什么）", "Type name (whatever the backend knows)")}</label>
            <input
              type="text"
              value={customType}
              onChange={(e) => setCustomType(e.target.value)}
              placeholder="transaction"
            />
          </div>
        )}

        <p className="cap">
          {t(meta.requiredZh, meta.requiredEn)}
          <br />
          <span className="vf-muted">{t(meta.hintZh, meta.hintEn)}</span>
        </p>

        <div className="sb-field">
          <label>{t("数据（CSV 文本，或选一个文件）", "Data (paste CSV text, or pick a file)")}</label>
          <textarea
            className="vf-textarea"
            rows={8}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setPreview(null);
              setDone(null);
            }}
            placeholder={"date,type,symbol,quantity,price,amount,currency\n2026-11-02,buy,sh510300,100,4.10,410,CNY"}
          />
          <div className="sb-actions">
            <input
              ref={fileRef}
              type="file"
              accept=".csv,text/csv,text/plain"
              onChange={onPickFile}
            />
          </div>
        </div>

        {!hasText ? (
          <div className="empty">
            {t(
              "还没有数据。贴一段 CSV，或选一个文件再点「预览」。",
              "No data yet. Paste CSV text or pick a file, then press Preview."
            )}
          </div>
        ) : (
          <p className="cap">
            {t(
              `解析出 ${parsed.headers.length} 列、${parsed.records.length} 行。`,
              `Parsed ${parsed.headers.length} columns and ${parsed.records.length} rows.`
            )}
          </p>
        )}

        {previewM.error && (
          <div className="sb-msg err">
            {errorText(previewM.error, t)}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={runPreview}>
                {t("重试", "Retry")}
              </button>
            </div>
          </div>
        )}

        <div className="sb-actions">
          <button
            className="btn"
            disabled={!hasText || previewM.loading || !importType || !householdId}
            onClick={runPreview}
          >
            {previewM.loading ? t("校验中…", "Checking…") : t("预览", "Preview")}
          </button>
          {!householdId && (
            <span className="vf-muted">
              {t(
                "预览需要先选一个家庭。",
                "Pick a household before previewing."
              )}
            </span>
          )}
        </div>
      </section>

      {/* ---------- 第二步：预览结果 ---------- */}
      <section className="panel">
        <h2>{t("预览结果", "Preview result")}</h2>

        {!preview ? (
          <div className="empty">
            {t(
              "还没有预览。先在上面贴数据并点「预览」。",
              "No preview yet — paste some data and press Preview above."
            )}
          </div>
        ) : (
          <>
            {/* 列映射：后端猜的"这个字段对应 CSV 的哪一列" */}
            <h3 className="vf-h3">{t("检测到的列映射", "Detected column mapping")}</h3>
            {mappingPairs.length === 0 ? (
              <div className="empty">
                {t(
                  "后端没有识别出任何列映射 —— 这一列都没有对上，检查一下 CSV 的表头。",
                  "The backend detected no column mapping — none of the fields matched, check the CSV header."
                )}
              </div>
            ) : (
              <div className="tbl-wrap">
                <table className="dt">
                  <thead>
                    <tr>
                      <th>{t("字段", "Field")}</th>
                      <th>{t("对应列", "Column")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {mappingPairs.map(([field, column]) => (
                      <tr key={field}>
                        <td>{field}</td>
                        <td>{column || t("没有对应", "no match")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* 统计 */}
            <h3 className="vf-h3">{t("统计", "Summary")}</h3>
            {summary ? (
              <div className="vf-summary">
                {summaryItems(summary, t).map((it, i) => (
                  <div className="item" key={it.key || i}>
                    <div className="l">{it.label}</div>
                    <div className="r">{it.value}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty">
                {t("后端没有返回统计信息。", "The backend returned no summary.")}
              </div>
            )}

            {/* 逐行错误 */}
            <h3 className="vf-h3">{t("逐行错误", "Row errors")}</h3>
            {errors.length === 0 ? (
              <div className="empty">
                {t("没有行级错误。", "No row-level errors.")}
              </div>
            ) : (
              <div className="tbl-wrap">
                <table className="dt">
                  <thead>
                    <tr>
                      <th>{t("行号", "Row")}</th>
                      <th>{t("问题", "Problem")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {errors.map((e, i) => {
                      const info = errorLine(e);
                      return (
                        <tr key={i} className="gap">
                          <td>{info.row || "—"}</td>
                          <td className="nt">{info.msg || "—"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {/* 逐行结果（前 20 行，够看出问题） */}
            {previewRows.length > 0 && (
              <>
                <h3 className="vf-h3">{t("行状态（前 20 行）", "Row status (first 20)")}</h3>
                <div className="tbl-wrap">
                  <table className="dt">
                    <thead>
                      <tr>
                        <th>{t("行号", "Row")}</th>
                        <th>{t("状态", "Status")}</th>
                        <th>{t("说明", "Note")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {previewRows.slice(0, 20).map((r, i) => {
                        const s = rowSummary(r);
                        return (
                          <tr key={i} className={s.status === "invalid" ? "gap" : ""}>
                            <td>{s.no || "—"}</td>
                            <td>{s.status || "—"}</td>
                            <td className="nt">{s.msg || s.data || "—"}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            {/* 第三步：确认入库 */}
            <h3 className="vf-h3">{t("入库", "Commit")}</h3>
            {households.length === 0 ? (
              <div className="empty">
                {t(
                  "还没有家庭可入库 —— 先去账本建一个家庭。",
                  "No household to commit into — create one in the Ledger first."
                )}
              </div>
            ) : (
              <>
                <div className="sb-field">
                  <label>{t("入库到", "Import into")}</label>
                  <p className="cap">
                    {targetHousehold
                      ? targetHousehold.name +
                        " · " +
                        (targetHousehold.base_currency || "")
                      : t("还没选家庭（回第一步选）。", "No household picked yet (pick one in step 1).")}
                  </p>
                </div>
                {commitM.error && (
                  <div className="sb-msg err">{errorText(commitM.error, t)}</div>
                )}
                <div className="sb-actions">
                  <button
                    className="btn"
                    disabled={commitM.loading || !householdId}
                    onClick={runCommit}
                  >
                    {commitM.loading
                      ? t("入库中…", "Importing…")
                      : t("确认入库", "Commit import")}
                  </button>
                </div>
              </>
            )}
          </>
        )}
      </section>

      {/* ---------- 结果 ---------- */}
      <section className="panel">
        <h2>{t("导入结果", "Import result")}</h2>
        {!done ? (
          <div className="empty">
            {t("还没有导入记录。", "No import yet.")}
          </div>
        ) : (
          <div className="kpis">
            <div className="kpi">
              <div className="k">{t("批次", "Batch")}</div>
              <div className="v" style={{ fontSize: "15px" }}>
                {done.batch_id || "—"}
              </div>
              <div className="x">{t("导入批次 id", "Import batch id")}</div>
            </div>
            <div className="kpi">
              <div className="k">{t("成功", "Imported")}</div>
              <div className="v pos">
                {done.imported != null ? String(done.imported) : t("没有数据", "no data")}
              </div>
              <div className="x">{t("写入的行数", "rows written")}</div>
            </div>
            <div className="kpi">
              <div className="k">{t("失败", "Failed")}</div>
              <div className="v neg">
                {done.failed != null ? String(done.failed) : t("没有数据", "no data")}
              </div>
              <div className="x">{t("被拒的行数", "rows rejected")}</div>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export default ImportView;
