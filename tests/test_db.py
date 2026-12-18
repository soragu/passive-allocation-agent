"""db 层测试：schema 语句切分 + 可选数据库集成（设置 ASHARE_DB_PASSWORD 时才连库）。

运行：python tests/test_db.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from db import Repo, connect, split_statements

NEW_TABLES = {
    "PRICE_DAILY", "HOLDINGS", "ACCOUNT", "WATCHLIST", "PLAN", "PLAN_FUND",
    "STRATEGY_ROUND", "STRATEGY_LEVEL", "TRADE_RECORD",
}


def test_split_statements():
    stmts = split_statements(
        "CREATE TABLE A (X NUMBER);\n\nCREATE TABLE B (Y NUMBER);")
    assert len(stmts) == 2
    assert stmts[0].startswith("CREATE TABLE A")


def test_schema_creates_new_tables():
    if not os.environ.get("ASHARE_DB_PASSWORD"):
        return  # 未配置数据库时跳过（本测试需要 Oracle）
    conn = connect()
    try:
        repo = Repo(conn)
        repo.ensure_schema()
        assert NEW_TABLES.issubset(set(repo.tables()))
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COLUMN_NAME FROM USER_TAB_COLUMNS "
                "WHERE TABLE_NAME = 'PLAN_FUND'")
            cols = {r[0] for r in cur}
        assert "VENUE" in cols
    finally:
        conn.close()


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
