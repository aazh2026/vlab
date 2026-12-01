#!/usr/bin/env node
/* vlab 前端构建 —— esbuild 打包 React 应用。
 *
 * 产物落在 **Python 包的 web 目录**（``src/vlab/web/``，入库）：
 *   app.js         —— 打包后的应用（含 React 运行时，不连 CDN）
 *   app.css        —— 样式
 *   BUILD_INFO.json —— { src_hash, esbuild, react }
 *
 * 为什么产物直接落在 ``src/vlab/web/``
 * ------------------------------------
 * ``pip install vlab`` 装出来的包必须自带前端（``vlab serve`` 起来就能看
 * 面板）。setuptools 的 package-data 只能收**包目录内**的文件，所以产物
 * 必须在 ``src/vlab/web/`` 里。构建脚本直接写过去，避免再抄一份到
 * ``webapp/dist/``（两份产物迟早漂移）。
 *
 * 为什么把 src_hash 写进去
 * -----------------------
 * 仓库里有一类 bug 叫「改了代码没重建」：源码动了，产物还是旧的，
 * 页面上看不出任何区别。Python 侧靠 ``scripts/check_site_artifacts.py``
 * 用指纹钉住 —— 它重算 ``webapp/src/**`` 的 sha256，跟 bundle 里嵌的
 * ``window.VLAB_BUILD.src_hash`` 对不上就**直接报错**，提示先跑
 * ``npm run build``。这比「构建期报错」更好：CI 不装 node 也能查。
 *
 * 哈希只覆盖 ``webapp/src/**``（按相对路径排序，路径与内容都进哈希），
 * 不覆盖 ``build.mjs`` —— 构建脚本本身变了由 CI 的
 * 「npm ci && npm run build && git diff --exit-code」兜底。
 *
 * 为什么 BUILD_INFO.json 里没有时间戳
 * ----------------------------------
 * 有了时间戳，每次构建都会产生一次 diff，CI 的 ``git diff --exit-code``
 * 就永远红。这个文件要能证明「**入库的 bundle 就是源码编出来的**」，
 * 所以它必须是**确定性**的：同样的源码 + 同样的工具链 ⇒ 同样的字节。
 */
import { build, context } from "esbuild";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = join(HERE, "src");
/** 产物目录 = Python 包的 web 目录（wheel 里随包发布）。 */
const OUT = join(HERE, "..", "src", "vlab", "web");
/** 壳页（源码在 src/index.html，构建时原样抄过去）。 */
const SHELL_SRC = join(SRC, "index.html");
const SHELL_OUT = join(OUT, "index.html");

/** 递归列出 src/ 下的文件（相对路径，已排序）。 */
function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir).sort()) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...walk(p));
    else out.push(relative(HERE, p).split(sep).join("/"));
  }
  return out.sort();
}

/** src/** 的内容指纹（与 scripts/check_site_artifacts.py 里的实现必须一致）。 */
export function srcHash() {
  const files = walk(SRC);
  const h = createHash("sha256");
  for (const rel of files) {
    h.update(rel);
    h.update("\0");
    h.update(readFileSync(join(HERE, rel)));
    h.update("\0");
  }
  return h.digest("hex");
}

const hash = srcHash();

if (!existsSync(OUT)) mkdirSync(OUT, { recursive: true });
if (!existsSync(SHELL_SRC)) {
  console.error("✗ 缺少壳页 " + SHELL_SRC);
  process.exit(1);
}

const options = {
  entryPoints: [join(SRC, "main.jsx")],
  bundle: true,
  format: "iife",
  target: ["es2019"],
  jsx: "automatic",
  minify: true,
  sourcemap: false,
  outfile: join(OUT, "app.js"),
  legalComments: "none",
  logLevel: "info",
  define: {
    "process.env.NODE_ENV": '"production"',
    __VLAB_SRC_HASH__: JSON.stringify(hash),
  },
};

if (process.argv.includes("--watch")) {
  const ctx = await context(options);
  await ctx.watch();
  console.log("watching…");
} else {
  await build(options);
  /* 壳页不进 bundle，但要跟产物放在一起（相对路径引用 app.js/app.css）。 */
  writeFileSync(SHELL_OUT, readFileSync(SHELL_SRC));
  const pkg = JSON.parse(readFileSync(join(HERE, "package.json"), "utf-8"));
  writeFileSync(
    join(OUT, "BUILD_INFO.json"),
    JSON.stringify(
      {
        src_hash: hash,
        esbuild: pkg.devDependencies.esbuild,
        react: pkg.dependencies.react,
        note: "本文件由 webapp/build.mjs 生成；src_hash 与 webapp/src/** 的内容绑定，源码变了必须重新 npm run build。刻意不含时间戳 —— CI 用 git diff --exit-code 证明入库的 bundle 可由源码复现。",
      },
      null,
      2,
    ) + "\n",
  );
  const kb = (n) => (statSync(join(OUT, n)).size / 1024).toFixed(1);
  console.log(`✓ 前端已打包：app.js ${kb("app.js")} KB · app.css ${kb("app.css")} KB · src_hash ${hash.slice(0, 16)}…`);
}
