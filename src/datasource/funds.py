"""天天基金：场外指数基金净值与基金分类（重试 + 本地缓存）。

- 净值：fund.eastmoney.com/Data/Fund_JJJZ_Data.aspx（全量开放式基金，含 QDII）
- 分类：fund.eastmoney.com/js/fundcode_search.js（指数型-*）
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests

NAV_URL = "https://fund.eastmoney.com/Data/Fund_JJJZ_Data.aspx"
TYPES_URL = "https://fund.eastmoney.com/js/fundcode_search.js"
HEADERS = {"User-Agent": "Mozilla/5.0",
           "Referer": "https://fund.eastmoney.com/fund.html"}
CACHE_TTL_SECONDS = 6 * 3600


def _num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def parse_fund_types(text: str) -> dict[str, str]:
    """解析 fundcode_search.js：code -> 基金类型。"""
    m = re.search(r"var r\s*=\s*(\[.*\])", text or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return {}
    return {str(x[0]): str(x[3]) for x in data if isinstance(x, list) and len(x) >= 4}


def parse_fund_nav(text: str) -> list[dict]:
    """解析 Fund_JJJZ_Data 的 datas（最新一日取不到时用前一日）。"""
    text = text or ""
    i = text.find("datas:")
    if i < 0:
        return []
    try:
        arr, _ = json.JSONDecoder().raw_decode(text[i + len("datas:"):])
    except json.JSONDecodeError:
        return []
    m = re.search(r"showday:\[([^\]]*)\]", text)
    days: list[str] = []
    if m:
        days = [d.strip().strip('"') for d in m.group(1).split(",") if d.strip()]
    d0 = days[0] if len(days) > 0 else None
    d1 = days[1] if len(days) > 1 else None
    out = []
    for r in arr:
        if not isinstance(r, list) or len(r) < 6:
            continue
        nav0, nav1 = _num(r[3]), _num(r[5])
        if nav0 is not None:
            nav, day = nav0, d0
        elif nav1 is not None:
            nav, day = nav1, d1
        else:
            continue
        out.append(dict(code=str(r[0]), name=str(r[1]), nav=nav, date=day))
    return out


class EastmoneyFundSource:
    def __init__(self, cache_dir: Path | None = None,
                 ttl_seconds: float = CACHE_TTL_SECONDS,
                 retries: int = 3, timeout: float = 40.0,
                 trust_env: bool = False):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.ttl_seconds = ttl_seconds
        self.retries = retries
        self.timeout = timeout
        self.session = requests.Session()
        self.session.trust_env = trust_env
        self.session.headers.update(HEADERS)
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_path(self, name: str) -> Path | None:
        return (self.cache_dir / f"{name}.json") if self.cache_dir else None

    def _read_cache(self, name: str):
        p = self._cache_path(name)
        if not p or not p.exists():
            return None
        if time.time() - p.stat().st_mtime > self.ttl_seconds:
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def _write_cache(self, name: str, data) -> None:
        p = self._cache_path(name)
        if p:
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _get(self, url: str, params: dict | None = None) -> str:
        last_err: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
                r.raise_for_status()
                return r.text
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"fetch failed: {url} ({last_err})")

    def nav(self) -> list[dict]:
        cached = self._read_cache("fund_nav")
        if cached:
            return cached
        text = self._get(NAV_URL, params=dict(
            t=1, lx=1, letter="", gsid="", text="", sort="zdf,desc",
            page="1,50000", dt=str(int(time.time() * 1000)), atfc="", onlySale="0",
        ))
        rows = parse_fund_nav(text)
        if not rows:
            raise ValueError("empty fund nav response")
        self._write_cache("fund_nav", rows)
        return rows

    def types(self) -> dict[str, str]:
        cached = self._read_cache("fund_types")
        if cached:
            return cached
        text = self._get(TYPES_URL)
        t = parse_fund_types(text)
        if not t:
            raise ValueError("empty fund types response")
        self._write_cache("fund_types", t)
        return t
