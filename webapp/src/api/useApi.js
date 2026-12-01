/* 几个好用的 hook —— 请求的加载中 / 出错 / 重试，以及"当前选中的家庭"。
 *
 * 为什么不让视图自己写 useEffect + fetch
 * --------------------------------------
 * 每个视图都要处理同一组事情：请求还没回来时显示什么、失败了显示什么、
 * 用户点了"重试"怎么办、连点两次会不会串数据。这些如果各写一遍，
 * 一定会出现"某个视图忘了 catch"→ 白屏。
 *
 * 这里统一成两个 hook：
 *   useApiQuery(loader, deps)  —— 读：自动跑、给 loading/error/data/reload
 *   useApiMutation(fn)         —— 写：给 run/loading/error/result
 *
 * 失败时怎么表现
 * --------------
 * 请求失败**不会**把组件炸掉：error 里装的是 ApiError（有 code），
 * 视图用 errorText(err, t) 把它变成一句人话 —— "后端连不上"、
 * "这个功能还没上线"、"令牌过期"三种处境说三句不同的话。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "../state.jsx";
import * as api from "./client.js";

/** 当前家庭存哪儿（localStorage 独立一个键，不跟界面偏好混在一起）。 */
const HOUSEHOLD_KEY = "vlab.household.v1";

/**
 * 读一个接口。
 *
 * loader 可以是：
 *   · 一个路径字符串（直接 GET）
 *   · 一个返回 Promise 的函数（需要带参数时用这个）
 * deps 是依赖数组（跟 useEffect 一样）：变了就重新拉。
 * options.enabled = false 时不发请求（比如还没选家庭）。
 *
 * 返回 { data, error, loading, reload, setData }。
 */
export function useApiQuery(loader, deps, options) {
  const opt = options || {};
  const enabled = opt.enabled !== false;
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(enabled);
  const [tick, setTick] = useState(0);
  /* 序号：只认最后一次请求的结果，慢的那次回来就丢掉 */
  const seq = useRef(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return undefined;
    }
    const mine = ++seq.current;
    let alive = true;
    setLoading(true);
    Promise.resolve()
      .then(() =>
        typeof loaderRef.current === "function"
          ? loaderRef.current()
          : api.request(loaderRef.current)
      )
      .then((res) => {
        if (!alive || mine !== seq.current) return;
        setData(res);
        setError(null);
      })
      .catch((err) => {
        if (!alive || mine !== seq.current) return;
        setError(err);
      })
      .then(() => {
        if (!alive || mine !== seq.current) return;
        setLoading(false);
      });
    return () => {
      alive = false;
    };
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [enabled, tick, ...(deps || [])]);

  const reload = useCallback(() => setTick((n) => n + 1), []);
  return { data, error, loading, reload, setData };
}

/**
 * 一个写操作（提交表单、刷新行情……）。
 *
 * run(...) 返回 Promise：成功给结果，失败给 null（错误在 error 里），
 * 调用方不用 try/catch —— 但**必须**在 run 之后检查返回值，
 * 否则失败时会把"没保存"当成"保存好了"。
 */
export function useApiMutation(fn) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const run = useCallback(
    async (...args) => {
      setLoading(true);
      setError(null);
      try {
        const res = await fn(...args);
        if (alive.current) {
          setResult(res);
          setLoading(false);
        }
        return res;
      } catch (err) {
        if (alive.current) {
          setError(err);
          setLoading(false);
        }
        return null;
      }
    },
    [fn]
  );

  const reset = useCallback(() => {
    setError(null);
    setResult(null);
  }, []);

  return { run, loading, error, result, reset };
}

/** 家庭列表。 */
export function useHouseholds() {
  const { data, error, loading, reload } = useApiQuery(
    () => api.listHouseholds(),
    []
  );
  const households = (data && data.households) || [];
  return { households, error, loading, reload };
}

/**
 * 当前选中的家庭。
 *
 * 放在 state.sb.householdId 里：账本视图、导入中心、数据中心、设置页
 * 都要用它，必须是**同一份**。同时写一份 localStorage —— 刷新页面不丢。
 */
export function useHousehold() {
  const { state, dispatch } = useApp();
  const householdId = state.sb.householdId || null;

  /* 第一次进来时从 localStorage 恢复（state.sb 只在内存里活） */
  useEffect(() => {
    if (state.sb.householdId) return;
    let saved = null;
    try {
      saved = window.localStorage.getItem(HOUSEHOLD_KEY);
    } catch (e) {
      /* file:// 下 localStorage 可能抛（opaque origin）——存不住就算了 */
      saved = null;
    }
    if (saved) dispatch({ type: "setSb", patch: { householdId: saved } });
  }, [state.sb.householdId, dispatch]);

  const select = useCallback(
    (id) => {
      const v = id || null;
      try {
        if (v) window.localStorage.setItem(HOUSEHOLD_KEY, v);
        else window.localStorage.removeItem(HOUSEHOLD_KEY);
      } catch (e) {
        /* 存不住不影响功能 */
      }
      dispatch({ type: "setSb", patch: { householdId: v } });
    },
    [dispatch]
  );

  return { householdId, select };
}

/* ------------------------------------------------------------------ *
 * 错误怎么说
 * ------------------------------------------------------------------ */

/** 取出错误码；不是 ApiError 也照样能问（返回 "unknown"）。 */
export function errorKind(err) {
  if (!err) return "unknown";
  return err.code || "unknown";
}

/**
 * 把错误翻译成一句人话（中英各一份）。
 *
 * 后端自己写的 message 如果有，就附在后面 —— 前端说的是"哪一类问题"，
 * 后端说的是"具体是什么"，两个都留着最有用。
 */
export function errorText(err, t) {
  if (!err) return "";
  const kind = errorKind(err);
  const head = (() => {
    switch (kind) {
      case "network":
        return t(
          "连不上后端（网络不可达）。这些功能要本地服务在跑；纯静态站上只有这一屏提示。",
          "Cannot reach the backend (network unreachable). These features need the local service running; on a purely static site this is all you get."
        );
      case "timeout":
        return t(
          "请求超时 —— 后端没有在预期时间内回应。",
          "Request timed out — the backend did not answer in time."
        );
      case "not_implemented":
        return t(
          "这个功能还没上线（后端回 501 not_implemented）。",
          "This feature is not available yet (the backend returned 501 not_implemented)."
        );
      case "unauthorized":
        return t(
          "令牌无效或已过期（401）—— 重新取一次会话令牌再试。",
          "Token missing or expired (401) — fetch a fresh session token and retry."
        );
      case "forbidden":
        return t(
          "没有权限（403）—— 这次写操作被拒绝了。",
          "Not allowed (403) — the write was refused."
        );
      case "write_protected":
        return t(
          "写操作被后端拒绝了（write_protected）。",
          "The backend refused the write (write_protected)."
        );
      case "not_found":
        return t("后端没有这个资源（404）。", "The backend has no such resource (404).");
      case "conflict":
        return t("和后端已有的数据冲突（409）。", "Conflicts with data already on the backend (409).");
      case "invalid_request":
        return t("后端认为这个请求不合法（400）。", "The backend rejected the request as invalid (400).");
      case "internal_error":
        return t("后端内部错误（500）。", "Backend internal error (500).");
      default:
        return t("出了点问题。", "Something went wrong.");
    }
  })();
  const detail = err.serverMessage || (err.code ? "" : String(err.message || ""));
  return detail ? head + " " + detail : head;
}
