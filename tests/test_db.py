"""db 层的纯函数测试 + 可选的数据库集成测试。

纯函数部分永远运行；集成部分只有在设置了 ASHARE_DB_PASSWORD 且数据库可达时才跑。

运行：python tests/test_db.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from db import snapshot_hash, split_statements


def test_snapshot_hash_is_stable():
    args = (1000.0, [{"symbol": "A", "weight": 1.0}], {"A": 1.0}, {"A": 2.0})
    assert snapshot_hash(*args) == snapshot_hash(*args)


def test_snapshot_hash_ignores_order():
    a = snapshot_hash(1000.0,
                      [{"symbol": "A", "weight": 0.5}, {"symbol": "B", "weight": 0.5}],
                      {"A": 1.0, "B": 2.0}, {"A": 3.0, "B": 4.0})
    b = snapshot_hash(1000.0,
                      [{"symbol": "B", "weight": 0.5}, {"symbol": "A", "weight": 0.5}],
                      {"B": 2.0, "A": 1.0}, {"B": 4.0, "A": 3.0})
    assert a == b


def test_snapshot_hash_changes_with_inputs():
    base = (1000.0, [{"symbol": "A", "weight": 1.0}], {"A": 1.0}, {"A": 2.0})
    assert snapshot_hash(*base) != snapshot_hash(1001.0, base[1], base[2], base[3])
    assert snapshot_hash(*base) != snapshot_hash(base[0], [{"symbol": "A", "weight": 0.9}],
                                                 base[2], base[3])
    assert snapshot_hash(*base) != snapshot_hash(base[0], base[1], {"A": 2.0}, base[3])
    assert snapshot_hash(*base) != snapshot_hash(base[0], base[1], base[2], {"A": 2.5})


def test_split_statements():
    text = "-- header\nCREATE TABLE A (X NUMBER);\nCREATE INDEX IXA ON A (X);\n"
    stmts = split_statements(text)
    assert len(stmts) == 2
    assert stmts[0].endswith("CREATE TABLE A (X NUMBER)")
    assert stmts[1].startswith("CREATE INDEX")


def test_db_roundtrip_optional():
    """集成测试：设了 ASHARE_DB_PASSWORD 且数据库可达才执行。"""
    if not os.environ.get("ASHARE_DB_PASSWORD"):
        print("  SKIP: ASHARE_DB_PASSWORD not set")
        return
    from db import Repo, connect
    conn = connect()
    try:
        repo = Repo(conn)
        repo.ensure_schema()
        assert {"ETF", "PRICE_DAILY", "TARGET_ALLOC", "DCA_PLAN",
                "HOLDINGS", "ACCOUNT", "REBALANCE_LOG", "RUN"}.issubset(set(repo.tables()))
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
