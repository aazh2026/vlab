/* 设置 —— 语言、主题、当前家庭、访问口令、接口自检、版本与危险区 */
import React, { useState } from "react";
import { useApp } from "../state.jsx";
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

export function SettingsView() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;
  const { households, reload: reloadHh } = useHouseholds();
  const { householdId, select } = useHousehold();

  const [form, setForm] = useState(/** @type {Record<string, any>} */ ({}));
  const [danger, setDanger] = useState(0);
  const [note, setNote] = useState(null);

  const health = useApiQuery(() => api.getHealth(), []);
  const session = useApiQuery(() => api.getSessionInfo(), []);

  const newHousehold = useApiMutation(async (payload) => api.createHousehold(payload));
  const clearM = useApiMutation(async () => api.clearLedger());

  const report = state.data || null;

  const submitHousehold = async () => {
    const name = (form.name || "").trim();
    if (!name) {
      setNote({ kind: "err", text: t("请填写家庭名称。", "Please fill in a household name.") });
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
    setNote({ kind: "ok", text: t("家庭已创建。", "Household created.") });
  };

  const healthOk = !!health.data && !health.error;
  const sessionData = session.data || null;

  const serverTimeText = (() => {
    const raw = health.data && health.data.server_time;
    if (raw == null) return t("没有数据", "no data");
    if (typeof raw === "number" && isFinite(raw)) {
      const d = new Date(raw * 1000);
      if (!isNaN(d.getTime())) return d.toLocaleString();
    }
    return String(raw);
  })();

  const sessionStatusText = (() => {
    if (session.loading) return t("读取中…", "loading…");
    if (session.error) return errorText(session.error, t);
    if (!sessionData) return t("没有数据", "no data");
    if (sessionData.authRequired) {
      if (sessionData.authenticated) {
        return t("口令验证已解锁（令牌仅存当前标签页内存）", "Unlocked via passcode (memory-only token)");
      }
      if (sessionData.needsSetup) {
        return t("等待首次设置访问口令后才能写入", "Passcode setup required before writes");
      }
      return t("写入已锁定，需输入访问口令解锁", "Locked — enter passcode to unlock writes");
    }
    return t("本机直连免口令模式（写操作自动签发会话令牌）", "Local loopback mode (auto-issued session token)");
  })();

  return (
    <div className="vf-settings">
      <AuthGatePanel onUnlocked={() => session.reload()} />

      {/* ---------- 语言 ---------- */}
      <section className="panel">
        <h2>{t("语言", "Language")}</h2>
        <p className="cap">
          {t("切换后立即生效，并记住你的选择。", "Takes effect immediately and is remembered.")}
        </p>
        <div className="sb-actions">
          <button
            className={"btn" + (state.lang === "zh" ? " on" : "")}
            onClick={() => dispatch({ type: "setLang", lang: "zh" })}
          >
            {t("中文", "Chinese")}
          </button>
          <button
            className={"btn" + (state.lang === "en" ? " on" : "")}
            onClick={() => dispatch({ type: "setLang", lang: "en" })}
          >
            English
          </button>
        </div>
      </section>

      {/* ---------- 外观主题 ---------- */}
      <section className="panel">
        <h2>{t("外观主题", "Appearance")}</h2>
        <p className="cap">
          {t(
            "支持深色量化工作台与浅色纸面报告两种配色模式。",
            "Switch between the dark workstation slate and light paper theme.",
          )}
        </p>
        <div className="sb-actions">
          <button
            className={"btn" + ((state.theme || "dark") === "dark" ? " on" : "")}
            onClick={() => dispatch({ type: "setTheme", theme: "dark" })}
          >
            {t("深色（Obsidian Slate）", "Dark (Obsidian Slate)")}
          </button>
          <button
            className={"btn" + (state.theme === "light" ? " on" : "")}
            onClick={() => dispatch({ type: "setTheme", theme: "light" })}
          >
            {t("浅色（Paper）", "Light (Paper)")}
          </button>
        </div>
      </section>

      {/* ---------- 当前家庭 ---------- */}
      <section className="panel">
        <h2>
          {t("当前家庭", "Current household")}
          <span className="en">{t("账本与数据中心都用它", "The ledger and data centre use it")}</span>
        </h2>
        {households.length === 0 ? (
          <div className="empty">
            {t(
              "还没有家庭。先建一个，账本里才有东西可记。",
              "No household yet. Create one so the ledger has something to hold.",
            )}
          </div>
        ) : (
          <div className="sb-field">
            <label>{t("家庭", "Household")}</label>
            <select value={householdId || ""} onChange={(e) => select(e.target.value)}>
              {households.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.name} · {h.base_currency}
                </option>
              ))}
            </select>
          </div>
        )}

        <details className="vf-details">
          <summary>{t("新建家庭", "New household")}</summary>
          <div className="vf-form">
            {note && (
              <div className={"sb-msg " + (note.kind === "err" ? "err" : "ok")}>{note.text}</div>
            )}
            {newHousehold.error && (
              <div className="sb-msg err">{errorText(newHousehold.error, t)}</div>
            )}
            <div className="grid2">
              <div className="sb-field">
                <label>{t("家庭名称", "Household name")}</label>
                <input
                  type="text"
                  value={form.name || ""}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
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
            </div>
            <div className="sb-actions">
              <button className="btn" disabled={newHousehold.loading} onClick={submitHousehold}>
                {newHousehold.loading ? t("创建中…", "Creating…") : t("创建家庭", "Create household")}
              </button>
            </div>
          </div>
        </details>
      </section>

      {/* ---------- 接口与安全自检 ---------- */}
      <section className="panel">
        <h2>
          {t("接口与会话自检", "API & session diagnostics")}
          <span className="en">{t("后端连通性、版本与写保护状态", "Backend status, version & write protection")}</span>
        </h2>

        {health.loading ? (
          <div className="loading">{t("正在检测…", "Checking…")}</div>
        ) : healthOk ? (
          <div className="vf-summary">
            <div className="item">
              <div className="l">{t("接口状态", "API status")}</div>
              <div className="r vf-ok">{t("正常", "reachable")}</div>
            </div>
            <div className="item">
              <div className="l">{t("后端版本", "Backend version")}</div>
              <div className="r">
                {health.data.version != null ? String(health.data.version) : t("没有数据", "no data")}
              </div>
            </div>
            <div className="item">
              <div className="l">{t("服务器时间", "Server time")}</div>
              <div className="r">{serverTimeText}</div>
            </div>
          </div>
        ) : (
          <div className="sb-msg err">
            {errorText(health.error, t)}
            <div style={{ marginTop: "8px" }}>
              <button className="btn ghost" onClick={health.reload}>
                {t("重新自检", "Re-check")}
              </button>
            </div>
          </div>
        )}

        <div className="vf-summary">
          <div className="item">
            <div className="l">{t("会话写保护状态", "Session protection")}</div>
            <div className="r">{sessionStatusText}</div>
          </div>
          <div className="item">
            <div className="l">{t("报告版本", "Report version")}</div>
            <div className="r">
              {report && report.code_fingerprint ? String(report.code_fingerprint) : t("没有数据", "no data")}
            </div>
          </div>
          <div className="item">
            <div className="l">{t("报告生成时间", "Report generated at")}</div>
            <div className="r">
              {report && report.generated_at ? String(report.generated_at) : t("没有数据", "no data")}
            </div>
          </div>
        </div>

        <div className="sb-actions">
          <button
            className="btn ghost"
            onClick={() => {
              health.reload();
              session.reload();
            }}
          >
            {t("重新自检", "Re-check")}
          </button>
          {sessionData && sessionData.hasPasscode && sessionData.authenticated ? (
            <button
              className="btn ghost"
              onClick={async () => {
                await api.logoutPasscode();
                session.reload();
              }}
            >
              {t("锁定写入会话", "Lock write session")}
            </button>
          ) : null}
        </div>
      </section>

      {/* ---------- 危险区 ---------- */}
      <section className="panel vf-danger">
        <h2>
          {t("危险区", "Danger zone")}
          <span className="en">{t("不可逆的操作", "Irreversible actions")}</span>
        </h2>
        <p className="cap">
          {t(
            "「清空本地账本」会删掉本地 data/ledger.json 中的全部账本数据：家庭、账户、资产、负债、流水与快照均无法撤销。操作前请先在数据中心导出备份。",
            "“Clear local ledger” removes every record from data/ledger.json: households, accounts, assets, liabilities, transactions and snapshots cannot be undone. Export a backup in Data center first.",
          )}
        </p>

        {clearM.error && <div className="sb-msg err">{errorText(clearM.error, t)}</div>}

        {danger === 0 && (
          <div className="sb-actions">
            <button className="btn vf-btn-danger" onClick={() => setDanger(1)}>
              {t("清空本地账本…", "Clear local ledger…")}
            </button>
          </div>
        )}

        {danger === 1 && (
          <div className="vf-danger-box">
            <div className="vf-danger-t">
              {t("再确认一次：这个操作不可逆。", "Confirm once more: this cannot be undone.")}
            </div>
            <p>
              {t(
                "如果只是想重置界面偏好（语言、主题、当前家庭），上面改就行，无需清库。",
                "If you only want to reset UI preferences (language, theme, current household), change them above instead.",
              )}
            </p>
            <div className="sb-actions">
              <button
                className="btn vf-btn-danger"
                disabled={clearM.loading}
                onClick={async () => {
                  const res = await clearM.run();
                  if (res && res.cleared) {
                    reloadHh();
                    select("");
                    setDanger(2);
                  }
                }}
              >
                {clearM.loading
                  ? t("清空中…", "Clearing…")
                  : t("确认清空全部账本数据", "Confirm clear all ledger data")}
              </button>
              <button className="btn ghost" onClick={() => setDanger(0)}>
                {t("取消", "Cancel")}
              </button>
            </div>
          </div>
        )}

        {danger === 2 && (
          <div className="vf-danger-box">
            <div className="vf-danger-t">{t("本地账本已清空。", "Local ledger cleared.")}</div>
            <p>
              {t(
                "全部家庭、资产、负债、流水与快照已从当前工作区及 data/ledger.json 中清除。如需恢复，请前往「数据中心」导入 JSON 备份。",
                "All households, assets, liabilities, transactions and snapshots have been cleared from data/ledger.json. You can restore anytime in Data center.",
              )}
            </p>
            <div className="sb-actions">
              <button className="btn ghost" onClick={() => setDanger(0)}>
                {t("知道了", "Got it")}
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export default SettingsView;
