import { build } from "esbuild";
import { createHash } from "node:crypto";
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = dirname(fileURLToPath(import.meta.url));
const WEBAPP_DIR = join(ROOT, "webapp");
const SRC = join(WEBAPP_DIR, "src");
const OUT = join(ROOT, "public");
const DOCS = join(ROOT, "docs");

function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir).sort()) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...walk(p));
    else out.push(relative(WEBAPP_DIR, p).split(sep).join("/"));
  }
  return out.sort();
}

function srcHash() {
  const files = walk(SRC);
  const h = createHash("sha256");
  for (const rel of files) {
    h.update(rel);
    h.update("\0");
    h.update(readFileSync(join(WEBAPP_DIR, rel)));
    h.update("\0");
  }
  return h.digest("hex");
}

if (!existsSync(OUT)) mkdirSync(OUT, { recursive: true });

const hash = srcHash();

await build({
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
});

copyFileSync(join(SRC, "index.html"), join(OUT, "index.html"));

for (const asset of ["sandbox.js", "market.js", "report.json", "data.js"]) {
  const srcFile = join(DOCS, asset);
  if (existsSync(srcFile)) {
    copyFileSync(srcFile, join(OUT, asset));
  }
}

const pkg = JSON.parse(readFileSync(join(ROOT, "package.json"), "utf-8"));
writeFileSync(
  join(OUT, "BUILD_INFO.json"),
  JSON.stringify(
    {
      src_hash: hash,
      esbuild: pkg.devDependencies.esbuild,
      react: pkg.dependencies.react,
    },
    null,
    2,
  ) + "\n",
);

console.log(`Built vlab frontend into public/ (src_hash ${hash.slice(0, 16)})`);
