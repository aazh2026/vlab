/* 远程写入访问解锁与初次口令设置组件 */
import React, { useEffect, useState } from "react";
import { useApp } from "../state.jsx";
import * as api from "../api/client.js";
import { errorText } from "../api/useApi.js";

export function AuthGatePanel({ onUnlocked = undefined }) {
  const { i18n } = useApp();
  const { t } = i18n;
  const [status, setStatus] = useState(null);
  const [passcode, setPasscode] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  const loadStatus = async () => {
    try {
      const res = await api.getSession(true);
      setStatus(res);
    } catch {
      setStatus(null);
    }
  };

  useEffect(() => {
    loadStatus();
    const unsub = api.subscribeAuthChange((next) => {
      if (next) setStatus(next);
    });
    return () => {
      unsub();
    };
  }, []);

  if (!status || !status.authRequired || status.authenticated) {
    return null;
  }

  const onSubmit = async (e) => {
    e.preventDefault();
    const code = passcode.trim();
    if (!code) return;
    setBusy(true);
    setErr(null);
    try {
      const res = status.needsSetup
        ? await api.setupPasscode(code)
        : await api.loginPasscode(code);
      setStatus(res);
      setPasscode("");
      if (onUnlocked) onUnlocked();
    } catch (e2) {
      setErr(e2);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel" style={{ borderColor: "var(--warn-border)", background: "var(--warn-bg)" }}>
      <h2>
        {status.needsSetup
          ? t("首次远程使用：请先设置访问口令", "Remote access setup: create an access passcode")
          : t("写入已锁定：请输入访问口令", "Writes locked: enter passcode to unlock")}
      </h2>
      <p className="cap">
        {status.needsSetup
          ? t(
              "检测到非本机直接访问，为避免账本被未授权修改，请先设置至少 6 位口令（令牌仅存当前标签页内存，不写本地存储）。",
              "Remote access detected. Set a passcode (at least 6 characters) to protect your ledger writes. Your session token stays only in memory.",
            )
          : t(
              "当前页面通过远程连接访问或已开启口令保护，输入访问口令后即可编辑、导入或导出账本。",
              "Passcode protection is active. Enter your passcode to unlock ledger edits, imports, and backup exports.",
            )}
      </p>
      {err ? <div className="sb-msg err">{errorText(err, t)}</div> : null}
      <form className="vf-toolbar" onSubmit={onSubmit}>
        <div className="sb-field">
          <label>{t("访问口令（至少 6 位）", "Passcode (min 6 chars)")}</label>
          <input
            type="password"
            value={passcode}
            onChange={(e) => setPasscode(e.target.value)}
            placeholder={t("输入口令", "Enter passcode")}
            autoComplete={status.needsSetup ? "new-password" : "current-password"}
          />
        </div>
        <div className="sb-actions vf-toolbar-actions">
          <button className="btn" type="submit" disabled={busy || passcode.trim().length < (status.needsSetup ? 6 : 1)}>
            {busy
              ? t("验证中…", "Checking…")
              : status.needsSetup
              ? t("设置并解锁", "Set & unlock")
              : t("解锁写入", "Unlock writes")}
          </button>
        </div>
      </form>
    </section>
  );
}

export default AuthGatePanel;
