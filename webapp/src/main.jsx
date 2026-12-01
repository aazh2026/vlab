/* 应用入口。
 *
 * 挂载点 #app 与老页面一样 —— scripts/browser_check.js 等 E2E 脚本
 * 盯的就是这个 id，换架构不该换掉它。
 */
import React from "react";
import { createRoot } from "react-dom/client";
import { AppProvider } from "./state.jsx";
import { App } from "./App.jsx";
import "./styles.css";

const host = document.getElementById("app");
if (host) {
  createRoot(host).render(
    <React.StrictMode>
      <AppProvider>
        <App />
      </AppProvider>
    </React.StrictMode>,
  );
}

/* 构建指纹 —— 用来钉住「改了源码没重建」这个经典 bug。
 *
 * 打包时 esbuild 把 __VLAB_SRC_HASH__ 换成 webapp/src/** 的 sha256
 * （见 webapp/build.mjs）。scripts/check_site_artifacts.py 会重算同一个
 * 哈希，跟这里的值对不上就报错。CI 不装 node 也能查 —— 因为指纹是
 * 编进 bundle 里的，不是构建时才看的。
 */
window.VLAB_BUILD = {
  src_hash: typeof __VLAB_SRC_HASH__ === "undefined" ? "" : __VLAB_SRC_HASH__,
};
