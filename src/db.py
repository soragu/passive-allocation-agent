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

from trades import TradeError, confirm_effect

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

    def holdings_map(self) -> dict[str, float]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT SYMBOL, SHARES FROM HOLDINGS")
            return {str(r[0]): float(r[1]) for r in cur}

    def account_cash(self) -> float:
        with self.conn.cursor() as cur:
            cur.execute("SELECT CASH_BALANCE FROM ACCOUNT WHERE ID = 1")
            row = cur.fetchone()
            return float(row[0]) if row else 0.0

    # ---------------------------------------------------------------- watchlist
    def watchlist(self) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT CODE, NAME, CATEGORY, ADDED_AT
                  FROM WATCHLIST
                 ORDER BY ADDED_AT, CODE
            """)
            cols = [d[0].lower() for d in cur.description]
            return [dict(zip(cols, r)) for r in cur]

    def add_watch(self, code: str, name: str, category: str):
        try:
            with self.conn.cursor() as cur:
                cur.execute("SELECT 1 FROM WATCHLIST WHERE CODE = :c",
                            dict(c=str(code)))
                if cur.fetchone() is not None:
                    raise ValueError("该基金已在自选中")
                cur.execute("""
                    INSERT INTO WATCHLIST (CODE, NAME, CATEGORY)
                    VALUES (:code, :name, :category)
                """, dict(code=str(code), name=str(name), category=str(category)))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def remove_watch(self, code: str) -> int:
        try:
            with self.conn.cursor() as cur:
                cur.execute("DELETE FROM WATCHLIST WHERE CODE = :c", dict(c=str(code)))
                n = int(cur.rowcount or 0)
            self.conn.commit()
            return n
        except Exception:
            self.conn.rollback()
            raise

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
                    weights, funds, trades=None) -> int:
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
                if trades:
                    cur.executemany("""
                        INSERT INTO TRADE_RECORD (PLAN_ID, SYMBOL, BUCKET, ACTION, KIND,
                                                  SUGGEST_SHARES, SUGGEST_PRICE)
                        VALUES (:plan_id, :symbol, :bucket, :action, :kind,
                                :suggest_shares, :suggest_price)
                    """, [dict(
                        plan_id=plan_id, symbol=t["symbol"], bucket=t.get("bucket"),
                        action=t.get("action") or "buy",
                        kind=t.get("kind") or "initial",
                        suggest_shares=float(t["shares"]),
                        suggest_price=float(t["price"])) for t in trades])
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

    # ---------------------------------------------------------------- trades
    def trades(self, plan_id: int) -> list[dict]:
        """计划下全部建议与成交记录（pending 在前，其余按 ID）。"""
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT t.ID, t.PLAN_ID, t.ROUND_ID, t.SYMBOL,
                       f.NAME, t.BUCKET, f.CATEGORY, f.VENUE,
                       t.ACTION, t.KIND, t.SUGGEST_SHARES, t.SUGGEST_PRICE,
                       t.EXEC_SHARES, t.EXEC_PRICE, t.EXEC_ON, t.STATUS,
                       t.CREATED_AT, t.CONFIRMED_AT
                  FROM TRADE_RECORD t
                  LEFT JOIN PLAN_FUND f
                    ON f.PLAN_ID = t.PLAN_ID AND f.SYMBOL = t.SYMBOL
                 WHERE t.PLAN_ID = :plan_id
                 ORDER BY CASE t.STATUS WHEN 'pending' THEN 0 ELSE 1 END, t.ID
            """, dict(plan_id=int(plan_id)))
            cols = [d[0].lower() for d in cur.description]
            return [dict(zip(cols, r)) for r in cur]

    def confirm_trade(self, trade_id: int, exec_price: float, exec_shares: float):
        """确认一笔建议的成交：校验现金/持仓 → 更新账户与持仓 → 标记 confirmed（事务）。"""
        try:
            with self.conn.cursor() as cur:
                cur.execute("""
                    SELECT ID, SYMBOL, ACTION, STATUS, PLAN_ID, BUCKET, KIND, ROUND_ID
                      FROM TRADE_RECORD
                     WHERE ID = :id
                       FOR UPDATE
                """, dict(id=int(trade_id)))
                row = cur.fetchone()
                if row is None:
                    raise TradeError("建议不存在")
                if str(row[3]) != "pending":
                    raise TradeError("该建议已处理，不能重复确认")
                symbol, action = str(row[1]), str(row[2])
                plan_id = int(row[4])
                bucket = row[5]
                kind = row[6]
                trade_round_id = row[7]
                cur.execute("SELECT CASH_BALANCE FROM ACCOUNT WHERE ID = 1")
                crow = cur.fetchone()
                cash = float(crow[0]) if crow else 0.0
                cur.execute("SELECT SHARES FROM HOLDINGS WHERE SYMBOL = :s",
                            dict(s=symbol))
                hrow = cur.fetchone()
                held = float(hrow[0]) if hrow else 0.0
                error, new_cash, new_held = confirm_effect(
                    action, exec_shares, exec_price, cash, held)
                if error:
                    raise TradeError(error)
                cur.execute("""
                    UPDATE ACCOUNT
                       SET CASH_BALANCE = :cash, UPDATED_AT = SYSTIMESTAMP
                     WHERE ID = 1
                """, dict(cash=new_cash))
                if cur.rowcount == 0:
                    cur.execute(
                        "INSERT INTO ACCOUNT (ID, CASH_BALANCE) VALUES (1, :cash)",
                        dict(cash=new_cash))
                if new_held <= 0:
                    cur.execute("DELETE FROM HOLDINGS WHERE SYMBOL = :s",
                                dict(s=symbol))
                else:
                    cur.execute("""
                        MERGE INTO HOLDINGS t
                        USING (SELECT :sym_m AS SYMBOL FROM dual) s
                           ON (t.SYMBOL = s.SYMBOL)
                        WHEN MATCHED THEN
                            UPDATE SET t.SHARES = :shares_upd,
                                       t.UPDATED_AT = SYSTIMESTAMP
                        WHEN NOT MATCHED THEN
                            INSERT (SYMBOL, SHARES) VALUES (:sym_ins, :shares_ins)
                    """, dict(sym_m=symbol, shares_upd=new_held,
                              sym_ins=symbol, shares_ins=new_held))
                cur.execute("""
                    UPDATE TRADE_RECORD
                       SET EXEC_SHARES = :shares, EXEC_PRICE = :price,
                           EXEC_ON = TRUNC(SYSDATE), STATUS = 'confirmed',
                           CONFIRMED_AT = SYSTIMESTAMP
                     WHERE ID = :id
                """, dict(shares=float(exec_shares), price=float(exec_price),
                          id=int(trade_id)))
                if str(kind) == "initial" and str(bucket) == "equity":
                    cur.execute("""
                        SELECT COUNT(*) FROM STRATEGY_ROUND
                         WHERE PLAN_ID = :p AND SYMBOL = :s AND STATUS = 'active'
                    """, dict(p=plan_id, s=symbol))
                    if int(cur.fetchone()[0]) > 0:
                        raise TradeError("该基金已有进行中的轮次，不能重复建仓")
                    rid = cur.var(int)
                    cur.execute("""
                        INSERT INTO STRATEGY_ROUND
                            (PLAN_ID, SYMBOL, STARTED_ON, BASE_PRICE, NEXT_DCA_ON, STATUS)
                        VALUES (:plan_id, :symbol, TRUNC(SYSDATE), :price,
                                TRUNC(SYSDATE) + 7, 'active')
                        RETURNING ROUND_ID INTO :rid
                    """, dict(plan_id=plan_id, symbol=symbol,
                              price=float(exec_price), rid=rid))
                    round_id = int(rid.getvalue()[0])
                    cur.execute("""
                        UPDATE TRADE_RECORD SET ROUND_ID = :round_id WHERE ID = :id
                    """, dict(round_id=round_id, id=int(trade_id)))
                if action == "sell" and trade_round_id is not None:
                    cur.execute("""
                        SELECT SUM(CASE WHEN ACTION = 'buy' THEN EXEC_SHARES
                                        ELSE -EXEC_SHARES END)
                          FROM TRADE_RECORD
                         WHERE ROUND_ID = :r AND STATUS = 'confirmed'
                    """, dict(r=int(trade_round_id)))
                    remaining = cur.fetchone()[0] or 0
                    if float(remaining) <= 1e-9:
                        cur.execute("""
                            UPDATE STRATEGY_ROUND
                               SET STATUS = 'closed', ENDED_ON = TRUNC(SYSDATE)
                             WHERE ROUND_ID = :r
                        """, dict(r=int(trade_round_id)))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def skip_trade(self, trade_id: int):
        """跳过一条待确认建议（不改账户）。"""
        try:
            with self.conn.cursor() as cur:
                cur.execute("""
                    UPDATE TRADE_RECORD
                       SET STATUS = 'skipped', CONFIRMED_AT = SYSTIMESTAMP
                     WHERE ID = :id AND STATUS = 'pending'
                """, dict(id=int(trade_id)))
                if cur.rowcount == 0:
                    raise TradeError("该建议已处理或不存在")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ---------------------------------------------------------------- rounds
    def active_rounds(self, plan_id: int) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT ROUND_ID, PLAN_ID, SYMBOL, STARTED_ON, BASE_PRICE,
                       ORIGINAL_SHARES, TP_RULE, NEXT_DCA_ON, STATUS
                  FROM STRATEGY_ROUND
                 WHERE PLAN_ID = :plan_id AND STATUS = 'active'
                 ORDER BY ROUND_ID
            """, dict(plan_id=int(plan_id)))
            cols = [d[0].lower() for d in cur.description]
            return [dict(zip(cols, r)) for r in cur]

    def round_levels(self, plan_id: int) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT l.ID, l.ROUND_ID, l.KIND, l.LEVEL_PCT, l.TRIGGERED_ON,
                       l.PRICE, l.SHARES
                  FROM STRATEGY_LEVEL l
                  JOIN STRATEGY_ROUND r ON r.ROUND_ID = l.ROUND_ID
                 WHERE r.PLAN_ID = :plan_id
                 ORDER BY l.ROUND_ID, l.ID
            """, dict(plan_id=int(plan_id)))
            cols = [d[0].lower() for d in cur.description]
            return [dict(zip(cols, r)) for r in cur]

    def add_suggestions(self, plan_id: int, suggestions=None, levels=None,
                        round_updates=None, close_rounds: bool = False) -> int:
        """把一次检查产生的建议、已触发档位与轮次更新落库（同一事务）。"""
        suggestions = suggestions or []
        levels = levels or []
        round_updates = round_updates or []
        if not suggestions and not levels and not round_updates and not close_rounds:
            return 0
        try:
            with self.conn.cursor() as cur:
                if close_rounds:
                    cur.execute("""
                        UPDATE STRATEGY_ROUND
                           SET STATUS = 'closed', ENDED_ON = TRUNC(SYSDATE),
                               ORIGINAL_SHARES = NULL, TP_RULE = NULL
                         WHERE PLAN_ID = :p AND STATUS = 'active'
                    """, dict(p=int(plan_id)))
                for upd in round_updates:
                    sets: list[str] = []
                    params: dict = dict(round_id=int(upd["round_id"]))
                    if upd.get("next_dca_on"):
                        sets.append("NEXT_DCA_ON = :next_dca_on")
                        params["next_dca_on"] = _as_date(upd["next_dca_on"])
                    if upd.get("original_shares") is not None:
                        sets.append("ORIGINAL_SHARES = :original_shares")
                        params["original_shares"] = float(upd["original_shares"])
                    if upd.get("tp_rule"):
                        sets.append("TP_RULE = :tp_rule")
                        params["tp_rule"] = upd["tp_rule"]
                    if sets:
                        cur.execute(
                            "UPDATE STRATEGY_ROUND SET " + ", ".join(sets)
                            + " WHERE ROUND_ID = :round_id", params)
                if levels:
                    cur.executemany("""
                        INSERT INTO STRATEGY_LEVEL
                            (ROUND_ID, KIND, LEVEL_PCT, TRIGGERED_ON, PRICE, SHARES)
                        VALUES (:round_id, :kind, :level_pct, TRUNC(SYSDATE),
                                :price, :shares)
                    """, [dict(round_id=int(lv["round_id"]),
                               kind=lv.get("kind") or "pyramid",
                               level_pct=float(lv["level_pct"]),
                               price=float(lv["price"]),
                               shares=float(lv.get("shares") or 0.0))
                          for lv in levels])
                if suggestions:
                    cur.executemany("""
                        INSERT INTO TRADE_RECORD
                            (PLAN_ID, ROUND_ID, SYMBOL, BUCKET, ACTION, KIND,
                             SUGGEST_SHARES, SUGGEST_PRICE)
                        VALUES (:plan_id, :round_id, :symbol, :bucket, :action,
                                :kind, :suggest_shares, :suggest_price)
                    """, [dict(plan_id=int(plan_id),
                               round_id=(int(s["round_id"])
                                         if s.get("round_id") is not None else None),
                               symbol=s["symbol"], bucket=s.get("bucket"),
                               action=s.get("action") or "buy",
                               kind=s.get("kind") or "initial",
                               suggest_shares=float(s["shares"]),
                               suggest_price=float(s["price"]))
                          for s in suggestions])
            self.conn.commit()
            return len(suggestions)
        except Exception:
            self.conn.rollback()
            raise

    def set_plan_status(self, plan_id: int, status: str):
        """切换计划状态；结束计划时把待确认建议一并标为 skipped。"""
        try:
            with self.conn.cursor() as cur:
                if status == "paused":
                    cur.execute("""
                        UPDATE PLAN SET STATUS = 'paused', PAUSED_AT = SYSTIMESTAMP
                         WHERE PLAN_ID = :p
                    """, dict(p=int(plan_id)))
                elif status == "active":
                    cur.execute("""
                        UPDATE PLAN SET STATUS = 'active', PAUSED_AT = NULL
                         WHERE PLAN_ID = :p
                    """, dict(p=int(plan_id)))
                elif status == "ended":
                    cur.execute("""
                        UPDATE PLAN SET STATUS = 'ended', ENDED_AT = SYSTIMESTAMP
                         WHERE PLAN_ID = :p
                    """, dict(p=int(plan_id)))
                    cur.execute("""
                        UPDATE TRADE_RECORD
                           SET STATUS = 'skipped', CONFIRMED_AT = SYSTIMESTAMP
                         WHERE PLAN_ID = :p AND STATUS = 'pending'
                    """, dict(p=int(plan_id)))
                else:
                    raise ValueError(f"unknown plan status: {status}")
            self.conn.commit()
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
