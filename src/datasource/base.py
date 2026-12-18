"""行情数据源的接口与纯解析函数。

这个模块只做两件事：
1. 定义 datasource 的 seam（PriceSource 协议）；
2. 提供与网络无关的解析函数，供单测用固定响应直接覆盖。
"""
from __future__ import annotations

from typing import Protocol

import pandas as pd

PRICE_COLUMNS = ["date", "open", "close", "high", "low", "volume", "amount"]


def secid(code: str) -> str:
    """6 位代码 -> 东财 secid。沪市（5/6 开头）用 1.，深市用 0.。"""
    if not code or not code.isdigit() or len(code) != 6:
        raise ValueError(f"invalid code: {code!r}")
    return f"1.{code}" if code[0] in "56" else f"0.{code}"


def parse_eastmoney_klines(payload: dict) -> pd.DataFrame:
    """解析 push2his 的 klines 响应。

    每行格式：date,open,close,high,low,volume,amount,amplitude,pct,change,turnover
    """
    data = (payload or {}).get("data") or {}
    klines = data.get("klines") or []
    if not klines:
        return pd.DataFrame(columns=PRICE_COLUMNS)
    rows = [ln.split(",") for ln in klines]
    df = pd.DataFrame([r[:7] for r in rows],
                      columns=["date", "open", "close", "high", "low", "volume", "amount"])
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").reset_index(drop=True)


def parse_sina_etf_list(payload: list[dict]) -> pd.DataFrame:
    """解析新浪 etf_hq_fund 列表。"""
    if not payload:
        return pd.DataFrame(columns=["symbol", "code", "name", "price"])
    df = pd.DataFrame(payload)
    df["price"] = pd.to_numeric(df.get("trade"), errors="coerce")
    if "mktcap" in df.columns:
        df["mktcap"] = pd.to_numeric(df["mktcap"], errors="coerce")
    keep = [c for c in ["symbol", "code", "name", "price", "mktcap"] if c in df.columns]
    return df[keep].reset_index(drop=True)


class PriceSource(Protocol):
    """行情取数的 seam：调用方只依赖这一个方法。"""

    def daily(self, code: str, start: str = "20150101", end: str = "20500101") -> pd.DataFrame:
        """返回该标的前复权日线，列为 PRICE_COLUMNS。"""
        ...


class UniverseSource(Protocol):
    """标的列表的 seam。"""

    def etfs(self) -> pd.DataFrame:
        """返回 ETF 列表：symbol / code / name / price。"""
        ...
