# ADR-008：前端改用 React 组件化，依赖定位改为「本地优先 + Python 侧零第三方运行时依赖」

- 状态：已接受（用户 2026-12-01 拍板）
- 日期：2026-12-01
- 相关：[ADR-001](ADR-001-local-first.md)、[ADR-005](ADR-005-keep-investment-engine.md)、[迁移计划 §7](../architecture/MIGRATION_PLAN.md)

## 背景

Phase 6 之前，前端是**一个 HTML 文件里的两段原生 JS**：

- `src/vlab/web/index.html` —— 1860 行，其中 `<script>` 占 278–1858（1580 行）。
- 面板靠字符串拼接（`innerHTML = ...`）生成，改一个面板要在一大段模板字符串里找位置。
- 状态是一个全局对象 `S`，改动靠 `render()` 手工重绘；**漏一次 `render()` 就是"页面骗人"**——
  这个坑在迁移前的老实现里真实存在过（改权重不清 `S.sb.result`，结果区继续显示上一组数字）。

Phase 6 要加的不是一个面板，而是**四个新视图**（账本、导入中心、数据中心、设置）
外加 Dashboard 上的 Data Confidence 区。按老写法，`index.html` 会变成 3000 行以上的字符串拼接泥潭，
而每一次改动都要靠浏览器手测兜底。

同时有一条不能破的约束：**`src/vlab/web/sandbox.js` 是回测内核**，Python 与 JS 双引擎对拍
（`scripts/parity_check.js`，CI 里跑 6000+ 项断言）逐位比对着它。它必须保持**无框架纯模块**。

## 决策

1. **前端改用 React 19 + esbuild**（组件化 + 构建期打包）。运行时仍然是纯静态文件：
   `index.html` + `app.js` + `app.css`，不需要任何服务端渲染、不需要 Node 常驻进程。
2. **依赖定位正式修订**：从"零第三方依赖"改为「**本地优先 + Python 侧零第三方运行时依赖**」。
   - `pyproject.toml` 的 `dependencies = []` **不变** —— 装出来的 Python 包不引入任何第三方运行时依赖。
   - npm 依赖（`react` / `react-dom` / `esbuild`）只在**构建期**存在，是开发期依赖。
   - **npm install 成为构建前提**，这一点在 README、ADR-001 与本 ADR 里公开写明，不藏着。
3. **计算内核 `src/vlab/web/sandbox.js` 保持无框架纯模块**，一行不改。
   React 侧只经 `window.VLAB_SANDBOX` 这一个已存在的 UMD 入口调用它；
   `scripts/parity_check.js` 继续 `require()` 同一个文件，双引擎对拍口径不变。
4. **一次性整体迁移**：Dashboard / Ledger / 导入中心 / 数据中心 / 设置 全部迁到 React，
   页面上**不留两套 UI**（不做"渐进替换"）。
5. **保留同一套 DOM 契约**：`#app`、`.panel` / `.panel h2`、`#sandbox` / `#data` / `#prop` /
   `#selfcheck`、`#btn-sandbox` / `#btn-lang` / `#btn-rebuild`、`.sb-grid` / `.sb-asset` /
   `button.sb-run` / `.sb-out` / `.sb-msg.err`、`table.dt tbody tr`、`.meth`、
   `window.VLAB_STATE`（含 `sb.result.metrics.cagr` / `sb.mode` / `offline`）全部不变。
   **理由**：既有 E2E（`browser_check.js` / `mobile_check.js`）与 6376 项对拍是"陌生人视角"的守卫；
   换掉契约等于把这份守卫重写成"新代码符合新代码"。
6. **构建产物落在 `src/vlab/web/`**（`app.js` / `app.css` / `index.html` / `BUILD_INFO.json`），
   随 wheel 一起发布。**只有一份产物**，避免"源码一份、产物一份"漂移。
   理由：setuptools 的 package-data 只能收包目录内的文件 —— `pip install vlab` 装出来的包
   必须自带前端，否则 `vlab serve` 起来是个空壳。
7. **产物可复现性有两道锁**：
   - `BUILD_INFO.json` **刻意不含时间戳**（只含 `src_hash` / `esbuild` / `react` / `note`）。
     含时间戳则每次构建都产生 diff，"入库产物可由源码复现"这条就永远证明不了。
   - CI 新增 `frontend-build` job：`npm ci && npm run build && git diff --exit-code`，
     在干净机器上重跑构建，产物必须一字不差。
8. **前端指纹编进 bundle**：`window.VLAB_BUILD.src_hash` = `webapp/src/**` 的 sha256。
   `scripts/check_site_artifacts.py` 在**不装 node** 的 CI 里重算哈希并比对 ——
   专门防"改了 React 源码忘了重新打包"（那种漂移会让 Python 侧全绿而前端停在旧版本）。
9. **报告读取改成运行时降级**：`api/report` → `report.json` → `data.js`（惰性注入）。
   以前靠 `build_site.py` 在构建期把 HTML 里的 `fetch("api/report"` 字符串替换成
   `fetch("report.json"` —— 那段逻辑进了 minify 过的 bundle 之后，构建期字符串替换太脆。
10. **前端不得直接访问外部行情供应商**（沿用 [ADR-001](ADR-001-local-first.md) 的约束）：
    行情只能来自本地 `market.js` 或本地 API。

## 理由

- **组件化是这次迁移的真正目的**：Phase 6 要加四个视图，原生字符串拼接撑不住，
  而 React 的组件边界 + 单一状态源（`webapp/src/state.jsx` 的 reducer）直接消掉
  "漏一次 `render()`"这一类 bug。
- **零依赖承诺没有被撕毁，只是被精确化**：这条承诺真正要保护的是**用户装包后的运行时**，
  而不是"仓库里没有 node_modules"。Python 侧 `dependencies = []` 一字未改，
  CI 的 `package` job 仍在校验这一点。含糊地说"零依赖"反而会让承诺无法验证。
- **沙盒内核不能被框架污染**：内核被对拍逐位验证，任何"顺手重构"都会让对拍失去意义。
  把它钉在框架之外，对拍就还是那份对拍。
- **DOM 契约是资产不是负担**：它把 E2E 从"针对某个实现"变成"针对用户看到的东西"。
- **产物可复现必须可验证**：光有指纹不够 —— 指纹只能证明"源码 ↔ 产物对得上"，
  另一半是"干净机器上重跑构建结果一致"，那是 CI job 的职责。

## 后果

### 正面

- 前端代码量从"一个 1860 行的 HTML"变成十几个职责单一的组件。
- 状态有单一来源（reducer），"改了数据忘了重绘"这类 bug 从结构上被消除。
- Python 包仍然零第三方运行时依赖；装完即用。
- 前端产物可复现、可校验、可追溯到源码哈希。

### 负面 / 代价（必须正视）

- **构建需要 Node**：从 `git clone` 到 `vlab serve` 之间多了一步 `npm install && npm run build`。
  对只想跑回测的 Python 用户是**新增摩擦** —— 因此 wheel 里直接带已构建好的前端，
  `pip install vlab` 的人**不需要 Node**。
- **bundle 体积变大**：React + ReactDOM 运行时约 130 KB（minify 后），加上业务代码，
  `app.js` 约 350 KB（老实现内联在 HTML 里，gzip 后差距没有这么刺眼）。
- **多一份构建产物入库**：`src/vlab/web/app.js` 等必须与源码同一 commit 提交，
  CI 用 `git diff --exit-code` 守住。
- **前端不再是"看一眼就能改"**：改前端要会 JSX；要改内核（`sandbox.js`）仍是纯 JS。
- **React 19 要求较新的构建环境**：本仓库固定 esbuild 0.28.2 / React 19.3.1，
  `engines.node >= 20`。

### 未决 / 后续

- 前端 bundle 的长期缓存策略（`app.js` 改名带哈希）留到 Phase 7 发布加固时定。

## 被否决的方案

| 方案 | 否决理由 |
|---|---|
| 保持原生 JS，用模板字符串硬撑四个新视图 | 这正是 Phase 6 要解决的问题本身；1860 行已经证明它撑不住第二个视图 |
| 渐进替换（先 React 一部分、老页面留一部分） | 页面上留两套 UI = 两套状态、两套 DOM 契约、E2E 要同时守两套；用户明确要"不留两套 UI" |
| 用 Vue / Svelte 等其他框架 | 没有额外理由；React 生态与本项目已有的 node CI 环境匹配，改哪个成本一样 |
| 引入后端模板渲染（SSR） | 违背本地优先的"纯静态可双击打开"承诺，且把运行形态复杂化 |
| 把 `sandbox.js` 也改成 React 组件 | 内核被双引擎对拍逐位验证；框架化会让对拍失去意义 |
| 前端也引入运行时依赖（npm 包直出、不打包） | 静态站要能离线双击打开；运行时依赖要么打包，要么依赖 CDN —— CDN 已被 `verify_site.py` 禁止 |

## 与其他 ADR 的关系

- [ADR-001](ADR-001-local-first.md) 决策 4（零第三方运行时依赖）由本 ADR 修订为
  "Python 侧零第三方运行时依赖"；其余各条（不引入云服务、数据自持、完整导出）不受影响。
- [ADR-005](ADR-005-keep-investment-engine.md) 说"保留自己的投资引擎"——
  本 ADR 补一句：**引擎既不依赖框架，也不依赖构建链**。
- [ADR-007](ADR-007-localhost-default.md) 管的是"服务默认不对外暴露"；
  React 化之后，CORS 同源与本地 token 仍然照旧执行 —— 换了前端不改安全边界。
