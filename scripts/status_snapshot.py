#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""刷新 ``docs/GROWTH.md`` 里的「当前状态」块 —— 外部事实不该手抄。

为什么要有这个脚本
------------------
``docs/GROWTH.md`` 顶部写着 star 数、仓库流量、最新 Release、五个收录 PR
的状态。这些数字以前是**手抄进去的快照**，抄完就不再变 —— 于是它会同时
变成两种东西：过期的记录，和看起来像现状的错觉。

这与本项目治的病是同一种：回测数字手抄一次就开始说谎，外部状态手抄一次
就开始骗自己。区别只在于一个是数字，一个是事实。

所以这里把它变成**一次命令重新量一遍**::

    python3 scripts/status_snapshot.py            # 重新量并写回 GROWTH.md
    python3 scripts/status_snapshot.py --check    # 只检查；不一致则退出码 1
    python3 scripts/status_snapshot.py --local-only   # 只刷新测试数（不联网）
    python3 scripts/status_snapshot.py --offline snapshot.json  # 用存档重放

只读
----
本脚本只调用 GitHub 的 **GET** 接口（``gh api`` 或 ``urllib`` + token），
不写任何东西到 GitHub 上。流量统计需要仓库管理权限，缺权限时那一行会
如实写"不可用"，而不是编一个数字。

CI 不跑它
---------
外部状态需要网络与凭据，CI 跑它只会制造假红。渲染逻辑本身由
``tests/test_docs.py`` 用固定样本覆盖。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GROWTH = os.path.join(ROOT, "docs", "GROWTH.md")

REPO = "aazh2026/vlab"
STAR_TARGET = 100

#: 收录 PR（``docs/GROWTH.md`` 的表格里列的就是这五个）
PRS = [
    ("wilsonfreitas/awesome-quant", 1081),
    ("thuquant/awesome-quant", 131),
    ("jobbole/awesome-python-cn", 150),
    ("AI4Finance-Foundation/Awesome_AI4Finance", 72),
    ("georgezouq/awesome-ai-in-finance", 402),
]

BLOCK_NAME = "status"
START = "<!-- vlab:%s:start -->" % BLOCK_NAME
END = "<!-- vlab:%s:end -->" % BLOCK_NAME


# --------------------------------------------------------------------------
# 取数：只读
# --------------------------------------------------------------------------
def _gh_api(path: str) -> Optional[Dict]:
    """用 ``gh`` CLI 取一个 JSON 端点；取不到就返回 ``None``。"""
    try:
        out = subprocess.run(["gh", "api", path], capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return json.loads(out.stdout)
    except ValueError:
        return None


def _token_api(path: str, token: str) -> Optional[Dict]:
    """没有 ``gh`` 时退回 urllib + ``GITHUB_TOKEN``。"""
    url = "https://api.github.com/" + path.lstrip("/")
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "vlab-status-snapshot",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, OSError):
        return None


def _api(path: str) -> Optional[Dict]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        data = _token_api(path, token)
        if data is not None:
            return data
    return _gh_api(path)


def run_tests() -> Dict:
    """数一共有多少个测试，并实跑一遍看是不是全绿。

    ``docs/GROWTH.md`` 里那句"182 个，全绿"以前是手抄的 —— 手抄的"全绿"
    尤其可疑，因为它只会在有人真跑过的时候才是真的。这里直接跑一遍。
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = (os.path.join(ROOT, "src") + os.pathsep
                          + env.get("PYTHONPATH", ""))
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            cwd=ROOT, capture_output=True, text=True, env=env, timeout=1800)
    except (OSError, subprocess.SubprocessError):
        return {"count": None, "ok": None, "detail": "跑不起来"}
    m = re.search(r"Ran (\d+) tests?", proc.stderr or proc.stdout or "")
    count = int(m.group(1)) if m else None
    ok = (proc.returncode == 0)
    detail = "全绿" if ok else "有失败"
    if not ok:
        for line in (proc.stderr or "").splitlines():
            if line.startswith(("FAIL:", "ERROR:")):
                detail += "：" + line
                break
    return {"count": count, "ok": ok, "detail": detail}


def gather(repo: str = REPO, with_tests: bool = True) -> Dict:
    """量一遍仓库的外部状态。取不到的字段留 ``None``，不猜。"""
    snap: Dict = {"repo": repo, "star_target": STAR_TARGET,
                  "measured_at": None, "stars": None, "forks": None,
                  "watchers": None, "traffic": None, "release": None,
                  "prs": [], "tests": None}

    meta = _api("repos/" + repo)
    if meta:
        snap["stars"] = meta.get("stargazers_count")
        snap["forks"] = meta.get("forks_count")
        snap["watchers"] = meta.get("subscribers_count")

    rel = _api("repos/" + repo + "/releases/latest")
    if rel:
        snap["release"] = {"tag": rel.get("tag_name"),
                           "published_at": (rel.get("published_at") or "")[:10]}

    views = _api("repos/" + repo + "/traffic/views")
    if views and isinstance(views.get("count"), int):
        snap["traffic"] = {"count": views["count"],
                           "uniques": views.get("uniques")}

    for owner_repo, number in PRS:
        pr = _api("repos/%s/pulls/%d" % (owner_repo, number))
        if not pr:
            continue
        snap["prs"].append({
            "repo": owner_repo, "number": number,
            "state": pr.get("state"), "merged": bool(pr.get("merged")),
            "updated_at": (pr.get("updated_at") or "")[:10],
        })
    if with_tests:
        snap["tests"] = run_tests()
    return snap


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------
def _fmt_date(value: Optional[str]) -> str:
    return value or "—"


def _test_line(tests: Optional[Dict]) -> str:
    """测试那一行 —— 数字是跑出来的，"全绿"也是跑出来的。"""
    if not tests or tests.get("count") is None:
        return "- 测试：**%s**（跑不起来）" % ((tests or {}).get("detail") or "—")
    return ("- 测试：**%d 个**（CI 覆盖 Python 3.9–3.12；本地实跑%s）"
            % (tests["count"], tests.get("detail") or "已跑"))


def render(snap: Dict) -> str:
    """把快照渲染成 ``docs/GROWTH.md`` 里那一段。"""
    lines: List[str] = []

    stars = snap.get("stars")
    star_txt = "**%s**（目标 %d）" % (stars if stars is not None else "—",
                                     snap.get("star_target", STAR_TARGET))
    extra = []
    if snap.get("forks") is not None:
        extra.append("Fork %d" % snap["forks"])
    if snap.get("watchers") is not None:
        extra.append("Watch %d" % snap["watchers"])
    if extra:
        star_txt += " · " + " · ".join(extra)
    lines.append("- Star：%s" % star_txt)

    tests = snap.get("tests")
    lines.append(_test_line(tests))

    rel = snap.get("release")
    if rel:
        lines.append("- Release：%s（发布于 %s）"
                     % (rel.get("tag"), _fmt_date(rel.get("published_at"))))
    else:
        lines.append("- Release：查不到（接口不可用或还没有 release）")

    traffic = snap.get("traffic")
    if traffic:
        lines.append("- 仓库流量（GitHub 统计窗口）：%d 次访问 / %d uniques"
                     % (traffic["count"], traffic.get("uniques") or 0))
    else:
        lines.append("- 仓库流量：**查不到** —— 该端点需要仓库管理权限，"
                     "这里不编数字")

    prs = snap.get("prs") or []
    if prs:
        merged = [p for p in prs if p.get("merged")]
        opened = [p for p in prs if p.get("state") == "open"]
        latest = max((p.get("updated_at") or "" for p in prs), default="")
        if merged:
            lines.append("- 收录 PR：%d 个已合并 / %d 个待合并"
                         % (len(merged), len(prs) - len(merged)))
        elif opened:
            lines.append("- 收录 PR：%d 个全部 OPEN 未合并（最近更新 %s）"
                         % (len(opened), _fmt_date(latest)))
        else:
            lines.append("- 收录 PR：%d 个，状态未知" % len(prs))
    else:
        lines.append("- 收录 PR：查不到（接口不可用）")

    return "\n".join(lines)


# --------------------------------------------------------------------------
# 写回
# --------------------------------------------------------------------------
def replace_block(text: str, body: str) -> str:
    """把 ``START`` / ``END`` 之间的内容换掉；标记本身保留。"""
    if START not in text or END not in text:
        raise SystemExit(
            "docs/GROWTH.md 里找不到 %s / %s 标记块" % (START, END))
    head, _, rest = text.partition(START)
    _, _, tail = rest.partition(END)
    return head + START + "\n" + body + "\n" + END + tail


#: 「- 测试：…」这一行（测试数是本仓库自己的事实，不需要联网）
TEST_LINE_RE = re.compile(r"^- 测试：.*$", re.M)


def patch_test_line(text: str, tests: Optional[Dict]) -> str:
    """只改测试那一行 —— 不联网也能刷新。"""
    if not tests or tests.get("count") is None:
        raise SystemExit("没数出测试数量，不动 GROWTH.md")
    if not TEST_LINE_RE.search(text):
        raise SystemExit("docs/GROWTH.md 里找不到「- 测试：」这一行")
    return TEST_LINE_RE.sub(lambda _m: _test_line(tests), text, count=1)


def main(argv: List[str]) -> int:
    check = "--check" in argv
    local_only = "--local-only" in argv
    offline = None
    if "--offline" in argv:
        idx = argv.index("--offline")
        if idx + 1 >= len(argv):
            raise SystemExit("--offline 后面要跟一个快照 JSON 文件")
        offline = argv[idx + 1]

    if offline:
        with open(offline, encoding="utf-8") as fh:
            snap = json.load(fh)
    elif local_only:
        snap = {"tests": run_tests()}
    else:
        snap = gather(with_tests="--no-tests" not in argv)

    body = render(snap)
    with open(GROWTH, encoding="utf-8") as fh:
        text = fh.read()
    if local_only:
        new_text = patch_test_line(text, snap.get("tests"))
    else:
        new_text = replace_block(text, body)

    if check:
        if new_text != text:
            hint = ("`python3 scripts/status_snapshot.py --local-only`"
                    if local_only else "`python3 scripts/status_snapshot.py`")
            sys.stderr.write("docs/GROWTH.md 的「当前状态」块已经过期 —— "
                             "跑 %s 更新。\n" % hint)
            return 1
        sys.stdout.write("✓ docs/GROWTH.md 的当前状态块是最新的\n")
        return 0

    if new_text != text:
        with open(GROWTH, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        sys.stdout.write("↻ 已更新 docs/GROWTH.md 的当前状态块\n")
    else:
        sys.stdout.write("✓ docs/GROWTH.md 的当前状态块已经是最新的\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
