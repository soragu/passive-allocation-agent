"""Oracle 持久化层（ASHARE schema）。

职责：建表、连接、行情/持仓/计划相关的读写入口。
连接参数取自环境变量：
    ASHARE_DB_USER / ASHARE_DB_PASSWORD / ASHARE_DB_DSN

NOTE: 旧录入页 / 漂移再平衡 / 定投 / 报告 / replay 相关方法已随 2026-12-18 的
「除估值页外全删重做」清理；计划页与策略引擎的读写方法在后续 issue 中补充。
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime
from pathlib import Path

import oracledb
import pandas as pd
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_SQL = ROOT / "sql" / "01_schema.sql"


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


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if hasattr(value, "date"):
        return value.date()
    return date.fromisoformat(str(value)[:10])


class Repo:
    def __init__(self, conn):
        self.conn = conn

    # ---------------------------------------------------------------- schema
    def ensure_schema(self) -> int:
        """逐条执行 schema 语句；ORA-00955（对象已存在）/ ORA-01430（列已存在）视为成功。"""
        stmts = split_statements(SCHEMA_SQL.read_text(encoding="utf-8"))
        executed = 0
        with self.conn.cursor() as cur:
            for stmt in stmts:
                try:
                    cur.execute(stmt)
                    executed += 1
                except oracledb.DatabaseError as e:
                    code = e.args[0].code if e.args else None
                    if code in (955, 1430):  # ORA-00955 对象已存在 / ORA-01430 列已存在
                        continue
                    raise
        self.conn.commit()
        return executed

    def tables(self) -> list[str]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT table_name FROM user_tables ORDER BY table_name")
            return [r[0] for r in cur]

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

    # ---------------------------------------------------------------- account
    def holding_symbols(self) -> set[str]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT SYMBOL FROM HOLDINGS")
            return {str(r[0]) for r in cur}

    def plan_fund_symbols(self) -> set[str]:
        """所有计划里选中的标的（用于估值页的「我的配置」标记）。"""
        with self.conn.cursor() as cur:
            cur.execute("SELECT DISTINCT SYMBOL FROM PLAN_FUND")
            return {str(r[0]) for r in cur}

    # ---------------------------------------------------------------- plan
    def latest_plan(self):
        """最近的一条计划（含已结束）；没有则返回 None。"""
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT PLAN_ID, STATUS, TOTAL_CAPITAL, MONTHLY_AMOUNT,
                       START_PCT, HIGH_PCT,
                       EQUITY_WEIGHT, GOLD_WEIGHT, DEFENSIVE_WEIGHT, STARTED_AT
                  FROM PLAN
                 ORDER BY PLAN_ID DESC
                 FETCH FIRST 1 ROWS ONLY
            """)
            row = cur.fetchone()
            if row is None:
                return None
            cols = [d[0].lower() for d in cur.description]
            return dict(zip(cols, row))

    def plan_funds(self, plan_id: int) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT SYMBOL, NAME, BUCKET, CATEGORY, INDEX_CODE, WEIGHT, VENUE
                  FROM PLAN_FUND
                 WHERE PLAN_ID = :plan_id
                 ORDER BY CASE BUCKET WHEN 'equity' THEN 1 WHEN 'gold' THEN 2 ELSE 3 END,
                          SYMBOL
            """, dict(plan_id=int(plan_id)))
            cols = [d[0].lower() for d in cur.description]
            return [dict(zip(cols, r)) for r in cur]

    def create_plan(self, *, total_capital, monthly_amount, start_pct, high_pct,
                    weights, funds) -> int:
        """创建 active 计划 + 选基，并把 T 计入账户现金；返回 plan_id（事务）。"""
        buckets = ("equity", "gold", "defensive")
        counts = {b: sum(1 for f in funds if f["bucket"] == b) for b in buckets}
        rows = []
        for f in funds:
            n = counts.get(f["bucket"]) or 1
            rows.append(dict(
                symbol=f["symbol"], name=f["name"], bucket=f["bucket"],
                category=f["category"], index_code=f.get("index_code"),
                weight=float(weights[f["bucket"]]) / n,
                venue=f.get("venue") or "etf"))
        try:
            with self.conn.cursor() as cur:
                pid = cur.var(int)
                cur.execute("""
                    INSERT INTO PLAN (STATUS, TOTAL_CAPITAL, MONTHLY_AMOUNT,
                                      START_PCT, HIGH_PCT,
                                      EQUITY_WEIGHT, GOLD_WEIGHT, DEFENSIVE_WEIGHT,
                                      STARTED_AT)
                    VALUES ('active', :total, :monthly, :start_pct, :high_pct,
                            :equity, :gold, :defensive, SYSTIMESTAMP)
                    RETURNING PLAN_ID INTO :pid
                """, dict(total=float(total_capital),
                          monthly=float(monthly_amount),
                          start_pct=float(start_pct), high_pct=float(high_pct),
                          equity=float(weights["equity"]),
                          gold=float(weights["gold"]),
                          defensive=float(weights["defensive"]), pid=pid))
                plan_id = int(pid.getvalue()[0])
                for r in rows:
                    r["plan_id"] = plan_id
                cur.executemany("""
                    INSERT INTO PLAN_FUND (PLAN_ID, SYMBOL, NAME, BUCKET, CATEGORY,
                                           INDEX_CODE, WEIGHT, VENUE)
                    VALUES (:plan_id, :symbol, :name, :bucket, :category,
                            :index_code, :weight, :venue)
                """, rows)
                cur.execute("""
                    MERGE INTO ACCOUNT t
                    USING (SELECT 1 AS ID FROM dual) s ON (t.ID = s.ID)
                    WHEN MATCHED THEN
                        UPDATE SET t.CASH_BALANCE = t.CASH_BALANCE + :add_upd,
                                   t.UPDATED_AT = SYSTIMESTAMP
                    WHEN NOT MATCHED THEN
                        INSERT (ID, CASH_BALANCE) VALUES (1, :add_ins)
                """, dict(add_upd=float(total_capital), add_ins=float(total_capital)))
            self.conn.commit()
            return plan_id
        except Exception:
            self.conn.rollback()
            raise


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="ASHARE schema 工具")
    ap.add_argument("--ensure-schema", action="store_true", help="建表（幂等）")
    ap.add_argument("--list-tables", action="store_true")
    args = ap.parse_args(argv)

    conn = connect()
    repo = Repo(conn)
    try:
        if args.ensure_schema:
            n = repo.ensure_schema()
            print(f"schema ensured ({n} statements)")
        if args.list_tables or args.ensure_schema:
            print("tables:", ", ".join(repo.tables()))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
