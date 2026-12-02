# -*- coding: utf-8 -*-
"""行情数据抓取 / Market data fetching.

数据源优先级
------------
============  ==========================  ==================================
优先级        源                          说明
============  ==========================  ==================================
1            腾讯 ``web.ifzq.gtimg.cn``   A 股 ETF / 指数 / 美股 / 港股，免费稳定
2            新浪 ``finance.sina.com.cn``  美股全历史、A 股备用
3            Yahoo Finance                兜底（实测常被限流）
============  ==========================  ==================================

所有数据落地为 JSON 缓存于 ``data/``，之后完全离线运行。

**缓存的两道闸**（在 ``infrastructure/market_data/cache.py``）
------------------------------------------------------
1. **原子写**：先写临时文件再 ``os.replace`` —— 写到一半被杀，磁盘上
   留下的还是完整的旧文件，不会变成半截 JSON。
2. **覆盖闸**：缓存**永远不许变短**。新的数据按日期并进去（旧值优先），
   一个刚出故障的源返回 4000 行，也截不断 6514 行的历史。

**数据质量说明**
----------------
* 美股标的返回的是**原始价格**，不含股息再投资。引擎按固定年化分红率
  做近似调整（见 ``engine.apply_dividend_approx``），这是**近似而非精确**，
  会略微高估美股长周期收益。
* 腾讯分页单次上限约 800 条，抓取函数会自动向前翻页拼接。
* 若上游限流（WAF），抓取会失败并回退到缓存，不会产生半截数据。
* 缓存里保存的是**抓下来的原始行**：脏数据（前复权伪影）也留着，
  清洗只发生在读入口与落地层（逐行打质量标签）。
  以前这里会把清洗后的结果写回缓存 —— 那等于把那段历史悄悄删掉。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from typing import List, Optional, Tuple

from .infrastructure.market_data.cache import (
    CacheOutcome,
    coverage_of,
    read_cache,
    save_cache,
)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

DEFAULT_START = "2001-01-01"
DEFAULT_END = "2099-12-31"

#: 行情代码里允许出现的字符。
#:
#: 代码最后会变成**落盘的文件名**（``data/<key>.json``），所以这个白名单
#: 不是洁癖，是防路径穿越：只要没有 ``/``、没有 ``..``、没有空字节，
#: 代码就不可能跑到 ``data/`` 外面去。以前这里是
#: ``symbol.replace(":", "_").replace(".", "_")`` —— ``.`` 被换掉了，
#: ``/`` 却留着，``../../evil`` 就能把文件写到别处去。
#:
#: 合法代码长这样：``sh510300`` / ``usSPY.OQ`` / ``ixsh000300`` /
#: ``fx_usdcny`` / ``CNY=X``（Yahoo 的写法）。
SYMBOL_CHARS = set(
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "_.-=:"
)

#: 代码长度上限（够用了：真实代码最长 8 个字符）。
SYMBOL_MAX_LEN = 32


def cache_key(symbol: str) -> str:
    """把行情代码变成缓存文件名（不含扩展名）。

    非法代码直接报错 —— **不**悄悄改写成别的东西。一个带 ``/`` 的代码
    在这里就该被挡住，而不是写到 ``data/`` 外面去。
    """
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("行情代码不能为空")
    symbol = symbol.strip()
    if len(symbol) > SYMBOL_MAX_LEN:
        raise ValueError("行情代码过长（上限 %d 个字符）" % SYMBOL_MAX_LEN)
    bad = sorted(set(symbol) - SYMBOL_CHARS)
    if bad:
        raise ValueError("行情代码含非法字符：%s" % " ".join(bad))
    if set(symbol) <= set(".-"):
        raise ValueError("行情代码不能只由点号组成")
    return symbol.replace(":", "_").replace(".", "_")


def _curl(url: str, referer: Optional[str] = None) -> str:
    # -L 跟随重定向：frankfurter 等源会 301 到最终地址，
    # 不跟随就会拿到一段 HTML 而不是 JSON。
    cmd = ["curl", "-sL", "-m", "25", "-A", UA]
    if referer:
        cmd += ["-H", "Referer: " + referer]
    cmd.append(url)
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=40).stdout
    except Exception:
        return ""


def _rows_to_records(rows) -> List[dict]:
    out: List[dict] = []
    for r in rows or []:
        try:
            out.append({
                "d": r[0],
                "o": float(r[1]), "c": float(r[2]),
                "h": float(r[3]), "l": float(r[4]), "v": float(r[5]),
            })
        except Exception:
            continue
    return out


# --------------------------------------------------------------------------
# 各数据源
# --------------------------------------------------------------------------
def tencent_ashare(sym: str, start: str = DEFAULT_START,
                   end: str = DEFAULT_END) -> List[dict]:
    """A 股 ETF / 股票前复权日线，自动向前分页。"""
    out: List[dict] = []
    end_date = end
    for _ in range(14):
        url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,%s,800,qfq"
               % (sym, end_date))
        try:
            d = json.loads(_curl(url)).get("data", {})
        except Exception:
            break
        node = d.get(sym) or {}
        batch = _rows_to_records(node.get("qfqday") or node.get("day") or [])
        if not batch:
            break
        out.extend(batch)
        earliest = batch[0]["d"]
        if earliest <= start:
            break
        end_date = earliest
        time.sleep(0.4)
    return _dedupe(out, start)


def tencent_index(sym: str, start: str = DEFAULT_START,
                  end: str = DEFAULT_END) -> List[dict]:
    """指数日线（无复权），自动向前分页。"""
    out: List[dict] = []
    end_date = None
    for _ in range(14):
        url = ("https://web.ifzq.gtimg.cn/appstock/app/kline/kline?param=%s,day,,%s,800"
               % (sym, end_date or ""))
        try:
            d = json.loads(_curl(url)).get("data", {})
        except Exception:
            break
        node = d.get(sym) or {}
        batch = _rows_to_records(node.get("day") or [])
        if not batch:
            break
        out.extend(batch)
        earliest = batch[0]["d"]
        if earliest <= start:
            break
        end_date = earliest
        time.sleep(0.4)
    return _dedupe(out, start)


def tencent_us(sym: str, start: str = DEFAULT_START,
               end: str = DEFAULT_END) -> List[dict]:
    """美股前复权日线。"""
    url = ("https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get?param=%s,day,,,4000,qfq" % sym)
    try:
        d = json.loads(_curl(url)).get("data", {})
    except Exception:
        return []
    node = d.get(sym) or {}
    return _dedupe(_rows_to_records(node.get("qfqday") or node.get("day") or []), start)


def sina_us(sym: str, start: str = DEFAULT_START,
            end: str = DEFAULT_END) -> List[dict]:
    """新浪美股全历史日线（symbol 不带交易所后缀，如 ``GLD``）。"""
    url = ("https://stock.finance.sina.com.cn/usstock/api/jsonp.php/x/US_MinKService.getDailyK"
           "?symbol=%s&___qn=3" % sym)
    raw = _curl(url, "https://finance.sina.com.cn")
    i, j = raw.find("("), raw.rfind(")")
    if i < 0 or j < 0:
        return []
    try:
        d = json.loads(raw[i + 1:j])
    except Exception:
        return []
    out: List[dict] = []
    for x in d:
        try:
            out.append({
                "d": x["d"], "o": float(x["o"]), "c": float(x["c"]),
                "h": float(x["h"]), "l": float(x["l"]), "v": float(x["v"]),
            })
        except Exception:
            continue
    return _dedupe(out, start)


def sina_cn(sym: str, start: str = DEFAULT_START,
            end: str = DEFAULT_END) -> List[dict]:
    """新浪 A 股日线（备用源）。"""
    url = ("https://quotes.sina.cn/cn/api/openapi.php/CN_MarketDataService.getKLineData"
           "?symbol=%s&scale=240&ma=no&datalen=3000" % sym)
    raw = _curl(url, "https://finance.sina.com.cn")
    try:
        d = json.loads(raw)["result"]["data"]
    except Exception:
        return []
    out = []
    for x in d:
        try:
            out.append({
                "d": x["day"], "o": float(x["open"]), "c": float(x["close"]),
                "h": float(x["high"]), "l": float(x["low"]), "v": float(x["volume"]),
            })
        except Exception:
            continue
    return _dedupe(out, start)



# --------------------------------------------------------------------------
# 汇率（USD -> CNY）
# --------------------------------------------------------------------------

def frankfurter_fx(start: str = DEFAULT_START, end: str = DEFAULT_END) -> List[dict]:
    """抓取 ECB 参考汇率 USD/CNY（frankfurter.app）。

    为什么不只靠 Yahoo：Yahoo 的 chart 接口在 CI 机房 IP 上会返回
    429 "Too Many Requests"，导致每日刷新失败（实测 2026-11-26）。
    frankfurter 无需 API key、无明显限流，且历史可回溯到 1999 年。

    注意：ECB 参考汇率只在**工作日**更新，因此这个序列在周末与
    节假日是平的 —— 这与真实的离岸汇率（CNY=X）略有差异，
    但用于把美元资产折算成人民币口径是标准做法。
    """
    url = ("https://api.frankfurter.app/%s..%s?from=USD&to=CNY"
           % (start, end))
    try:
        d = json.loads(_curl(url))
        rates = d.get("rates") or {}
    except Exception:
        return []
    out: List[dict] = []
    for day in sorted(rates):
        try:
            c = float(rates[day]["CNY"])
        except Exception:
            continue
        out.append({"d": day, "o": c, "c": c, "h": c, "l": c, "v": 0.0})
    return out


def yahoo_fx(symbol: str = "CNY=X", start: str = DEFAULT_START,
             end: str = DEFAULT_END) -> List[dict]:
    """抓取汇率日线（Yahoo Finance chart API）。

    ``symbol`` 用 Yahoo 的写法：``CNY=X`` 表示 1 美元 = X 人民币。
    Yahoo 的 chart 接口需要 Unix 时间戳，这里做一次换算。
    """
    import calendar
    import datetime as _dt

    def _ts(d: str) -> int:
        y, m, dd = int(d[:4]), int(d[5:7]), int(d[8:10])
        return calendar.timegm(_dt.datetime(y, m, dd).timetuple())

    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s"
           "?period1=%d&period2=%d&interval=1d"
           % (symbol, _ts(start), _ts(end)))
    # Yahoo 会对短时间内的重复请求返回 429 / "Too Many Requests"。
    # 退避重试，而不是直接放弃 —— 汇率是 USD 资产能否正确换算的前提。
    node = None
    for attempt in range(4):
        raw = _curl(url)
        if "Too Many Requests" in raw[:64] or raw.strip() == "":
            time.sleep(2.0 * (attempt + 1))
            continue
        try:
            node = json.loads(raw)["chart"]["result"][0]
            break
        except Exception:
            time.sleep(1.0 * (attempt + 1))
    if node is None:
        return []
    # Yahoo 的 chart 响应里，时间戳与收盘价**分居两地**：
    # 时间戳在 result[0].timestamp，收盘价在
    # result[0].indicators.quote[0].close。
    #
    # 这里曾经直接引用了从未定义的 ``ts`` / ``closes``，于是这个兜底源
    # **一次都没跑通过**：抛 NameError，被上层吞成"抓取失败"，汇率就悄悄
    # 没了 —— 而"美元资产已折算成人民币"这句话还写在报告里。
    ts = node.get("timestamp") or []
    quote = ((node.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    out: List[dict] = []
    for t, c in zip(ts, closes):
        if c is None:
            continue
        try:
            day = _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%d")
            out.append({"d": day, "o": float(c), "c": float(c),
                        "h": float(c), "l": float(c), "v": 0.0})
        except Exception:
            continue
    return _dedupe(out, start)


def fetch_fx(data_dir: str, start: str = DEFAULT_START,
             end: str = DEFAULT_END, force: bool = False) -> List[dict]:
    """抓取并缓存 USDCNY 汇率（``fx_usdcny.json``）。

    **来源要被记下来。** 汇率有两个源（ECB 参考汇率 / Yahoo），
    两者数字不同、性格也不同（ECB 只在工作日更新）。文档里那句
    "汇率来自哪里"曾经一直写死成 Yahoo —— 而实际抓的是 ECB。
    写死的来源和真实数据对不上，比不写更糟：读者会照着它去核对，
    核对不上就以为数据有问题。

    所以抓取时把来源写进 ``fx_usdcny_meta.json``，让文档里的那句话
    是**算出来的**。
    """
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "fx_usdcny.json")
    if not force and os.path.exists(path):
        cached = read_cache(path)
        if cached:
            return sanitize_rows(cached)
    # 主源：frankfurter（ECB 参考汇率，CI 机房 IP 不会 429）
    rows = frankfurter_fx(start, end)
    source = "ecb"
    # 兜底：Yahoo
    if len(rows) < 200:
        rows = yahoo_fx("CNY=X", start, end)
        source = "yahoo" if rows else "none"
    if rows:
        rows.sort(key=lambda x: x["d"])
        # 缓存闸：原子写 + 覆盖闸（缓存永远不许变短）。
        # 缓存里存**原始行** —— 汇率序列也要能追到"当初抓到的就是这些"。
        outcome = save_cache(path, rows)
        usable = sanitize_rows(outcome.rows)
        _write_fx_meta(data_dir, source, len(usable), start, end)
        return usable
    return rows


def _write_fx_meta(data_dir: str, source: str, n_points: int,
                   start: str, end: str) -> None:
    """记录汇率序列的来源（供报告与文档现算那句声明）。"""
    meta = {
        "source": source,
        "n_points": n_points,
        "requested_start": start,
        "requested_end": end,
    }
    try:
        with open(os.path.join(data_dir, "fx_usdcny_meta.json"), "w") as f:
            json.dump(meta, f)
    except OSError:
        pass

def _dedupe(rows: List[dict], start: str) -> List[dict]:
    seen = {r["d"]: r for r in rows}
    res = [seen[k] for k in sorted(seen)]
    return [r for r in res if r["d"] >= start]


def sanitize_rows(rows: List[dict]) -> List[dict]:
    """丢掉前复权后出现**负价/零价**或**不可能跳变**的脏数据段。

    腾讯的「前复权」序列在分红/拆分历史上会算出负价格 —— 红利 ETF 在 2008
    年的前复权收盘价一度是 -0.1；有时也会出现一天涨跌 300% 的复权伪影。
    这类数据进入回测会让净值曲线失真（比缺数据更糟），所以这里把脏段之前
    的整段历史丢掉，只保留干净的后半段。

    保留后段而不是就地填前值：填前值等于凭空造出一段"没涨没跌"的行情，
    那是本项目最讨厌的那种谎话。

    具体规则与 ``vlab.engine._sanitize_rows`` 完全一致（入口防线在那边，
    这里是抓取时的那一道），所以走同一份实现，不会两处口径漂移。
    """
    from .engine import _sanitize_rows

    return _sanitize_rows(rows)


# --------------------------------------------------------------------------
# 统一入口
# --------------------------------------------------------------------------
def fetch(symbol: str, data_dir: str, start: str = DEFAULT_START,
          end: str = DEFAULT_END, use_cache: bool = True,
          force: bool = False) -> List[dict]:
    """抓取并缓存单个标的的日线。

    ``symbol`` 命名约定::

        sh510300   A 股 ETF / 股票
        ixsh000300 指数
        usSPY.OQ   美股（新浪优先，腾讯兜底）
        hkHSI      港股
    """
    rows, _outcome = fetch_with_outcome(
        symbol, data_dir, start=start, end=end, use_cache=use_cache, force=force
    )
    return rows


def fetch_with_outcome(symbol: str, data_dir: str, start: str = DEFAULT_START,
                       end: str = DEFAULT_END, use_cache: bool = True,
                       force: bool = False) -> Tuple[List[dict], CacheOutcome]:
    """抓取并缓存单个标的的日线，返回 ``(可用序列, 缓存结果)``。

    三条规矩
    --------
    1. **缓存里存原始行。** 脏数据（前复权伪影）也留着 —— 清洗只发生在
       读入口（``engine.load_series``）与落地层（逐行打质量标签）。
       以前这里会把清洗后的结果**写回缓存**，等于把那段历史悄悄删掉：
       磁盘上没了，报告里只剩一个"丢了 N 天"的数字。
    2. **缓存永远不许变短。** 新的数据按日期并进去（旧值优先），
       短历史覆盖不了长历史 —— 详见 ``infrastructure.market_data.cache``。
    3. **写盘是原子的。** 写到一半被杀，磁盘上留下的还是完整的旧文件。
    """
    os.makedirs(data_dir, exist_ok=True)
    key = cache_key(symbol)
    path = os.path.join(data_dir, key + ".json")
    if use_cache and not force and os.path.exists(path):
        cached = read_cache(path)
        if cached:
            usable = sanitize_rows(cached)
            coverage = coverage_of(cached)
            return usable, CacheOutcome(
                written=False,
                refused=False,
                reason="cache_hit",
                detail="命中缓存：%d 行原始，可用 %d 行（%s）。"
                       % (len(cached), len(usable),
                          coverage.first and "%s → %s" % (coverage.first, coverage.last)
                          or "无日期"),
                added=0,
                rows=cached,
                coverage_before=coverage,
                coverage_after=coverage,
            )

    rows: List[dict] = []
    try:
        if symbol in ("fx_usdcny", "USDCNY", "fxusdcny"):
            rows = frankfurter_fx(start, end)
            if len(rows) < 200:
                rows = yahoo_fx("CNY=X", start, end)
        elif symbol.startswith("ix"):
            rows = tencent_index(symbol[2:], start, end)
        elif symbol.startswith("us"):
            name = symbol[2:].split(".")[0]
            rows = sina_us(name, start, end)
            if len(rows) < 500:
                rows = tencent_us(symbol, start, end) or rows
        elif symbol.startswith("hk"):
            url = ("https://web.ifzq.gtimg.cn/appstock/app/hkfqkline/get?param=%s,day,,,4000,qfq"
                   % symbol)
            try:
                d = json.loads(_curl(url)).get("data", {})
                node = d.get(symbol) or {}
                rows = _dedupe(_rows_to_records(node.get("qfqday") or node.get("day") or []), start)
            except Exception:
                rows = []
        else:
            rows = tencent_ashare(symbol, start, end)
            if len(rows) < 200:
                rows = sina_cn(symbol, start, end) or rows
    except Exception:
        rows = []

    if not rows:
        # 抓取失败：**不动缓存**。旧数据比没有数据强。
        coverage = coverage_of(read_cache(path))
        return [], CacheOutcome(
            written=False,
            refused=False,
            reason="no_rows",
            detail="没有抓到数据，缓存保持原样。",
            added=0,
            rows=read_cache(path),
            coverage_before=coverage,
            coverage_after=coverage,
        )

    rows.sort(key=lambda x: x["d"])
    outcome = save_cache(path, rows)
    return sanitize_rows(outcome.rows), outcome
