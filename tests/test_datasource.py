"""datasource 的纯解析测试：用固定响应，不调网络。

运行：python tests/test_datasource.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from datasource import (parse_eastmoney_klines, parse_sina_etf_list, secid)


def test_secid_sh():
    assert secid("510300") == "1.510300"
    assert secid("600519") == "1.600519"


def test_secid_sz():
    assert secid("159915") == "0.159915"
    assert secid("000001") == "0.000001"


def test_secid_invalid():
    for bad in ("", "51030", "abcdef", None):
        try:
            secid(bad)  # type: ignore[arg-type]
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {bad!r}")


def test_parse_eastmoney_klines():
    payload = {"data": {"klines": [
        "2026-12-10,4.00,4.10,4.12,3.98,1000,4100.00,3.5,2.5,0.10,1.2",
        "2026-12-11,4.10,4.07,4.15,4.05,1200,4884.00,2.4,-0.7,-0.03,1.4",
    ]}}
    df = parse_eastmoney_klines(payload)
    assert list(df.columns) == ["date", "open", "close", "high", "low", "volume", "amount"]
    assert len(df) == 2
    assert df["close"].iloc[-1] == 4.07
    assert str(df["date"].iloc[-1].date()) == "2026-12-11"


def test_parse_eastmoney_sorts_by_date():
    payload = {"data": {"klines": [
        "2026-12-11,4.10,4.07,4.15,4.05,1200,4884.00,2.4,-0.7,-0.03,1.4",
        "2026-12-10,4.00,4.10,4.12,3.98,1000,4100.00,3.5,2.5,0.10,1.2",
    ]}}
    df = parse_eastmoney_klines(payload)
    assert df["date"].is_monotonic_increasing


def test_parse_eastmoney_empty():
    df = parse_eastmoney_klines({"data": None})
    assert df.empty
    assert "close" in df.columns


def test_parse_sina_etf_list():
    payload = [
        {"symbol": "sh510300", "code": "510300", "name": "沪深300ETF", "trade": "4.067"},
        {"symbol": "sh510500", "code": "510500", "name": "中证500ETF", "trade": "6.533"},
    ]
    df = parse_sina_etf_list(payload)
    assert list(df.columns) == ["symbol", "code", "name", "price"]
    assert df["price"].iloc[0] == 4.067
    assert df["code"].iloc[1] == "510500"


def test_parse_sina_empty():
    assert parse_sina_etf_list([]).empty


if __name__ == "__main__":
    fns = [f for f in sorted(dir()) if f.startswith("test_")]
    ok = fail = 0
    for f in fns:
        try:
            globals()[f]()
            print(f"PASS {f}")
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {f} -> {type(e).__name__}: {e}")
            fail += 1
    print(f"{ok} passed, {fail} failed")
    raise SystemExit(1 if fail else 0)
