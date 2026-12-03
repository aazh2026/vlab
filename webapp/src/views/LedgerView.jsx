/* 账本视图 —— 家庭、账户、资产、估值历史、负债与现金核对 */
import React, { useEffect, useState } from "react";
import { useApp } from "../state.jsx";
import { money, pct } from "../lib/format.js";
import { mapAssetsToSandboxWeights, SANDBOX_KNOWN_CODES } from "../lib/ledgerToSandbox.js";
import { AuthGatePanel } from "../components/AuthGatePanel.jsx";
import * as api from "../api/client.js";
import {
  useApiMutation,
  useApiQuery,
  useHousehold,
  useHouseholds,
  errorText,
} from "../api/useApi.js";

const CURRENCIES = ["CNY", "USD", "EUR", "HKD", "JPY", "GBP"];

const ASSET_TYPES = [
  ["cash", "现金", "Cash"],
  ["stock", "股票", "Stocks"],
  ["fund", "基金", "Funds"],
  ["bond", "债券", "Bonds"],
  ["metal", "贵金属", "Precious metals"],
  ["property", "房产", "Property"],
  ["other", "其他", "Other"],
];

const ACCOUNT_TYPES = [
  ["bank", "银行账户", "Bank"],
  ["brokerage", "证券账户", "Brokerage"],
  ["fund", "基金账户", "Fund platform"],
  ["retirement", "养老/公积金", "Retirement"],
  ["cash", "现金钱包", "Cash wallet"],
  ["other", "其他", "Other"],
];

const STATUS_WORDS = [
  ["active", "正常", "Active"],
  ["closed", "已关闭", "Closed"],
  ["frozen", "已冻结", "Frozen"],
  ["OK", "正常", "OK"],
  ["STALE", "过期", "Stale"],
  ["SUSPECT", "可疑", "Suspect"],
];

function todayISO() {
  const d = new Date();
  const p = (n) => (n < 10 ? "0" : "") + n;
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
}

function daysBetween(from, to) {
  const a = Date.parse(from || "");
  const b = Date.parse(to || "");
  if (isNaN(a) || isNaN(b)) return null;
  return Math.round((b - a) / 86400000);
}

function pickLabel(table, code, t) {
  if (code == null || code === "") return "";
  const hit = table.find((row) => row[0] === code);
  return hit ? t(hit[1], hit[2]) : String(code);
}

export function LedgerView() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;

  const { households, loading: hhLoading, error: hhError, reload: reloadHh } =
    useHouseholds();
  const { householdId, select } = useHousehold();

  const [asOf, setAsOf] = useState(todayISO());
  const [tick, setTick] = useState(0);
  // "" | "account" | "asset" | "editAsset" | "liability" | "editLiability" | "valuation" | "snapshot"
  const [panel, setPanel] = useState("");
  const [form, setForm] = useState(/** @type {Record<string, any>} */ ({}));
  const [notice, setNotice] = useState(null);
  const [historyAssetId, setHistoryAssetId] = useState(null);

  useEffect(() => {
    if (!householdId && households.length) select(households[0].id);
  }, [households, householdId, select]);

  const ready = !!householdId;

  const fxQ = useApiQuery(() => api.getFxRates(), [tick]);
  const overview = useApiQuery(
    () => api.getWealthOverview(householdId, asOf),
    [householdId, asOf, tick],
    { enabled: ready },
  );
  const assetsQ = useApiQuery(
    () => api.listAssets(householdId),
    [householdId, tick],
    { enabled: ready },
  );
  const liabQ = useApiQuery(
    () => api.listLiabilities(householdId),
    [householdId, tick],
    { enabled: ready },
  );
  const accountsQ = useApiQuery(
    () => api.listAccounts(householdId),
    [householdId, tick],
    { enabled: ready },
  );
  const valHistQ = useApiQuery(
    () => api.listValuations(historyAssetId),
    [historyAssetId, tick],
    { enabled: !!historyAssetId },
  );

  const assets = (assetsQ.data && assetsQ.data.assets) || [];
  const liabs = (liabQ.data && liabQ.data.liabilities) || [];
  const accounts = (accountsQ.data && accountsQ.data.accounts) || [];
  const ov = overview.data;
  const fxData = fxQ.data || null;

  const afterWrite = (text) => {
    setPanel("");
    setForm({});
    setNotice({ kind: "ok", text });
    setTick((n) => n + 1);
  };

  const newHousehold = useApiMutation(async (payload) => api.createHousehold(payload));
  const newAccount = useApiMutation(async (payload) => api.createAccount(payload));
  const delAccount = useApiMutation(async (id) => api.deleteAccount(id));
  const newAsset = useApiMutation(async (payload) => api.createAsset(payload));
  const editAsset = useApiMutation(async (id, payload) => api.updateAsset(id, payload));
  const delAsset = useApiMutation(async (id) => api.deleteAsset(id));
  const newLiability = useApiMutation(async (payload) => api.createLiability(payload));
  const editLiability = useApiMutation(async (id, payload) => api.updateLiability(id, payload));
  const delLiability = useApiMutation(async (id) => api.deleteLiability(id));
  const newValuation = useApiMutation(async (assetId, payload) =>
    api.createValuation(assetId, payload),
  );
  const delValuation = useApiMutation(async (assetId, valId) =>
    api.deleteValuation(assetId, valId),
  );
  const newSnapshot = useApiMutation(async (hhId, dt) => api.createSnapshot(hhId, dt));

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
    setNotice({ kind: "ok", text: t("家庭已创建。", "Household created.") });
  };

  const submitAccount = async () => {
    const name = (form.name || "").trim();
    if (!name) {
      setNotice({ kind: "err", text: t("请填写账户名称。", "Please fill in an account name.") });
      return;
    }
    const res = await newAccount.run({
      household_id: householdId,
      name,
      type: form.type || "brokerage",
      currency: form.currency || "CNY",
      institution: (form.institution || "").trim() || null,
    });
    if (!res) return;
    afterWrite(t("账户已创建。", "Account created."));
  };

  const onDeleteAccount = async (acc) => {
    const res = await delAccount.run(acc.id);
    if (!res) return;
    setNotice({ kind: "ok", text: t(`账户「${acc.name}」已删除。`, `Deleted account "${acc.name}".`) });
    setTick((n) => n + 1);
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
      symbol: (form.symbol || "").trim() || null,
      asset_type: form.type || "other",
      currency: form.currency || "CNY",
      ownership_ratio: Number(form.ratio || 1),
      account_id: form.account || null,
    });
    if (!res) return;
    afterWrite(t("资产已登记。", "Asset registered."));
  };

  const submitEditAsset = async () => {
    if (!form.id) return;
    const name = (form.name || "").trim();
    if (!name) {
      setNotice({ kind: "err", text: t("资产名称不能为空。", "Asset name cannot be empty.") });
      return;
    }
    const res = await editAsset.run(form.id, {
      name,
      symbol: (form.symbol || "").trim() || null,
      asset_type: form.type || "other",
      currency: form.currency || "CNY",
      ownership_ratio: Number(form.ratio || 1),
      account_id: form.account || null,
      status: form.status || "active",
    });
    if (!res) return;
    afterWrite(t("资产已更新。", "Asset updated."));
  };

  const onDeleteAsset = async (a) => {
    const res = await delAsset.run(a.id);
    if (!res) return;
    if (historyAssetId === a.id) setHistoryAssetId(null);
    setNotice({ kind: "ok", text: t(`资产「${a.name}」已删除。`, `Deleted asset "${a.name}".`) });
    setTick((n) => n + 1);
  };

  const submitLiability = async () => {
    const name = (form.name || "").trim();
    if (!name) {
      setNotice({ kind: "err", text: t("请填写负债名称。", "Please fill in a liability name.") });
      return;
    }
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

  const submitEditLiability = async () => {
    if (!form.id) return;
    const name = (form.name || "").trim();
    if (!name) {
      setNotice({ kind: "err", text: t("负债名称不能为空。", "Liability name cannot be empty.") });
      return;
    }
    if (api.amountToNumber(form.outstanding) == null) {
      setNotice({
        kind: "err",
        text: t("当前本金必须是数字。", "Outstanding principal must be numeric."),
      });
      return;
    }
    const res = await editLiability.run(form.id, {
      name,
      currency: form.currency || "CNY",
      outstanding_principal: String(form.outstanding || ""),
      original_principal: String(form.original || form.outstanding || ""),
      ownership_ratio: Number(form.ratio || 1),
      status: form.status || "active",
    });
    if (!res) return;
    afterWrite(t("负债已更新。", "Liability updated."));
  };

  const onDeleteLiability = async (l) => {
    const res = await delLiability.run(l.id);
    if (!res) return;
    setNotice({ kind: "ok", text: t(`负债「${l.name}」已删除。`, `Deleted liability "${l.name}".`) });
    setTick((n) => n + 1);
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

  const onDeleteValuation = async (assetId, valId) => {
    const res = await delValuation.run(assetId, valId);
    if (!res) return;
    setNotice({ kind: "ok", text: t("估值记录已删除。", "Valuation deleted.") });
    setTick((n) => n + 1);
  };

  const submitSnapshot = async () => {
    const res = await newSnapshot.run(householdId, form.date || asOf);
    if (!res) return;
    afterWrite(t("快照已生成。", "Snapshot created."));
  };

  const writeError = (m) => (m && m.error ? errorText(m.error, t) : "");

  const hasLedger = assets.length > 0 || liabs.length > 0;
  const ovError = overview.error;
  const ovEmpty =
    !ovError &&
    !overview.loading &&
    (!ov || (!hasLedger && !ov.total_assets && !ov.net_worth));

  const cur = (ov && ov.base_currency) || "";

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

  const accountById = {};
  accounts.forEach((ac) => {
    accountById[ac.id] = ac;
  });

  const rec = (ov && ov.cash_reconciliation) || null;
  const recDiffs = (rec && rec.differences) || {};
  const recCurrencies = Object.keys(recDiffs);
  const cashAssets = assets.filter(
    (a) => a && String(a.asset_type || "").toLowerCase() === "cash",
  );

  const diagnoseCash = (ccy) => {
    const hasValued = rec && rec.valued_assets && rec.valued_assets[ccy] != null;
    const hasTx = rec && rec.from_transactions && rec.from_transactions[ccy] != null;
    if (!hasValued) {
      return t(
        "可能的原因：这一币种的现金资产还没有估值。",
        "Likely cause: cash assets in this currency have no valuation yet.",
      );
    }
    if (!hasTx) {
      return t(
        "可能的原因：流水漏记（后端没收到这个币种的现金流水）。",
        "Likely cause: a missing ledger entry (the backend received no cash flow in this currency).",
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
        `Likely cause: the valuation is stale (latest ${newest}, ${age} days before ${asOf}).`,
      );
    }
    return t(
      "可能的原因：估值与流水对不上，需要人工核对。",
      "Likely cause: the valuation and the ledger disagree — needs a manual check.",
    );
  };

  if (hhError) {
    return (
      <div className="vf-ledger">
        <AuthGatePanel onUnlocked={() => { reloadHh(); setTick((n) => n + 1); }} />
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
        <AuthGatePanel onUnlocked={() => { reloadHh(); setTick((n) => n + 1); }} />
        <section className="panel">
          <h2>
            {t("账本", "Ledger")}{" "}
            <span className="en">{t("先建一个家庭", "Start with a household")}</span>
          </h2>
          <p className="cap">
            {t(
              "账本按家庭（household）组织。先建一个家庭，之后才能登记账户、资产和负债。",
              "The ledger is organised by household. Create one first; accounts, assets and liabilities live inside it.",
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

  const anyWriteErr =
    newAccount.error ||
    delAccount.error ||
    newAsset.error ||
    editAsset.error ||
    delAsset.error ||
    newLiability.error ||
    editLiability.error ||
    delLiability.error ||
    newValuation.error ||
    delValuation.error ||
    newSnapshot.error;

  const firstErrMut = [
    newAccount,
    delAccount,
    newAsset,
    editAsset,
    delAsset,
    newLiability,
    editLiability,
    delLiability,
    newValuation,
    delValuation,
    newSnapshot,
  ].find((m) => m.error);

  const historyAsset = historyAssetId ? assets.find((a) => a.id === historyAssetId) : null;

  return (
    <div className="vf-ledger">
      <AuthGatePanel onUnlocked={() => setTick((n) => n + 1)} />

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
                setHistoryAssetId(null);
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
        {fxData && fxData.rates ? (
          <p className="cap" style={{ marginTop: 8 }}>
            {t("参考汇率基准：", "Reference FX rates: ")}
            USD {fxData.rates.USD} · HKD {fxData.rates.HKD} · EUR {fxData.rates.EUR} · GBP {fxData.rates.GBP} · JPY {fxData.rates.JPY}
            {fxData.fx_as_of ? ` (${fxData.fx_as_of})` : ""}
          </p>
        ) : null}
        {notice && (
          <div className={"sb-msg " + (notice.kind === "err" ? "err" : "ok")}>
            {notice.text}
          </div>
        )}
      </section>

      {/* ---------- 概览 ---------- */}
      <section className="panel">
        <div className="panel-head">
          <h2>
            {t("概览", "Overview")}
            {ov && ov.as_of ? (
              <span className="en">
                {ov.as_of}
                {cur ? " · " + cur : ""}
              </span>
            ) : null}
          </h2>
          {assets.some((a) => a && a.valuation) ? (
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                const knownCodes =
                  (state.sb && Array.isArray(state.sb.universe) && state.sb.universe.map((u) => u.code)) ||
                  SANDBOX_KNOWN_CODES;
                const { weights, mappedCount } = mapAssetsToSandboxWeights(assets, {
                  fxRates: (fxData && fxData.rates) || undefined,
                  knownCodes,
                });
                if (!mappedCount || !Object.keys(weights).length) {
                  setNotice({
                    kind: "err",
                    text: t("没有已估值的资产可用于映射沙盒权重。", "No valued assets available to map into sandbox."),
                  });
                  return;
                }
                dispatch({ type: "setSb", patch: { weights, result: null } });
                dispatch({ type: "setView", view: "dashboard" });
                dispatch({ type: "setDashTab", tab: "sandbox" });
              }}
            >
              {t("带入沙盒做历史回测", "Backtest in Sandbox")}
            </button>
          ) : null}
        </div>

        {overview.loading ? (
          <div className="loading">{t("正在读取…", "Loading…")}</div>
        ) : ovError ? (
          <div className="sb-msg err">
            {ovError.code === "not_found" ? (
              <span>
                {t(
                  "还没有快照 —— 这个家庭还没有可计算的资产或负债。",
                  "No snapshot yet — this household has nothing computable in it.",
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
              "No snapshot yet. Numbers show up here once assets are imported or a valuation is recorded.",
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
              <div className="x">{t("按未偿本金 × 承担比例计", "Principal × ownership ratio")}</div>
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

        {ov && Array.isArray(ov.unvalued) && ov.unvalued.length > 0 && (
          <div className="vf-unvalued">
            <div className="vf-unvalued-t">
              {t(
                `以下 ${ov.unvalued.length} 项没有估值，未计入总资产：`,
                `${ov.unvalued.length} item(s) have no valuation and are not counted in total assets:`,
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

      {/* ---------- 账户表 ---------- */}
      <section className="panel">
        <div className="panel-head">
          <h2>
            {t("账户", "Accounts")}
            <span className="en">{t("银行卡、券商、基金或养老账户", "Bank, brokerage, or retirement accounts")}</span>
          </h2>
          <button
            type="button"
            className="btn ghost"
            onClick={() => {
              setPanel(panel === "account" ? "" : "account");
              setForm({ type: "brokerage", currency: "CNY" });
              setNotice(null);
            }}
          >
            {t("+ 新建账户", "+ New account")}
          </button>
        </div>
        {accounts.length === 0 ? (
          <div className="empty">
            {t("暂无账户。可点击右上角「+ 新建账户」创建券商或银行账户。", "No accounts yet. Click “+ New account” above to add one.")}
          </div>
        ) : (
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  <th>{t("名称", "Name")}</th>
                  <th>{t("类型", "Type")}</th>
                  <th>{t("币种", "Currency")}</th>
                  <th>{t("机构", "Institution")}</th>
                  <th>{t("关联资产", "Linked assets")}</th>
                  <th>{t("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {accounts.map((ac) => {
                  const cnt = assets.filter((a) => a.account_id === ac.id).length;
                  return (
                    <tr key={ac.id}>
                      <td>{ac.name}</td>
                      <td>{pickLabel(ACCOUNT_TYPES, ac.type, t)}</td>
                      <td>{ac.currency || "—"}</td>
                      <td>{ac.institution || "—"}</td>
                      <td className="num">{String(cnt)}</td>
                      <td>
                        <button
                          type="button"
                          className="btn ghost"
                          disabled={delAccount.loading}
                          onClick={() => onDeleteAccount(ac)}
                        >
                          {t("删除", "Delete")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------- 资产表 ---------- */}
      <section className="panel">
        <h2>
          {t("资产", "Assets")}
          <span className="en">{t("支持代码绑定、编辑、删除与查看估值明细", "Ticker binding, edit, delete & valuation history")}</span>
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
                  <th>{t("代码", "Symbol")}</th>
                  <th>{t("类型", "Type")}</th>
                  <th>{t("账户", "Account")}</th>
                  <th>{t("币种", "Currency")}</th>
                  <th>{t("持有比例", "Ownership")}</th>
                  <th>{t("当前估值", "Valuation")}</th>
                  <th>{t("估值日", "Date")}</th>
                  <th>{t("操作", "Actions")}</th>
                </tr>
              </thead>
              <tbody>
                {assets.map((a) => (
                  <tr key={a.id}>
                    <td>{a.name}</td>
                    <td className="code">{a.symbol || "—"}</td>
                    <td>{pickLabel(ASSET_TYPES, a.asset_type, t)}</td>
                    <td>{(a.account_id && accountById[a.account_id] && accountById[a.account_id].name) || "—"}</td>
                    <td>{a.currency || "—"}</td>
                    <td className="num">{ratioText(a.ownership_ratio)}</td>
                    <td className="num">
                      {a.valuation ? (
                        <>
                          {amountText(a.valuation.amount)} {a.currency || ""}
                        </>
                      ) : (
                        <span className="chip vf-chip-warn">
                          {t("未完成估值", "Not valued yet")}
                        </span>
                      )}
                    </td>
                    <td>
                      {a.valuation && a.valuation.valuation_date ? a.valuation.valuation_date : "—"}
                    </td>
                    <td>
                      <div className="sb-actions" style={{ gap: 6, marginTop: 0 }}>
                        <button
                          type="button"
                          className="btn ghost"
                          onClick={() => {
                            setPanel("editAsset");
                            setForm({
                              id: a.id,
                              name: a.name,
                              symbol: a.symbol || "",
                              type: a.asset_type || "other",
                              currency: a.currency || "CNY",
                              ratio: String(a.ownership_ratio != null ? a.ownership_ratio : "1"),
                              account: a.account_id || "",
                              status: a.status || "active",
                            });
                            setNotice(null);
                          }}
                        >
                          {t("编辑", "Edit")}
                        </button>
                        <button
                          type="button"
                          className="btn ghost"
                          onClick={() =>
                            setHistoryAssetId(historyAssetId === a.id ? null : a.id)
                          }
                        >
                          {t("估值明细", "History")}
                        </button>
                        <button
                          type="button"
                          className="btn ghost"
                          disabled={delAsset.loading}
                          onClick={() => onDeleteAsset(a)}
                        >
                          {t("删除", "Delete")}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {historyAsset ? (
          <div className="vf-form" style={{ marginTop: 14 }}>
            <div className="panel-head">
              <strong>
                {t(`「${historyAsset.name}」估值历史`, `Valuation history · ${historyAsset.name}`)}
              </strong>
              <button type="button" className="btn ghost" onClick={() => setHistoryAssetId(null)}>
                {t("收起", "Close")}
              </button>
            </div>
            {valHistQ.loading ? (
              <div className="loading">{t("读取中…", "Loading…")}</div>
            ) : (valHistQ.data && valHistQ.data.valuations && valHistQ.data.valuations.length) ? (
              <div className="tbl-wrap">
                <table className="dt">
                  <thead>
                    <tr>
                      <th>{t("估值日", "Date")}</th>
                      <th>{t("金额", "Amount")}</th>
                      <th>{t("方式", "Method")}</th>
                      <th>{t("来源", "Source")}</th>
                      <th>{t("操作", "Action")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {valHistQ.data.valuations.map((v) => (
                      <tr key={v.id}>
                        <td>{v.valuation_date}</td>
                        <td className="num">{amountText(v.amount)} {historyAsset.currency}</td>
                        <td>{v.method || "—"}</td>
                        <td>{v.source_id || "—"}</td>
                        <td>
                          <button
                            type="button"
                            className="btn ghost"
                            disabled={delValuation.loading}
                            onClick={() => onDeleteValuation(historyAsset.id, v.id)}
                          >
                            {t("删除", "Delete")}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="empty">{t("暂无历史估值记录。", "No valuation records yet.")}</div>
            )}
          </div>
        ) : null}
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
                  <th>{t("承担比例", "Share")}</th>
                  <th>{t("原始本金", "Original principal")}</th>
                  <th>{t("当前余额", "Current balance")}</th>
                  <th>{t("状态", "Status")}</th>
                  <th>{t("操作", "Actions")}</th>
                </tr>
              </thead>
              <tbody>
                {liabs.map((l) => {
                  const snap = l.latest_snapshot || null;
                  const bal =
                    snap && snap.outstanding_principal != null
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
                      <td>{pickLabel(STATUS_WORDS, l.status, t) || "—"}</td>
                      <td>
                        <div className="sb-actions" style={{ gap: 6, marginTop: 0 }}>
                          <button
                            type="button"
                            className="btn ghost"
                            onClick={() => {
                              setPanel("editLiability");
                              setForm({
                                id: l.id,
                                name: l.name,
                                currency: l.currency || "CNY",
                                outstanding: String(l.outstanding_principal || ""),
                                original: String(l.original_principal || ""),
                                ratio: String(l.ownership_ratio != null ? l.ownership_ratio : "1"),
                                status: l.status || "active",
                              });
                              setNotice(null);
                            }}
                          >
                            {t("编辑", "Edit")}
                          </button>
                          <button
                            type="button"
                            className="btn ghost"
                            disabled={delLiability.loading}
                            onClick={() => onDeleteLiability(l)}
                          >
                            {t("删除", "Delete")}
                          </button>
                        </div>
                      </td>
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
              "Cash ties out: the ledger and the asset valuations agree.",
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
            className={"btn" + (panel === "account" ? " on" : "")}
            onClick={() => {
              setPanel(panel === "account" ? "" : "account");
              setForm({ type: "brokerage", currency: "CNY" });
              setNotice(null);
            }}
          >
            {t("新建账户", "New account")}
          </button>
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

        {anyWriteErr && firstErrMut && (
          <div className="sb-msg err">{writeError(firstErrMut)}</div>
        )}

        {panel === "account" && (
          <div className="vf-form">
            <div className="grid2">
              <div className="sb-field">
                <label>{t("账户名称", "Account name")}</label>
                <input
                  type="text"
                  value={form.name || ""}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder={t("例如：招商银行 / 华泰证券", "e.g. Brokerage / Savings")}
                />
              </div>
              <div className="sb-field">
                <label>{t("类型", "Type")}</label>
                <select
                  value={form.type || "brokerage"}
                  onChange={(e) => setForm({ ...form, type: e.target.value })}
                >
                  {ACCOUNT_TYPES.map((row) => (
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
                <label>{t("开户机构（可选）", "Institution (optional)")}</label>
                <input
                  type="text"
                  value={form.institution || ""}
                  onChange={(e) => setForm({ ...form, institution: e.target.value })}
                />
              </div>
            </div>
            <div className="sb-actions">
              <button className="btn" disabled={newAccount.loading} onClick={submitAccount}>
                {newAccount.loading ? t("保存中…", "Saving…") : t("保存账户", "Save account")}
              </button>
            </div>
          </div>
        )}

        {(panel === "asset" || panel === "editAsset") && (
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
                <label>{t("证券/ETF 代码（可选，用于沙盒精确映射）", "Symbol (optional, exact sandbox match)")}</label>
                <input
                  type="text"
                  list="vlab-known-symbols"
                  value={form.symbol || ""}
                  onChange={(e) => setForm({ ...form, symbol: e.target.value })}
                  placeholder="sh510300 / usSPY.OQ / sh518880"
                />
                <datalist id="vlab-known-symbols">
                  {SANDBOX_KNOWN_CODES.map((c) => (
                    <option key={c} value={c} />
                  ))}
                </datalist>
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
                  max="1"
                  value={form.ratio || "1"}
                  onChange={(e) => setForm({ ...form, ratio: e.target.value })}
                />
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
            </div>
            <div className="sb-actions">
              {panel === "editAsset" ? (
                <>
                  <button className="btn" disabled={editAsset.loading} onClick={submitEditAsset}>
                    {editAsset.loading ? t("保存中…", "Saving…") : t("保存修改", "Save changes")}
                  </button>
                  <button className="btn ghost" type="button" onClick={() => setPanel("")}>
                    {t("取消", "Cancel")}
                  </button>
                </>
              ) : (
                <button className="btn" disabled={newAsset.loading} onClick={submitAsset}>
                  {newAsset.loading ? t("保存中…", "Saving…") : t("保存资产", "Save asset")}
                </button>
              )}
            </div>
          </div>
        )}

        {(panel === "liability" || panel === "editLiability") && (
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
                <label>{t("承担比例（0~1，共同还贷可填 0.5）", "Ownership share (0–1, e.g. 0.5 for joint loan)")}</label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  max="1"
                  value={form.ratio || "1"}
                  onChange={(e) => setForm({ ...form, ratio: e.target.value })}
                />
              </div>
            </div>
            <div className="sb-actions">
              {panel === "editLiability" ? (
                <>
                  <button className="btn" disabled={editLiability.loading} onClick={submitEditLiability}>
                    {editLiability.loading ? t("保存中…", "Saving…") : t("保存修改", "Save changes")}
                  </button>
                  <button className="btn ghost" type="button" onClick={() => setPanel("")}>
                    {t("取消", "Cancel")}
                  </button>
                </>
              ) : (
                <button className="btn" disabled={newLiability.loading} onClick={submitLiability}>
                  {newLiability.loading ? t("保存中…", "Saving…") : t("保存负债", "Save liability")}
                </button>
              )}
            </div>
          </div>
        )}

        {panel === "valuation" && (
          <div className="vf-form">
            {assets.length === 0 ? (
              <div className="empty">
                {t(
                  "还没有资产，先建一个资产才能记估值。",
                  "No assets yet — create an asset before recording a valuation.",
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
                "A snapshot freezes assets, liabilities and FX rates as of a date (as_of is YYYY-MM-DD).",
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
