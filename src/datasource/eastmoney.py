"""东财 push2his 历史日线 adapter（带重试与本地缓存）。"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

from .base import parse_eastmoney_klines, secid

URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
CACHE_TTL_SECONDS = 12 * 3600
INDEX_SECIDS = {"000300": "1.000300"}


class EastmoneyPriceSource:
    def __init__(self, cache_dir: Path | None = None,
                 retries: int = 3, timeout: float = 15.0,
                 trust_env: bool = False):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.retries = retries
        self.timeout = timeout
        # trust_env=False 绕开系统代理：本机上 Windows 代理连不上东财，直连反而正常。
        self.session = requests.Session()
        self.session.trust_env = trust_env
        self.session.headers.update(HEADERS)
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_path(self, key: str) -> Path | None:
        return (self.cache_dir / f"{key}.parquet") if self.cache_dir else None

    def _read_cache(self, key: str) -> pd.DataFrame | None:
        p = self._cache_path(key)
        if not p or not p.exists():
            return None
        if time.time() - p.stat().st_mtime > CACHE_TTL_SECONDS:
            return None
        try:
            return pd.read_parquet(p)
        except Exception:  # noqa: BLE001
            return None

    def _fetch(self, secid_value: str, cache_key: str,
               start: str, end: str) -> pd.DataFrame:
        cached = self._read_cache(cache_key)
        if cached is not None and len(cached):
            return cached

        params = dict(
            secid=secid_value, fields1="f1,f2,f3,f4,f5,f6",
            fields2="f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            klt=101, fqt=1, beg=start, end=end,
        )
        last_err: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.session.get(URL, params=params, timeout=self.timeout)
                r.raise_for_status()
                df = parse_eastmoney_klines(r.json())
                if df.empty:
                    raise ValueError(f"empty kline for {cache_key}")
                p = self._cache_path(cache_key)
                if p:
                    df.to_parquet(p, index=False)
                return df
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"fetch price failed for {cache_key}: {last_err}")

    def daily(self, code: str, start: str = "20150101", end: str = "20500101") -> pd.DataFrame:
        return self._fetch(secid(code), code, start, end)

    def daily_index(self, code: str = "000300",
                    start: str = "20150101", end: str = "20500101") -> pd.DataFrame:
        """指数日线：用指数 secid（沪市指数前缀为 1.）。"""
        sid = INDEX_SECIDS.get(code)
        if not sid:
            raise ValueError(f"unknown index: {code}")
        return self._fetch(sid, f"idx_{code}", start, end)
