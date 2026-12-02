/* 账本视图 —— Phase 6 新增能力（老页面只有回测面板）。
 *
 * 这个视图回答四个问题：
 *   1. 我家现在有多少钱？      → /wealth/overview 的三张卡片
 *   2. 钱都放在哪了？          → 资产表（没有估值的资产必须写"未完成估值"）
 *   3. 我欠多少、什么时候欠的？→ 负债表
 *   4. 账为什么对不上？        → cash_reconciliation 的现金核对
 *
 * 失败时怎么表现
 * --------------
 * 这个视图要面对三种"后端不在"：服务不可达（network）、功能还没做（501
 * not_implemented）、家庭不存在（404）。三者给三句不同的话，绝不白屏，
 * 也**绝不**用 0 冒充没有的数据 —— 没有快照就说"还没有快照"。
 */
import React, { useEffect, useMemo, useState } from "react";
import { useApp } from "../state.jsx";
import { money, pct } from "../lib/format.js";
import * as api from "../api/client.js";
import {
  useApiMutation,
  useApiQuery,
  useHousehold,
  useHouseholds,
  errorText,
} from "../api/useApi.js";

/* 币种下拉：后端 normalize_currency 只认 ISO 4217 三字码。 */
const CURRENCIES = ["CNY", "USD", "EUR", "HKD", "JPY", "GBP"];

/* 资产类型：与后端 _ASSET_TYPE_ALIASES 的取值一致（cash/stock/…）。 */
const ASSET_TYPES = [
  ["cash", "现金", "Cash"],
  ["stock", "股票", "Stocks"],
  ["fund", "基金", "Funds"],
  ["bond", "债券", "Bonds"],
  ["metal", "贵金属", "Precious metals"],
  ["property", "房产", "Property"],
  ["other", "其他", "Other"],
];

/* 状态词表：后端给的是英文码，这里翻成人话；不认识的就原样显示。 */
const STATUS_WORDS = [
  ["active", "正常", "Active"],
  ["closed", "已关闭", "Closed"],
  ["frozen", "已冻结", "Frozen"],
  ["OK", "正常", "OK"],
  ["STALE", "过期", "Stale"],
  ["SUSPECT", "可疑", "Suspect"],
];

/** 本地日期 → YYYY-MM-DD（给 date 输入框用）。 */
function todayISO() {
  const d = new Date();
  const p = (n) => (n < 10 ? "0" : "") + n;
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
}

/** 两个 YYYY-MM-DD 相差几天；算不出来返回 null（不猜）。 */
function daysBetween(from, to) {
  const a = Date.parse(from || "");
  const b = Date.parse(to || "");
  if (isNaN(a) || isNaN(b)) return null;
  return Math.round((b - a) / 86400000);
}

/** 从词表里翻标签；翻不到就返回原值（后端以后加新码也不会白屏）。 */
function pickLabel(table, code, t) {
  if (code == null || code === "") return "";
  const hit = table.find((row) => row[0] === code);
  return hit ? t(hit[1], hit[2]) : String(code);
}

/* ------------------------------------------------------------------ *
 * 视图
 * ------------------------------------------------------------------ */
export function LedgerView() {
  const { i18n } = useApp();
  const { t } = i18n;

  const { households, loading: hhLoading, error: hhError, reload: reloadHh } =
    useHouseholds();
  const { householdId, select } = useHousehold();

  const [asOf, setAsOf] = useState(todayISO());
  const [tick, setTick] = useState(0); // 写操作成功后 +1，所有查询重拉
  const [panel, setPanel] = useState(""); // "" | asset | liability | valuation | snapshot
  const [form, setForm] = useState({});
  const [notice, setNotice] = useState(null); // {kind:"ok"|"err", text}

  /* 还没选家庭时，自动选第一个 —— 省掉一次无意义的空屏。 */
  useEffect(() => {
    if (!householdId && households.length) select(households[0].id);
  }, [households, householdId, select]);

  const ready = !!householdId;

  const overview = useApiQuery(
    () => api.getWealthOverview(householdId, asOf),
    [householdId, asOf, tick],
    { enabled: ready }
  );
  const assetsQ = useApiQuery(
    () => api.listAssets(householdId),
    [householdId, tick],
    { enabled: ready }
  );
  const liabQ = useApiQuery(
    () => api.listLiabilities(householdId),
    [householdId, tick],
    { enabled: ready }
  );
  const accountsQ = useApiQuery(
    () => api.listAccounts(householdId),
    [householdId, tick],
    { enabled: ready }
  );

  const assets = (assetsQ.data && assetsQ.data.assets) || [];
  const liabs = (liabQ.data && liabQ.data.liabilities) || [];
  const accounts = (accountsQ.data && accountsQ.data.accounts) || [];
  const ov = overview.data;

  /* 写操作：提交成功后统一做两件事 —— 收起表单、重新拉数据。 */
  const afterWrite = (text) => {
    setPanel("");
    setForm({});
    setNotice({ kind: "ok", text });
    setTick((n) => n + 1);
  };

  const newHousehold = useApiMutation(async (payload) =>
    api.createHousehold(payload)
  );
  const newAsset = useApiMutation(async (payload) => api.createAsset(payload));
  const newLiability = useApiMutation(async (payload) => api.createLiability(payload));
  const newValuation = useApiMutation(async (assetId, payload) =>
    api.createValuation(assetId, payload)
  );
  const newSnapshot = useApiMutation(async (payload) => api.createSnapshot(payload));

  /* ---- 表单提交 ---- */

  const submitHousehold = async () => {
    const name = (form.name || "").trim();
    if (!name) {
      setNotice({ kind: "err", text: t("请填写家庭名称。", "Please fill in a household name.") });
      return;
    }
    const res = await newHousehold.run({
      name,
      base_currency: form.currency || "CNY",
    });
    if (!res) return;
    const made = res.household || res;
    reloadHh();
    if (made && made.id) select(made.id);
    setForm({});
    setNotice({
      kind: "ok",
      text: t("家庭已创建。", "Household created."),
    });
  };

  const submitAsset = async () => {
    const name = (form.name || "").trim();
    if (!name) {
      setNotice({ kind: "err", text: t("请填写资产名称。", "Please fill in an asset name.") });
      return;
    }
    const res = await newAsset.run({
      household_id: householdId,
      name,
      asset_type: form.type || "other",
      currency: form.currency || "CNY",
      ownership_ratio: Number(form.ratio || 1),
      account_id: form.account || null,
    });
    if (!res) return;
    afterWrite(t("资产已登记。", "Asset registered."));
  };

  const submitLiability = async () => {
    const name = (form.name || "").trim();
    if (!name) {
      setNotice({ kind: "err", text: t("请填写负债名称。", "Please fill in a liability name.") });
      return;
    }
    /* 本金必须是数字；不是数字就不发请求（后端也会拒，但省一次往返） */
    if (api.amountToNumber(form.outstanding) == null) {
      setNotice({
        kind: "err",
        text: t("请填写当前本金（数字）。", "Please fill in the outstanding principal (a number)."),
      });
      return;
    }
    if (form.original && api.amountToNumber(form.original) == null) {
      setNotice({
        kind: "err",
        text: t("原始本金不是数字。", "The original principal is not a number."),
      });
      return;
    }
    const res = await newLiability.run({
      household_id: householdId,
      name,
      currency: form.currency || "CNY",
      outstanding_principal: String(form.outstanding || ""),
      original_principal: String(form.original || ""),
      ownership_ratio: Number(form.ratio || 1),
    });
    if (!res) return;
    afterWrite(t("负债已登记。", "Liability registered."));
  };

  const submitValuation = async () => {
    if (!form.asset) {
      setNotice({ kind: "err", text: t("先选一个资产。", "Pick an asset first.") });
      return;
    }
    if (!(form.amount || "").trim()) {
      setNotice({ kind: "err", text: t("请填写估值金额。", "Please fill in the valuation amount.") });
      return;
    }
    if (api.amountToNumber(form.amount) == null) {
      setNotice({ kind: "err", text: t("估值金额不是数字。", "The valuation amount is not a number.") });
      return;
    }
    const res = await newValuation.run(form.asset, {
      valuation_date: form.date || asOf,
      amount: String(form.amount).trim(),
      method: form.method || "manual",
      source_id: form.source || null,
    });
    if (!res) return;
    afterWrite(t("估值已记录。", "Valuation recorded."));
  };

  const submitSnapshot = async () => {
    const res = await newSnapshot.run({
      household_id: householdId,
      as_of: form.date || asOf,
    });
    if (!res) return;
    afterWrite(t("快照已生成。", "Snapshot created."));
  };

  /* 写操作出错 → 统一一句人话；mutation 自己的 error 优先。 */
  const writeError = (m) =>
    m && m.error ? errorText(m.error, t) : "";

  /* ---- 概览状态 ---- */

  /* 有没有"真东西"：至少一条资产才算有账可算。
   * 没有资产却显示 0 元 / 0 负债，就是在拿 0 冒充"没有数据"。 */
  const hasLedger = assets.length > 0 || liabs.length > 0;
  const ovError = overview.error;
  const ovEmpty =
    !ovError &&
    !overview.loading &&
    (!ov || (!hasLedger && !ov.total_assets && !ov.net_worth));

  const cur = (ov && ov.base_currency) || "";

  /* 金额 → 文本；解析不出来就说"没有数据"，绝不用 0 顶替。 */
  const amountText = (v) => {
    const n = api.amountToNumber(v);
    if (n == null) return t("没有数据", "no data");
    return money(n);
  };
  const ratioText = (v) => {
    const n = api.amountToNumber(v);
    if (n == null) return t("没有数据", "no data");
    return pct(n);
  };

  /* ---- 现金核对：把差额点名，并给出可能的原因 ---- */
  const rec = (ov && ov.cash_reconciliation) || null;
  const recDiffs = (rec && rec.differences) || {};
  const recCurrencies = Object.keys(recDiffs);
  const cashAssets = assets.filter(
    (a) => a && String(a.asset_type || "").toLowerCase() === "cash"
  );

  const diagnoseCash = (ccy) => {
    const hasValued = rec && rec.valued_assets && rec.valued_assets[ccy] != null;
    const hasTx = rec && rec.from_transactions && rec.from_transactions[ccy] != null;
    if (!hasValued) {
      return t(
        "可能的原因：这一币种的现金资产还没有估值。",
        "Likely cause: cash assets in this currency have no valuation yet."
      );
    }
    if (!hasTx) {
      return t(
        "可能的原因：流水漏记（后端没收到这个币种的现金流水）。",
        "Likely cause: a missing ledger entry (the backend received no cash flow in this currency)."
      );
    }
    const newest = cashAssets
      .filter((a) => a.currency === ccy && a.valuation && a.valuation.valuation_date)
      .map((a) => a.valuation.valuation_date)
      .sort()
      .pop();
    const age = daysBetween(newest, asOf);
    if (age != null && age > 90) {
      return t(
        `可能的原因：估值过期（最近一次估值 ${newest}，距 ${asOf} 已经 ${age} 天）。`,
        `Likely cause: the valuation is stale (latest ${newest}, ${age} days before ${asOf}).`
      );
    }
    return t(
      "可能的原因：估值与流水对不上，需要人工核对。",
      "Likely cause: the valuation and the ledger disagree — needs a manual check."
    );
  };

  /* ---------------------------------------------------------------- */
  /* 空态：后端一个家庭都没有 → 直接给建家表单                            */
  /* ---------------------------------------------------------------- */
  if (hhError) {
    return (
      <div className="vf-ledger">
        <section className="panel">
          <h2>{t("账本", "Ledger")}</h2>
          <div className="sb-msg err">
            {errorText(hhError, t)}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={reloadHh}>
                {t("重试", "Retry")}
              </button>
            </div>
          </div>
        </section>
      </div>
    );
  }

  if (!hhLoading && households.length === 0) {
    return (
      <div className="vf-ledger">
        <section className="panel">
          <h2>
            {t("账本", "Ledger")}{" "}
            <span className="en">{t("先建一个家庭", "Start with a household")}</span>
          </h2>
          <p className="cap">
            {t(
              "账本按家庭（household）组织。先建一个家庭，之后才能登记账户、资产和负债。",
              "The ledger is organised by household. Create one first; accounts, assets and liabilities live inside it."
            )}
          </p>
          {notice && (
            <div className={"sb-msg " + (notice.kind === "err" ? "err" : "ok")}>
              {notice.text}
            </div>
          )}
          {newHousehold.error && (
            <div className="sb-msg err">{writeError(newHousehold)}</div>
          )}
          <div className="sb-field">
            <label>{t("家庭名称", "Household name")}</label>
            <input
              type="text"
              value={form.name || ""}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder={t("例如：我的家", "e.g. Our household")}
            />
          </div>
          <div className="sb-field">
            <label>{t("本位币", "Base currency")}</label>
            <select
              value={form.currency || "CNY"}
              onChange={(e) => setForm({ ...form, currency: e.target.value })}
            >
              {CURRENCIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <div className="sb-actions">
            <button
              className="btn"
              disabled={newHousehold.loading}
              onClick={submitHousehold}
            >
              {newHousehold.loading
                ? t("创建中…", "Creating…")
                : t("创建家庭", "Create household")}
            </button>
          </div>
        </section>
      </div>
    );
  }

  /* ---------------------------------------------------------------- */
  /* 主体                                                             */
  /* ---------------------------------------------------------------- */
  return (
    <div className="vf-ledger">
      {/* ---------- 顶部工具条 ---------- */}
      <section className="panel">
        <h2>
          {t("账本", "Ledger")}
          <span className="en">{t("净资产是算出来的，不是记出来的", "Net worth is computed, not remembered")}</span>
        </h2>
        <div className="vf-toolbar">
          <div className="sb-field">
            <label>{t("家庭", "Household")}</label>
            <select
              value={householdId || ""}
              onChange={(e) => {
                select(e.target.value);
                setNotice(null);
              }}
            >
              {households.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.name} · {h.base_currency}
                </option>
              ))}
            </select>
          </div>
          <div className="sb-field">
            <label>{t("估值日", "As of")}</label>
            <input
              type="date"
              value={asOf}
              onChange={(e) => setAsOf(e.target.value || todayISO())}
            />
          </div>
          <div className="sb-actions vf-toolbar-actions">
            <button className="btn ghost" onClick={() => setTick((n) => n + 1)}>
              {t("刷新", "Refresh")}
            </button>
          </div>
        </div>
        {notice && (
          <div className={"sb-msg " + (notice.kind === "err" ? "err" : "ok")}>
            {notice.text}
          </div>
        )}
      </section>

      {/* ---------- 概览 ---------- */}
      <section className="panel">
        <h2>
          {t("概览", "Overview")}
          {ov && ov.as_of ? (
            <span className="en">
              {ov.as_of}
              {cur ? " · " + cur : ""}
            </span>
          ) : null}
        </h2>

        {overview.loading ? (
          <div className="loading">{t("正在读取…", "Loading…")}</div>
        ) : ovError ? (
          <div className="sb-msg err">
            {ovError.code === "not_found" ? (
              <span>
                {t(
                  "还没有快照 —— 这个家庭还没有可计算的资产或负债。",
                  "No snapshot yet — this household has nothing computable in it."
                )}
              </span>
            ) : (
              <span>{errorText(ovError, t)}</span>
            )}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={overview.reload}>
                {t("重试", "Retry")}
              </button>
            </div>
          </div>
        ) : ovEmpty ? (
          <div className="empty">
            {t(
              "还没有快照。导入资产或手动登记一笔估值之后，这里才会有数字。",
              "No snapshot yet. Numbers show up here once assets are imported or a valuation is recorded."
            )}
          </div>
        ) : (
          <div className="kpis">
            <div className="kpi">
              <div className="k">{t("总资产", "Total assets")}</div>
              <div className="v">
                {amountText(ov.total_assets)}
                {cur ? " " + cur : ""}
              </div>
              <div className="x">{t("按估值日折算到本位币", "Converted to base currency")}</div>
            </div>
            <div className="kpi">
              <div className="k">{t("总负债", "Total liabilities")}</div>
              <div className="v neg">
                {amountText(ov.total_liabilities)}
                {cur ? " " + cur : ""}
              </div>
              <div className="x">{t("按未偿本金计", "By outstanding principal")}</div>
            </div>
            <div className="kpi">
              <div className="k">{t("净资产", "Net worth")}</div>
              <div className="v acc">
                {amountText(ov.net_worth)}
                {cur ? " " + cur : ""}
              </div>
              <div className="x">
                {ov.data_revision
                  ? t("数据版本 ", "Data revision ") + String(ov.data_revision)
                  : t("没有数据版本信息", "no data revision reported")}
              </div>
            </div>
          </div>
        )}

        {/* 未完成估值的资产：点名，别让它混进总资产里冒充有数 */}
        {ov && Array.isArray(ov.unvalued) && ov.unvalued.length > 0 && (
          <div className="vf-unvalued">
            <div className="vf-unvalued-t">
              {t(
                `以下 ${ov.unvalued.length} 项没有估值，未计入总资产：`,
                `${ov.unvalued.length} item(s) have no valuation and are not counted in total assets:`
              )}
            </div>
            <ul className="vf-list">
              {ov.unvalued.map((u, i) => (
                <li key={(u && u.subject_id) || i}>
                  {(u && u.name) || "—"}
                  {u && u.currency ? " · " + u.currency : ""}
                  {u && u.reason ? " · " + u.reason : ""}
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* ---------- 资产表 ---------- */}
      <section className="panel">
        <h2>
          {t("资产", "Assets")}
          <span className="en">{t("没有估值的资产不写 0", "Unvalued assets are never shown as 0")}</span>
        </h2>
        {assetsQ.loading ? (
          <div className="loading">{t("正在读取…", "Loading…")}</div>
        ) : assetsQ.error ? (
          <div className="sb-msg err">
            {errorText(assetsQ.error, t)}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={assetsQ.reload}>
                {t("重试", "Retry")}
              </button>
            </div>
          </div>
        ) : assets.length === 0 ? (
          <div className="empty">
            {t("这个家庭还没有资产。", "This household has no assets yet.")}
          </div>
        ) : (
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  <th>{t("名称", "Name")}</th>
                  <th>{t("类型", "Type")}</th>
                  <th>{t("币种", "Currency")}</th>
                  <th>{t("持有比例", "Ownership")}</th>
                  <th>{t("状态", "Status")}</th>
                  <th>{t("当前估值", "Valuation")}</th>
                  <th>{t("估值日", "Valuation date")}</th>
                  <th>{t("方法", "Method")}</th>
                </tr>
              </thead>
              <tbody>
                {assets.map((a) => (
                  <tr key={a.id}>
                    <td>{a.name}</td>
                    <td>{pickLabel(ASSET_TYPES, a.asset_type, t)}</td>
                    <td>{a.currency || "—"}</td>
                    <td className="num">{ratioText(a.ownership_ratio)}</td>
                    <td>{pickLabel(STATUS_WORDS, a.status, t) || "—"}</td>
                    <td className="num">
                      {a.valuation ? (
                        <>
                          {amountText(a.valuation.amount)}{" "}
                          {a.currency || ""}
                          {a.valuation.quality_status ? (
                            <span className="chip vf-chip">
                              {pickLabel(STATUS_WORDS, a.valuation.quality_status, t)}
                            </span>
                          ) : null}
                        </>
                      ) : (
                        <span className="chip vf-chip-warn">
                          {t("未完成估值", "Not valued yet")}
                        </span>
                      )}
                    </td>
                    <td>
                      {a.valuation && a.valuation.valuation_date
                        ? a.valuation.valuation_date
                        : "—"}
                    </td>
                    <td>{(a.valuation && a.valuation.method) || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------- 负债表 ---------- */}
      <section className="panel">
        <h2>{t("负债", "Liabilities")}</h2>
        {liabQ.loading ? (
          <div className="loading">{t("正在读取…", "Loading…")}</div>
        ) : liabQ.error ? (
          <div className="sb-msg err">
            {errorText(liabQ.error, t)}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={liabQ.reload}>
                {t("重试", "Retry")}
              </button>
            </div>
          </div>
        ) : liabs.length === 0 ? (
          <div className="empty">{t("这个家庭还没有负债。", "This household has no liabilities.")}</div>
        ) : (
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  <th>{t("名称", "Name")}</th>
                  <th>{t("币种", "Currency")}</th>
                  <th>{t("持有比例", "Ownership")}</th>
                  <th>{t("原始本金", "Original principal")}</th>
                  <th>{t("当前余额", "Current balance")}</th>
                  <th>{t("最近余额日", "Latest balance date")}</th>
                  <th>{t("状态", "Status")}</th>
                </tr>
              </thead>
              <tbody>
                {liabs.map((l) => {
                  const snap = l.latest_snapshot || null;
                  const bal = snap && snap.outstanding_principal != null
                    ? snap.outstanding_principal
                    : l.outstanding_principal;
                  return (
                    <tr key={l.id}>
                      <td>{l.name}</td>
                      <td>{l.currency || "—"}</td>
                      <td className="num">{ratioText(l.ownership_ratio)}</td>
                      <td className="num">
                        {amountText(l.original_principal)} {l.currency || ""}
                      </td>
                      <td className="num">
                        {amountText(bal)} {l.currency || ""}
                      </td>
                      <td>
                        {snap && snap.as_of_date ? (
                          snap.as_of_date
                        ) : (
                          <span className="vf-muted">
                            {t("没有余额快照", "no balance snapshot")}
                          </span>
                        )}
                      </td>
                      <td>{pickLabel(STATUS_WORDS, l.status, t) || "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------- 现金核对 ---------- */}
      <section className="panel">
        <h2>
          {t("现金核对", "Cash reconciliation")}
          <span className="en">{t("资产估值里的现金 vs 流水里的现金", "Cash in valuations vs cash in the ledger")}</span>
        </h2>
        {!ov ? (
          <div className="empty">
            {t("还没有快照，所以没有核对结果。", "No snapshot yet, so there is nothing to reconcile.")}
          </div>
        ) : !rec ? (
          <div className="empty">
            {t("后端没有返回核对结果。", "The backend returned no reconciliation result.")}
          </div>
        ) : recCurrencies.length === 0 ? (
          <div className="empty">
            {t(
              "现金对得上：流水的现金与资产估值里的现金一致。",
              "Cash ties out: the ledger and the asset valuations agree."
            )}
          </div>
        ) : (
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  <th>{t("币种", "Currency")}</th>
                  <th>{t("流水现金", "Cash in ledger")}</th>
                  <th>{t("资产估值现金", "Cash in valuations")}</th>
                  <th>{t("差额", "Difference")}</th>
                  <th>{t("可能的原因", "Likely cause")}</th>
                </tr>
              </thead>
              <tbody>
                {recCurrencies.map((ccy) => (
                  <tr key={ccy} className="gap">
                    <td>{ccy}</td>
                    <td className="num">
                      {rec.from_transactions && rec.from_transactions[ccy] != null
                        ? amountText(rec.from_transactions[ccy])
                        : t("没有流水", "no ledger entries")}
                    </td>
                    <td className="num">
                      {rec.valued_assets && rec.valued_assets[ccy] != null
                        ? amountText(rec.valued_assets[ccy])
                        : t("没有估值", "no valuation")}
                    </td>
                    <td className="num">{amountText(recDiffs[ccy])}</td>
                    <td className="nt">{diagnoseCash(ccy)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------- 操作区 ---------- */}
      <section className="panel">
        <h2>{t("操作", "Actions")}</h2>
        <div className="sb-actions">
          <button
            className={"btn" + (panel === "asset" ? " on" : "")}
            onClick={() => {
              setPanel(panel === "asset" ? "" : "asset");
              setForm({ type: "other", currency: "CNY", ratio: "1" });
              setNotice(null);
            }}
          >
            {t("新建资产", "New asset")}
          </button>
          <button
            className={"btn" + (panel === "liability" ? " on" : "")}
            onClick={() => {
              setPanel(panel === "liability" ? "" : "liability");
              setForm({ currency: "CNY", ratio: "1" });
              setNotice(null);
            }}
          >
            {t("新建负债", "New liability")}
          </button>
          <button
            className={"btn" + (panel === "valuation" ? " on" : "")}
            onClick={() => {
              setPanel(panel === "valuation" ? "" : "valuation");
              setForm({ date: asOf, method: "manual" });
              setNotice(null);
            }}
          >
            {t("记一笔估值", "Record a valuation")}
          </button>
          <button
            className={"btn" + (panel === "snapshot" ? " on" : "")}
            onClick={() => {
              setPanel(panel === "snapshot" ? "" : "snapshot");
              setForm({ date: asOf });
              setNotice(null);
            }}
          >
            {t("生成快照", "Create snapshot")}
          </button>
        </div>

        {/* 写操作失败时的统一提示（含 501 / 401 / 只读部署） */}
        {(newAsset.error || newLiability.error || newValuation.error || newSnapshot.error) && (
          <div className="sb-msg err">
            {writeError(newAsset.error ? newAsset : newLiability.error ? newLiability : newValuation.error ? newValuation : newSnapshot)}
          </div>
        )}

        {panel === "asset" && (
          <div className="vf-form">
            <div className="grid2">
              <div className="sb-field">
                <label>{t("名称", "Name")}</label>
                <input
                  type="text"
                  value={form.name || ""}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                />
              </div>
              <div className="sb-field">
                <label>{t("类型", "Type")}</label>
                <select
                  value={form.type || "other"}
                  onChange={(e) => setForm({ ...form, type: e.target.value })}
                >
                  {ASSET_TYPES.map((row) => (
                    <option key={row[0]} value={row[0]}>
                      {t(row[1], row[2])}
                    </option>
                  ))}
                </select>
              </div>
              <div className="sb-field">
                <label>{t("币种", "Currency")}</label>
                <select
                  value={form.currency || "CNY"}
                  onChange={(e) => setForm({ ...form, currency: e.target.value })}
                >
                  {CURRENCIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div className="sb-field">
                <label>{t("持有比例", "Ownership ratio")}</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={form.ratio || "1"}
                  onChange={(e) => setForm({ ...form, ratio: e.target.value })}
                />
              </div>
            </div>
            <div className="sb-field">
              <label>{t("账户（可选）", "Account (optional)")}</label>
              <select
                value={form.account || ""}
                onChange={(e) => setForm({ ...form, account: e.target.value })}
              >
                <option value="">{t("不指定", "not specified")}</option>
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.name} · {acc.currency}
                  </option>
                ))}
              </select>
            </div>
            <div className="sb-actions">
              <button className="btn" disabled={newAsset.loading} onClick={submitAsset}>
                {newAsset.loading ? t("保存中…", "Saving…") : t("保存资产", "Save asset")}
              </button>
            </div>
          </div>
        )}

        {panel === "liability" && (
          <div className="vf-form">
            <div className="grid2">
              <div className="sb-field">
                <label>{t("名称", "Name")}</label>
                <input
                  type="text"
                  value={form.name || ""}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                />
              </div>
              <div className="sb-field">
                <label>{t("币种", "Currency")}</label>
                <select
                  value={form.currency || "CNY"}
                  onChange={(e) => setForm({ ...form, currency: e.target.value })}
                >
                  {CURRENCIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div className="sb-field">
                <label>{t("当前本金", "Outstanding principal")}</label>
                <input
                  type="text"
                  inputMode="decimal"
                  value={form.outstanding || ""}
                  onChange={(e) => setForm({ ...form, outstanding: e.target.value })}
                />
              </div>
              <div className="sb-field">
                <label>{t("原始本金", "Original principal")}</label>
                <input
                  type="text"
                  inputMode="decimal"
                  value={form.original || ""}
                  onChange={(e) => setForm({ ...form, original: e.target.value })}
                />
              </div>
              <div className="sb-field">
                <label>{t("持有比例", "Ownership ratio")}</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={form.ratio || "1"}
                  onChange={(e) => setForm({ ...form, ratio: e.target.value })}
                />
                <span className="vf-muted">
                  {t(
                    "后端目前只接受 1（100%），填别的会被拒。",
                    "The backend currently accepts only 1 (100%); anything else is rejected."
                  )}
                </span>
              </div>
            </div>
            <div className="sb-actions">
              <button className="btn" disabled={newLiability.loading} onClick={submitLiability}>
                {newLiability.loading ? t("保存中…", "Saving…") : t("保存负债", "Save liability")}
              </button>
            </div>
          </div>
        )}

        {panel === "valuation" && (
          <div className="vf-form">
            {assets.length === 0 ? (
              <div className="empty">
                {t(
                  "还没有资产，先建一个资产才能记估值。",
                  "No assets yet — create an asset before recording a valuation."
                )}
              </div>
            ) : (
              <>
                <div className="grid2">
                  <div className="sb-field">
                    <label>{t("资产", "Asset")}</label>
                    <select
                      value={form.asset || ""}
                      onChange={(e) => setForm({ ...form, asset: e.target.value })}
                    >
                      <option value="">{t("请选择", "pick one")}</option>
                      {assets.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name} · {a.currency}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="sb-field">
                    <label>{t("估值日", "Valuation date")}</label>
                    <input
                      type="date"
                      value={form.date || asOf}
                      onChange={(e) => setForm({ ...form, date: e.target.value })}
                    />
                  </div>
                  <div className="sb-field">
                    <label>{t("金额", "Amount")}</label>
                    <input
                      type="text"
                      inputMode="decimal"
                      value={form.amount || ""}
                      onChange={(e) => setForm({ ...form, amount: e.target.value })}
                    />
                  </div>
                  <div className="sb-field">
                    <label>{t("方法", "Method")}</label>
                    <input
                      type="text"
                      value={form.method || "manual"}
                      onChange={(e) => setForm({ ...form, method: e.target.value })}
                    />
                  </div>
                </div>
                <div className="sb-field">
                  <label>{t("来源 id（可选）", "Source id (optional)")}</label>
                  <input
                    type="text"
                    value={form.source || ""}
                    onChange={(e) => setForm({ ...form, source: e.target.value })}
                  />
                </div>
                <div className="sb-actions">
                  <button className="btn" disabled={newValuation.loading} onClick={submitValuation}>
                    {newValuation.loading ? t("保存中…", "Saving…") : t("保存估值", "Save valuation")}
                  </button>
                </div>
              </>
            )}
          </div>
        )}

        {panel === "snapshot" && (
          <div className="vf-form">
            <p className="cap">
              {t(
                "快照把当下的资产、负债与汇率固化下来（as_of 用 YYYY-MM-DD）。",
                "A snapshot freezes assets, liabilities and FX rates as of a date (as_of is YYYY-MM-DD)."
              )}
            </p>
            <div className="sb-field">
              <label>{t("快照日期", "Snapshot date")}</label>
              <input
                type="date"
                value={form.date || asOf}
                onChange={(e) => setForm({ ...form, date: e.target.value })}
              />
            </div>
            <div className="sb-actions">
              <button className="btn" disabled={newSnapshot.loading} onClick={submitSnapshot}>
                {newSnapshot.loading ? t("生成中…", "Working…") : t("生成快照", "Create snapshot")}
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export default LedgerView;
