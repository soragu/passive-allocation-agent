"""Oracle 持久化层（ASHARE schema）。

职责：建表、读写输入（现金/目标配置/持仓）、写行情、记录 run 与订单。
连接参数取自环境变量：
    ASHARE_DB_USER / ASHARE_DB_PASSWORD / ASHARE_DB_DSN
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import oracledb
import pandas as pd
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_SQL = ROOT / "sql" / "01_schema.sql"
CASH = "cash"


def connect(user: str | None = None, password: str | None = None,
            dsn: str | None = None):
    load_dotenv()  # 从项目根 .env 读取；已存在的环境变量优先
    user = user or os.environ.get("ASHARE_DB_USER", "ashare")
    password = password or os.environ.get("ASHARE_DB_PASSWORD", "")
    dsn = dsn or os.environ.get("ASHARE_DB_DSN", "127.0.0.1:1521/FREEPDB1")
    if not password:
        raise RuntimeError("ASHARE_DB_PASSWORD is not set")
    return oracledb.connect(user=user, password=password, dsn=dsn)


def split_statements(text: str) -> list[str]:
    """把 schema 文件切成单条 SQL 语句（按 ';'）。

    文件里没有 PL/SQL 块，也没有含分号的字符串字面量，所以按 ';' 切是安全的。
    """
    parts = [p.strip() for p in text.split(";")]
    return [p for p in parts if p]


def snapshot_hash(cash: float, target_rows: list[dict], holdings: dict[str, float],
                  prices: dict[str, float]) -> str:
    """输入快照哈希：同输入必同哈希，与字典/行顺序无关。"""
    payload = {
        "cash": round(float(cash), 6),
        "target": sorted([[t["symbol"], round(float(t["weight"]), 6)] for t in target_rows]),
        "holdings": sorted([[k, round(float(v), 6)] for k, v in holdings.items()]),
        "prices": sorted([[k, round(float(v), 6)] for k, v in prices.items()]),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Repo:
    def __init__(self, conn):
        self.conn = conn

    # ---------------------------------------------------------------- schema
    def ensure_schema(self) -> int:
        """逐条执行 schema 语句；ORA-00955（对象已存在）视为成功，保证可重跑。"""
        stmts = split_statements(SCHEMA_SQL.read_text(encoding="utf-8"))
        executed = 0
        with self.conn.cursor() as cur:
            for stmt in stmts:
                try:
                    cur.execute(stmt)
                    executed += 1
                except oracledb.DatabaseError as e:
                    code = e.args[0].code if e.args else None
                    if code == 955:          # ORA-00955: name is already used
                        continue
                    raise
        self.conn.commit()
        return executed

    def tables(self) -> list[str]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT table_name FROM user_tables ORDER BY table_name")
            return [r[0] for r in cur]

    # ---------------------------------------------------------------- inputs
    def load_inputs(self, scope: str = "default"):
        with self.conn.cursor() as cur:
            cur.execute("SELECT CASH_BALANCE FROM ACCOUNT WHERE ID = 1")
            row = cur.fetchone()
            cash = float(row[0]) if row else 0.0

            cur.execute("""
                SELECT t.SYMBOL, e.NAME, e.ASSET_CLASS, e.TIER, t.WEIGHT
                  FROM TARGET_ALLOC t
                  LEFT JOIN ETF e ON e.SYMBOL = t.SYMBOL
                 WHERE t.SCOPE = :1
                 ORDER BY t.SYMBOL
            """, [scope])
            target = [dict(symbol=r[0], name=r[1] or r[0],
                           asset_class=r[2] or "equity", tier=r[3] or "core",
                           weight=float(r[4])) for r in cur]

            cur.execute("SELECT SYMBOL, SHARES FROM HOLDINGS ORDER BY SYMBOL")
            holdings = {r[0]: float(r[1]) for r in cur}
        return cash, target, holdings

    def save_inputs(self, cash: float, target: list[dict],
                    holdings: dict[str, float], scope: str = "default") -> None:
        with self.conn.cursor() as cur:
            etf_rows = [dict(symbol=t["symbol"], name=t.get("name", t["symbol"]),
                             asset_class=t.get("asset_class", "equity"),
                             tier=t.get("tier", "core"))
                        for t in target if t["symbol"] != CASH]
            if etf_rows:
                cur.executemany("""
                    MERGE INTO ETF t
                    USING (SELECT :symbol AS SYMBOL, :name AS NAME,
                                  :asset_class AS ASSET_CLASS, :tier AS TIER FROM dual) s
                       ON (t.SYMBOL = s.SYMBOL)
                    WHEN MATCHED THEN
                        UPDATE SET t.NAME = s.NAME, t.ASSET_CLASS = s.ASSET_CLASS, t.TIER = s.TIER
                    WHEN NOT MATCHED THEN
                        INSERT (SYMBOL, NAME, ASSET_CLASS, TIER)
                        VALUES (s.SYMBOL, s.NAME, s.ASSET_CLASS, s.TIER)
                """, etf_rows)

            cur.execute("DELETE FROM TARGET_ALLOC WHERE SCOPE = :1", [scope])
            cur.executemany(
                "INSERT INTO TARGET_ALLOC (SCOPE, SYMBOL, WEIGHT) VALUES (:1, :2, :3)",
                [(scope, t["symbol"], float(t["weight"])) for t in target])

            cur.execute("DELETE FROM HOLDINGS")
            if holdings:
                cur.executemany(
                    "INSERT INTO HOLDINGS (SYMBOL, SHARES) VALUES (:1, :2)",
                    [(k, float(v)) for k, v in holdings.items()])

            cur.execute("""
                MERGE INTO ACCOUNT t
                USING (SELECT 1 AS ID, :cash AS CASH FROM dual) s
                   ON (t.ID = s.ID)
                WHEN MATCHED THEN
                    UPDATE SET t.CASH_BALANCE = s.CASH, t.UPDATED_AT = SYSTIMESTAMP
                WHEN NOT MATCHED THEN
                    INSERT (ID, CASH_BALANCE) VALUES (1, s.CASH)
            """, dict(cash=float(cash)))
        self.conn.commit()

    # ---------------------------------------------------------------- prices
    def merge_prices(self, symbol: str, df: pd.DataFrame) -> int:
        rows = [dict(symbol=symbol, trade_date=_as_date(d), close=float(c))
                for d, c in zip(df["date"], df["close"])]
        with self.conn.cursor() as cur:
            cur.executemany("""
                MERGE INTO PRICE_DAILY t
                USING (SELECT :symbol AS SYMBOL, :trade_date AS TRADE_DATE,
                              :close AS CLOSE FROM dual) s
                   ON (t.SYMBOL = s.SYMBOL AND t.TRADE_DATE = s.TRADE_DATE)
                WHEN MATCHED THEN
                    UPDATE SET t.CLOSE = s.CLOSE
                WHEN NOT MATCHED THEN
                    INSERT (SYMBOL, TRADE_DATE, CLOSE)
                    VALUES (s.SYMBOL, s.TRADE_DATE, s.CLOSE)
            """, rows)
        self.conn.commit()
        return len(rows)

    def price_rows(self, symbol: str) -> int:
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM PRICE_DAILY WHERE SYMBOL = :1", [symbol])
            return int(cur.fetchone()[0])

    # ---------------------------------------------------------------- run/orders
    def save_run(self, run_id: str, data_date: str, status: str,
                 snap_hash: str, strategy_version: str) -> None:
        with self.conn.cursor() as cur:
            cur.execute("""
                MERGE INTO RUN t
                USING (SELECT :run_id AS RUN_ID FROM dual) s
                   ON (t.RUN_ID = s.RUN_ID)
                WHEN MATCHED THEN
                    UPDATE SET t.DATA_DATE = :data_date, t.STATUS = :status,
                               t.SNAPSHOT_HASH = :snap, t.STRATEGY_VERSION = :sv
                WHEN NOT MATCHED THEN
                    INSERT (RUN_ID, DATA_DATE, STATUS, SNAPSHOT_HASH, STRATEGY_VERSION)
                    VALUES (:run_id, :data_date, :status, :snap, :sv)
            """, dict(run_id=run_id, data_date=data_date, status=status,
                      snap=snap_hash, sv=strategy_version))
        self.conn.commit()

    def save_orders(self, run_id: str, orders) -> int:
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM REBALANCE_LOG WHERE RUN_ID = :1", [run_id])
            if orders:
                cur.executemany("""
                    INSERT INTO REBALANCE_LOG (RUN_ID, SYMBOL, ACTION, VALUE, SHARES, FILLED)
                    VALUES (:1, :2, :3, :4, :5, :6)
                """, [(run_id, o.symbol, o.action, float(o.value),
                       float(o.shares), float(o.filled)) for o in orders])
        self.conn.commit()
        return len(orders)

    # ---------------------------------------------------------------- dca
    def list_dca(self) -> list:
        from portfolio.models import DcaPlan
        with self.conn.cursor() as cur:
            cur.execute("SELECT SYMBOL, AMOUNT, PERIOD, LOT, NEXT_DATE "
                        "FROM DCA_PLAN ORDER BY SYMBOL")
            rows = cur.fetchall()
        return [DcaPlan(symbol=r[0], amount=float(r[1]),
                        period=r[2] or "monthly", lot=int(r[3] or 100),
                        next_date=_as_date(r[4]) if r[4] is not None else None)
                for r in rows]

    def upsert_dca(self, plan) -> None:
        with self.conn.cursor() as cur:
            cur.execute("""
                MERGE INTO DCA_PLAN t
                USING (SELECT :symbol AS SYMBOL FROM dual) s
                   ON (t.SYMBOL = s.SYMBOL)
                WHEN MATCHED THEN
                    UPDATE SET t.AMOUNT = :amount, t.PERIOD = :period,
                               t.LOT = :lot, t.NEXT_DATE = :next_date
                WHEN NOT MATCHED THEN
                    INSERT (SYMBOL, AMOUNT, PERIOD, LOT, NEXT_DATE)
                    VALUES (:symbol, :amount, :period, :lot, :next_date)
            """, dict(symbol=plan.symbol, amount=float(plan.amount),
                      period=plan.period, lot=int(plan.lot),
                      next_date=plan.next_date))
        self.conn.commit()

    def delete_dca(self, symbol: str) -> None:
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM DCA_PLAN WHERE SYMBOL = :1", [symbol])
        self.conn.commit()

    def set_dca_next(self, symbol: str, next_date) -> None:
        with self.conn.cursor() as cur:
            cur.execute("UPDATE DCA_PLAN SET NEXT_DATE = :1 WHERE SYMBOL = :2",
                        [next_date, symbol])
        self.conn.commit()

    # ---------------------------------------------------------------- snapshot
    def save_snapshot(self, run_id: str, snapshot_json: str, report_hash: str) -> None:
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM RUN_SNAPSHOT WHERE RUN_ID = :1", [run_id])
            cur.execute("INSERT INTO RUN_SNAPSHOT (RUN_ID, SNAPSHOT, REPORT_HASH) "
                        "VALUES (:1, :2, :3)", [run_id, snapshot_json, report_hash])
        self.conn.commit()

    def load_snapshot(self, run_id: str) -> str | None:
        with self.conn.cursor() as cur:
            cur.execute("SELECT SNAPSHOT FROM RUN_SNAPSHOT WHERE RUN_ID = :1", [run_id])
            row = cur.fetchone()
        if not row:
            return None
        val = row[0]
        return val.read() if hasattr(val, "read") else str(val)

    # ---------------------------------------------------------------- execution log
    def save_suggestions(self, run_id: str, data_date: str, orders, prices) -> int:
        """把一次 run 的建议订单写入 EXECUTION_LOG（按 run+symbol+action 幂等）。"""
        rows = [dict(run_id=run_id, data_date=data_date, symbol=o.symbol,
                     action=o.action, suggest_price=float(prices[o.symbol]),
                     suggest_shares=float(o.shares), suggest_value=float(o.filled))
                for o in orders]
        with self.conn.cursor() as cur:
            if rows:
                cur.executemany("""
                    MERGE INTO EXECUTION_LOG t
                    USING (SELECT :run_id AS RUN_ID, :symbol AS SYMBOL,
                                  :action AS ACTION FROM dual) s
                       ON (t.RUN_ID = s.RUN_ID AND t.SYMBOL = s.SYMBOL
                           AND t.ACTION = s.ACTION)
                    WHEN MATCHED THEN
                        UPDATE SET t.DATA_DATE = :data_date,
                                   t.SUGGEST_PRICE = :suggest_price,
                                   t.SUGGEST_SHARES = :suggest_shares,
                                   t.SUGGEST_VALUE = :suggest_value
                    WHEN NOT MATCHED THEN
                        INSERT (RUN_ID, DATA_DATE, SYMBOL, ACTION, SUGGEST_PRICE,
                                SUGGEST_SHARES, SUGGEST_VALUE)
                        VALUES (:run_id, :data_date, :symbol, :action,
                                :suggest_price, :suggest_shares, :suggest_value)
                """, rows)
                keys = {(r["symbol"], r["action"]) for r in rows}
                cur.execute("SELECT ID, SYMBOL, ACTION FROM EXECUTION_LOG "
                            "WHERE RUN_ID = :1 AND EXECUTED = 'N'", [run_id])
                stale = [r[0] for r in cur.fetchall()
                         if (r[1], r[2]) not in keys]
            else:
                cur.execute("SELECT ID FROM EXECUTION_LOG "
                            "WHERE RUN_ID = :1 AND EXECUTED = 'N'", [run_id])
                stale = [r[0] for r in cur.fetchall()]
            for row_id in stale:
                cur.execute("DELETE FROM EXECUTION_LOG WHERE ID = :1", [row_id])
        self.conn.commit()
        return len(rows)

    def list_execution(self, month: str | None = None) -> list[dict]:
        sql = ("SELECT RUN_ID, DATA_DATE, SYMBOL, ACTION, SUGGEST_PRICE, "
               "SUGGEST_SHARES, SUGGEST_VALUE, EXECUTED, EXEC_PRICE, EXEC_DATE, "
               "SLIPPAGE FROM EXECUTION_LOG")
        params: list = []
        if month:
            sql += " WHERE DATA_DATE LIKE :1"
            params = [f"{month}-%"]
        sql += " ORDER BY DATA_DATE, ID"
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            out = []
            for r in cur.fetchall():
                out.append(dict(
                    run_id=r[0], data_date=r[1], symbol=r[2], action=r[3],
                    suggest_price=float(r[4]), suggest_shares=float(r[5]),
                    suggest_value=float(r[6]), executed=(r[7] == "Y"),
                    exec_price=float(r[8]) if r[8] is not None else None,
                    exec_date=_as_date(r[9]).isoformat() if r[9] is not None else None,
                    slippage=float(r[10]) if r[10] is not None else None,
                ))
        return out

    def record_execution(self, run_id: str, symbol: str, action: str,
                         exec_price: float, exec_date=None) -> bool:
        """记录某条建议已执行：成交价 + 日期 + 滑点（成交价 − 建议价）。"""
        with self.conn.cursor() as cur:
            cur.execute("SELECT ID, SUGGEST_PRICE FROM EXECUTION_LOG "
                        "WHERE RUN_ID = :1 AND SYMBOL = :2 AND ACTION = :3",
                        [run_id, symbol, action])
            row = cur.fetchone()
            if not row:
                return False
            slippage = float(exec_price) - float(row[1])
            cur.execute("""
                UPDATE EXECUTION_LOG
                   SET EXECUTED = 'Y', EXEC_PRICE = :1, EXEC_DATE = :2, SLIPPAGE = :3
                 WHERE ID = :4
            """, [float(exec_price), exec_date or date.today(), slippage, row[0]])
        self.conn.commit()
        return True

    def month_has_run(self, year: int, month: int) -> bool:
        """本月是否已有成功（ok/blocked）的 run。"""
        prefix = f"{year:04d}-{month:02d}-%"
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM RUN WHERE DATA_DATE LIKE :1 "
                        "AND STATUS IN ('ok', 'blocked')", [prefix])
            return cur.fetchone()[0] > 0

    # ---------------------------------------------------------------- push
    def push_exists(self, push_id: str) -> bool:
        """同 push_id 已成功推送过则返回 True。"""
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM PUSH_LOG "
                        "WHERE PUSH_ID = :1 AND STATUS = 'accepted'", [push_id])
            return cur.fetchone()[0] > 0

    def save_push(self, push_id: str, run_id: str, content_hash: str,
                  channel: str, status: str, attempts: int) -> None:
        with self.conn.cursor() as cur:
            cur.execute("""
                INSERT INTO PUSH_LOG (PUSH_ID, RUN_ID, CONTENT_HASH, CHANNEL, STATUS, ATTEMPTS)
                VALUES (:1, :2, :3, :4, :5, :6)
            """, [push_id, run_id, content_hash, channel, status, attempts])
        self.conn.commit()


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if hasattr(value, "date"):
        return value.date()
    return date.fromisoformat(str(value)[:10])


def main(argv: list[str] | None = None) -> int:
    import argparse
    from datetime import date as _date

    from portfolio.models import DcaPlan

    ap = argparse.ArgumentParser(description="ASHARE schema / 定投计划工具")
    ap.add_argument("--ensure-schema", action="store_true", help="建表（幂等）")
    ap.add_argument("--list-tables", action="store_true")
    ap.add_argument("--dca-list", action="store_true", help="列出定投计划")
    ap.add_argument("--dca-add", metavar="SYMBOL", help="新增/修改定投计划（需 --amount）")
    ap.add_argument("--amount", type=float)
    ap.add_argument("--period", default="monthly", choices=["monthly", "weekly"])
    ap.add_argument("--lot", type=int, default=100)
    ap.add_argument("--next", dest="next_date", metavar="YYYY-MM-DD")
    ap.add_argument("--dca-remove", metavar="SYMBOL", help="删除定投计划")
    ap.add_argument("--dca-next", nargs=2, metavar=("SYMBOL", "YYYY-MM-DD"),
                    help="设置下一次应买日")
    args = ap.parse_args(argv)

    conn = connect()
    repo = Repo(conn)
    try:
        if args.ensure_schema:
            n = repo.ensure_schema()
            print(f"schema ensured ({n} statements)")
        if args.list_tables or args.ensure_schema:
            print("tables:", ", ".join(repo.tables()))

        if args.dca_add:
            if args.amount is None:
                raise SystemExit("--dca-add requires --amount")
            nd = _date.fromisoformat(args.next_date) if args.next_date else None
            repo.upsert_dca(DcaPlan(symbol=args.dca_add, amount=args.amount,
                                    lot=args.lot, period=args.period, next_date=nd))
            print(f"dca saved: {args.dca_add}")
        if args.dca_remove:
            repo.delete_dca(args.dca_remove)
            print(f"dca removed: {args.dca_remove}")
        if args.dca_next:
            sym, d = args.dca_next
            repo.set_dca_next(sym, _date.fromisoformat(d))
            print(f"dca next: {sym} -> {d}")

        if args.dca_list or args.dca_add or args.dca_remove or args.dca_next:
            plans = repo.list_dca()
            if not plans:
                print("(no dca plans)")
            for p in plans:
                print(f"  {p.symbol}  amount={p.amount:,.2f}  period={p.period}  "
                      f"lot={p.lot}  next={p.next_date}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
