"""新浪 ETF 列表 adapter（带重试与本地缓存）。"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

from .base import parse_sina_etf_list

URL = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
       "Market_Center.getHQNodeData")
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
CACHE_TTL_SECONDS = 12 * 3600


class SinaUniverseSource:
    def __init__(self, cache_dir: Path | None = None,
                 retries: int = 3, timeout: float = 15.0,
                 trust_env: bool = False):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.retries = retries
        self.timeout = timeout
        self.session = requests.Session()
        self.session.trust_env = trust_env
        self.session.headers.update(HEADERS)
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_path(self) -> Path | None:
        return (self.cache_dir / "etf_list.parquet") if self.cache_dir else None

    def _read_cache(self) -> pd.DataFrame | None:
        p = self._cache_path()
        if not p or not p.exists():
            return None
        if time.time() - p.stat().st_mtime > CACHE_TTL_SECONDS:
            return None
        try:
            return pd.read_parquet(p)
        except Exception:  # noqa: BLE001
            return None

    def etfs(self) -> pd.DataFrame:
        cached = self._read_cache()
        if cached is not None and len(cached):
            return cached

        rows: list[dict] = []
        page = 1
        while True:
            params = dict(page=page, num=100, sort="symbol", asc=1,
                          node="etf_hq_fund", symbol="", _s_r_a="page")
            batch = None
            last_err: Exception | None = None
            for attempt in range(self.retries):
                try:
                    r = self.session.get(URL, params=params, timeout=self.timeout)
                    r.raise_for_status()
                    batch = r.json()
                    break
                except Exception as e:  # noqa: BLE001
                    last_err = e
                    time.sleep(1.5 * (attempt + 1))
            if batch is None:
                raise RuntimeError(f"fetch ETF list failed (page {page}): {last_err}")
            if not batch:
                break
            rows.extend(batch)
            if len(batch) < 100:
                break
            page += 1

        df = parse_sina_etf_list(rows)
        p = self._cache_path()
        if p:
            df.to_parquet(p, index=False)
        return df
