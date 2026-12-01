/* 设置 —— 语言、当前家庭、接口自检、版本、危险区。
 *
 * 这一页回答"这个界面现在是什么状态"：
 *   · 界面语言（中/英）
 *   · 账本当前挂在哪个家庭下
 *   · 后端连不连得上、版本是几、是不是只读部署
 *   · 危险操作（清库）的说明与二次确认入口
 *
 * 危险区为什么不接删除接口
 * ----------------------
 * "清空本地数据库"是不可逆的：家庭、账户、资产、负债、流水、快照全没。
 * 这个版本**只做说明与二次确认入口**，不调用任何破坏性接口 ——
 * 真要清库请在命令行里删 vlab.db（cli 默认文件名）。
 * 一旦给一个按钮接上删除接口，它迟早会被误点。
 */
import React, { useState } from "react";
import { useApp } from "../state.jsx";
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

  const [form, setForm] = useState({});
  const [danger, setDanger] = useState(0); // 0 关闭 / 1 第一次确认 / 2 最终说明
  const [note, setNote] = useState(null);

  /* 连通性自检：health 顺带给版本号，session 顺带给令牌与只读标记 */
  const health = useApiQuery(() => api.getHealth(), []);
  const session = useApiQuery(() => api.getSessionInfo(), []);

  const newHousehold = useApiMutation(async (payload) => api.createHousehold(payload));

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

  /* 后端 server_time 是 Unix 时间戳（float）→ 转成人能看的本地时间；
   * 拿不到就明说"没有数据"，不显示 0。 */
  const serverTimeText = (() => {
    const raw = health.data && health.data.server_time;
    if (raw == null) return t("没有数据", "no data");
    if (typeof raw === "number" && isFinite(raw)) {
      const d = new Date(raw * 1000);
      if (!isNaN(d.getTime())) return d.toLocaleString();
    }
    return String(raw);
  })();

  return (
    <div className="wrap vf-settings">
      {/* ---------- 语言 ---------- */}
      <section className="panel">
        <h2>{t("语言", "Language")}</h2>
        <p className="cap">
          {t(
            "切换后立即生效，并记住你的选择。",
            "Takes effect immediately and is remembered."
          )}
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

      {/* ---------- 当前家庭 ---------- */}
      <section className="panel">
        <h2>
          {t("当前家庭", "Current household")}
          <span className="en">{t("账本与数据中心都用它", "The ledger and data centre use it")}</span>
        </h2>
        {households.length === 0 ? (
          <div className="empty">
            {t("还没有家庭。先建一个，账本里才有东西可记。", "No household yet. Create one so the ledger has something to hold.")}
          </div>
        ) : (
          <div className="sb-field">
            <label>{t("家庭", "Household")}</label>
            <select
              value={householdId || ""}
              onChange={(e) => select(e.target.value)}
            >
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
              <div className={"sb-msg " + (note.kind === "err" ? "err" : "ok")}>
                {note.text}
              </div>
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

      {/* ---------- 接口自检 ---------- */}
      <section className="panel">
        <h2>
          {t("接口自检", "API health check")}
          <span className="en">{t("后端在不在、版本是几", "Is the backend there, and which version")}</span>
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
            <div className="l">{t("会话（写操作需要令牌）", "Session (writes need a token)")}</div>
            <div className="r">
              {session.loading
                ? t("读取中…", "loading…")
                : session.error
                ? errorText(session.error, t)
                : sessionData
                ? sessionData.write_protected
                  ? t(
                      "写操作受本地令牌保护（令牌已取到，写入照常）",
                      "writes are token-protected (a token was issued; writes still work)"
                    )
                  : t("可写", "writable")
                : t("没有数据", "no data")}
            </div>
          </div>
          <div className="item">
            <div className="l">{t("报告版本", "Report version")}</div>
            <div className="r">
              {report && report.code_fingerprint
                ? String(report.code_fingerprint)
                : t("没有数据", "no data")}
            </div>
          </div>
          <div className="item">
            <div className="l">{t("报告生成时间", "Report generated at")}</div>
            <div className="r">
              {report && report.generated_at
                ? String(report.generated_at)
                : t("没有数据", "no data")}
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
            "「清空本地数据库」会删掉本机数据库文件里的全部账本数据：家庭、账户、资产、负债、流水与快照都不能恢复。想清楚再点。",
            "“Clear the local database” removes every ledger record from the local database file: households, accounts, assets, liabilities, transactions and snapshots. None of it can be recovered."
          )}
        </p>

        {danger === 0 && (
          <div className="sb-actions">
            <button className="btn vf-btn-danger" onClick={() => setDanger(1)}>
              {t("清空本地数据库…", "Clear the local database…")}
            </button>
          </div>
        )}

        {danger === 1 && (
          <div className="vf-danger-box">
            <div className="vf-danger-t">
              {t(
                "再确认一次：这个操作不可逆。",
                "Confirm once more: this cannot be undone."
              )}
            </div>
            <p>
              {t(
                "如果只是想重置界面偏好（语言、当前家庭），上面改就行，不用清库。",
                "If you only want to reset UI preferences (language, current household), change them above — no need to wipe anything."
              )}
            </p>
            <div className="sb-actions">
              <button className="btn vf-btn-danger" onClick={() => setDanger(2)}>
                {t("我明白后果，继续", "I understand, continue")}
              </button>
              <button className="btn ghost" onClick={() => setDanger(0)}>
                {t("取消", "Cancel")}
              </button>
            </div>
          </div>
        )}

        {danger === 2 && (
          <div className="vf-danger-box">
            <div className="vf-danger-t">
              {t(
                "这个版本没有实现清库按钮。",
                "This build does not implement the wipe."
              )}
            </div>
            <p>
              {t(
                "为了避免误删，这里不接任何删除接口。请在命令行里自己删数据库文件（默认名 vlab.db），删完重启服务；删之前记得先备份。",
                "To avoid accidental deletion, no destructive endpoint is wired here. Remove the database file yourself from the command line (default name vlab.db), then restart the service — and back it up first."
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
