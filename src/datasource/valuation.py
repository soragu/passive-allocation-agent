"""蛋卷指数估值 adapter（重试 + 本地缓存）。

只读；数据用于「宽基估值」页面展示，不进入决策。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

URL = "https://danjuanfunds.com/djapi/index_eva/dj"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://danjuanfunds.com/"}
CACHE_TTL_SECONDS = 6 * 3600
CST = timezone(timedelta(hours=8))          # 蛋卷时间戳按北京时间（UTC+8）


def _ms_date(ms) -> str | None:
    if not ms:
        return None
    try:
        return datetime.fromtimestamp(float(ms) / 1000, tz=CST).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return None


def parse_index_eva(payload: dict) -> list[dict]:
    """解析蛋卷 index_eva/dj 的 items。"""
    items = ((payload or {}).get("data") or {}).get("items") or []
    out = []
    for it in items:
        out.append(dict(
            code=it.get("index_code"),
            name=it.get("name"),
            pe=it.get("pe"),
            pb=it.get("pb"),
            pe_pct=it.get("pe_percentile"),
            pb_pct=it.get("pb_percentile"),
            yeild=it.get("yeild"),
            begin=_ms_date(it.get("begin_at")),
            data_date=_ms_date(it.get("ts")),
            eva_type=it.get("eva_type"),
        ))
    return out


class DanjuanValuationSource:
    def __init__(self, cache_dir: Path | None = None,
                 ttl_seconds: float = CACHE_TTL_SECONDS,
                 retries: int = 3, timeout: float = 15.0,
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

    def _cache_path(self) -> Path | None:
        return (self.cache_dir / "danjuan_index_eva.json") if self.cache_dir else None

    def _read_cache(self) -> list[dict] | None:
        p = self._cache_path()
        if not p or not p.exists():
            return None
        if time.time() - p.stat().st_mtime > self.ttl_seconds:
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def indices(self) -> list[dict]:
        cached = self._read_cache()
        if cached is not None:
            return cached
        last_err: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.session.get(URL, timeout=self.timeout)
                r.raise_for_status()
                rows = parse_index_eva(r.json())
                if not rows:
                    raise ValueError("empty index_eva response")
                p = self._cache_path()
                if p:
                    p.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
                return rows
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"fetch valuation failed: {last_err}")
