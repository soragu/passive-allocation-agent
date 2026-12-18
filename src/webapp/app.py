"""本机 Web 入口（Flask，仅监听 127.0.0.1）。

页面：
- `/` 计划页（无计划 → 开始定投计划入口；有计划 → 计划状态与选基）
- `/plan/new` 六步向导（本 issue 只做到创建计划；成交确认在 #12 起）
- `/valuation` 宽基估值页

用法：
    python src/webapp/app.py --port 5173
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from flask import Flask, redirect, render_template, request  # noqa: E402
import yaml  # noqa: E402

from datasource import (DanjuanValuationSource, EastmoneyFundSource,  # noqa: E402
                        SinaUniverseSource)
from datasource.eastmoney import EastmoneyPriceSource  # noqa: E402
from fundpool import (BUCKETS, BUCKET_LABELS, CATEGORY_LABELS,  # noqa: E402
                      DEFAULT_WEIGHTS_PCT, build_catalog, parse_codes,
                      parse_positive, parse_weights_pct, plan_summary,
                      validate_selection, validate_watch, WATCH_CATEGORIES)
from trades import TradeError, initial_offers  # noqa: E402
from strategy import evaluate_daily  # noqa: E402
from valuation import build_view, classify  # noqa: E402

ROOT = SRC.parent
HOST = "127.0.0.1"
PORT = 5173

ACTION_LABELS = {"buy": "买入", "sell": "卖出"}
KIND_LABELS = {"initial": "初始买入", "pyramid": "金字塔买入", "tp": "止盈",
               "dca": "周定投", "rebalance": "再平衡"}
STATUS_LABELS = {"pending": "待确认", "confirmed": "已确认", "skipped": "已跳过"}


def _load_settings() -> dict:
    path = ROOT / "config" / "settings.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _make_valuation_provider(repo, cfg: dict):
    """组装「宽基估值」页的视图模型：各数据源独立降级，不抛异常。"""
    vcfg = (cfg or {}).get("valuation") or {}
    indices_cfg = vcfg.get("indices") or []
    thresholds = vcfg.get("thresholds") or {}
    ttl = float(vcfg.get("cache_ttl_hours") or 6) * 3600

    def provider() -> dict:
        errors: list[str] = []

        val_rows: list[dict] = []
        try:
            val_rows = DanjuanValuationSource(
                cache_dir=ROOT / "cache" / "valuation", ttl_seconds=ttl).indices()
        except Exception as e:  # noqa: BLE001
            errors.append(f"估值数据不可用：{type(e).__name__}: {e}")

        etf_rows: list[dict] = []
        try:
            df = SinaUniverseSource(cache_dir=ROOT / "cache" / "universe").etfs()
            etf_rows = df.to_dict("records")
        except Exception as e:  # noqa: BLE001
            errors.append(f"ETF 列表不可用：{type(e).__name__}: {e}")

        fund_rows: list[dict] = []
        fund_types: dict[str, str] = {}
        try:
            fs = EastmoneyFundSource(cache_dir=ROOT / "cache" / "valuation",
                                     ttl_seconds=ttl)
            fund_rows = fs.nav()
            fund_types = fs.types()
        except Exception as e:  # noqa: BLE001
            errors.append(f"场外基金数据不可用：{type(e).__name__}: {e}")

        target_symbols: set[str] = set()
        holding_symbols: set[str] = set()
        try:
            target_symbols = repo.plan_fund_symbols()
            holding_symbols = repo.holding_symbols()
        except Exception as e:  # noqa: BLE001
            errors.append(f"读取我的配置失败：{type(e).__name__}: {e}")

        view = build_view(
            indices_cfg=indices_cfg, valuation_rows=val_rows,
            etf_rows=etf_rows, fund_rows=fund_rows, fund_types=fund_types,
            target_symbols=target_symbols, holding_symbols=holding_symbols,
            thresholds=thresholds)
        view["errors"] = errors + view.get("errors", [])
        return view

    return provider


def _make_catalog_provider(cfg: dict):
    """基金池目录（场内 ETF + 场外基金 + 基金类型）：选基校验用。"""
    ttl = float(((cfg or {}).get("valuation") or {}).get("cache_ttl_hours") or 6) * 3600

    def provider() -> dict:
        etf_rows = SinaUniverseSource(
            cache_dir=ROOT / "cache" / "universe").etfs().to_dict("records")
        fs = EastmoneyFundSource(cache_dir=ROOT / "cache" / "valuation",
                                 ttl_seconds=ttl)
        return build_catalog(etf_rows, fs.nav(), fs.types())

    return provider


def _now_cn_date() -> str:
    """当前北京时间日期（YYYY-MM-DD）；不依赖 tzdata。"""
    return (datetime.utcnow() + timedelta(hours=8)).date().isoformat()


def _make_market_provider(cfg: dict):
    """日检用行情 / 估值快照：最新交易日、各偏股基金价格与日期、各指数综合分位。"""
    ttl = float(((cfg or {}).get("valuation") or {}).get("cache_ttl_hours") or 6) * 3600

    def provider(equity_funds):
        price_src = EastmoneyPriceSource(cache_dir=ROOT / "cache" / "price")
        idx = price_src.daily_index("000300")
        data_date = str(idx.iloc[-1]["date"])[:10]
        run_date = _now_cn_date()

        vals = DanjuanValuationSource(
            cache_dir=ROOT / "cache" / "valuation", ttl_seconds=ttl).indices()
        scores = {
            r["code"]: {"score": classify(r.get("pe_pct"), r.get("pb_pct"))["score"],
                        "date": r.get("data_date")}
            for r in vals
        }

        prices: dict[str, dict] = {}
        nav_rows = None
        for fund in equity_funds or []:
            symbol = fund["symbol"]
            if (fund.get("venue") or "etf") == "etf":
                df = price_src.daily(symbol)
                if len(df):
                    last = df.iloc[-1]
                    prices[symbol] = {"price": float(last["close"]),
                                      "date": str(last["date"])[:10]}
            else:
                if nav_rows is None:
                    fs = EastmoneyFundSource(cache_dir=ROOT / "cache" / "valuation",
                                             ttl_seconds=ttl)
                    nav_rows = {r["code"]: r for r in fs.nav()}
                row = nav_rows.get(symbol)
                if row:
                    prices[symbol] = {"price": float(row["nav"]),
                                      "date": row.get("date")}
        return {"run_date": run_date, "data_date": data_date,
                "prices": prices, "scores": scores}

    return provider


# ---------------------------------------------------------------- wizard helpers
def _parse_state(raw) -> dict:
    try:
        obj = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _label_rows(rows: list[dict]) -> list[dict]:
    for r in rows:
        r["bucket_label"] = BUCKET_LABELS.get(r.get("bucket"), r.get("bucket"))
        r["category_label"] = CATEGORY_LABELS.get(r.get("category"), r.get("category"))
    return rows


def _build_spec(state: dict, catalog, indices_cfg):
    """校验「选基 + 桶权重 + 月闲置资金」；返回 (spec, errors)。"""
    funds, errors = validate_selection(
        state.get("codes") or {}, catalog, indices_cfg)
    weights, werrs = parse_weights_pct(state.get("weights") or {})
    errors += werrs
    monthly, merr = parse_positive(state.get("monthly"), "月闲置资金")
    if merr:
        errors.append(merr)
    if errors:
        return None, errors
    return {"funds": funds, "weights": weights, "monthly": monthly}, []


def _render_wizard(step: int, state: dict, errors: list[str], *,
                   start_pct: float, rows=None, spec=None,
                   initial_total=None, leftover=None):
    codes = state.get("codes") or {}
    weights = state.get("weights") or {}
    return render_template(
        "plan_new.html",
        step=step,
        state_json=json.dumps(state, ensure_ascii=False),
        errors=errors,
        codes_text={b: "\n".join(codes.get(b) or []) for b in BUCKETS},
        weights_form={b: weights.get(b, DEFAULT_WEIGHTS_PCT[b]) for b in BUCKETS},
        monthly=state.get("monthly") or "",
        total=state.get("total") or "",
        rows=_label_rows(rows or []),
        spec=spec or {},
        initial_total=initial_total,
        leftover=leftover,
        start_pct=start_pct,
        bucket_labels=BUCKET_LABELS,
        category_labels=CATEGORY_LABELS,
    )


def create_app(repo, valuation_provider=None, catalog_provider=None,
               market_provider=None) -> Flask:
    app = Flask(__name__)
    cfg = _load_settings()
    vcfg = (cfg or {}).get("valuation") or {}
    indices_cfg = vcfg.get("indices") or []
    thresholds = vcfg.get("thresholds") or {}
    start_pct = float(thresholds.get("low", 0.30))
    high_pct = float(thresholds.get("high", 0.70))

    if valuation_provider is None:
        valuation_provider = _make_valuation_provider(repo, cfg)
    if catalog_provider is None:
        catalog_provider = _make_catalog_provider(cfg)
    if market_provider is None:
        market_provider = _make_market_provider(cfg)

    def catalog_and_error():
        try:
            return catalog_provider(), None
        except Exception as e:  # noqa: BLE001
            return None, f"基金池数据不可用：{type(e).__name__}: {e}"

    def market_and_error(equity_funds):
        try:
            return market_provider(equity_funds), None
        except Exception as e:  # noqa: BLE001
            return None, f"行情/估值数据不可用：{type(e).__name__}: {e}"

    def open_plan():
        p = repo.latest_plan()
        return p if p is not None and p.get("status") in ("active", "paused") else None

    def rebalance_preview(plan, funds):
        """按计划内资产（现金 + 计划基金持仓）计算 40/10/50 的再平衡建议。"""
        catalog, cerr = catalog_and_error()
        if cerr:
            return None, [cerr]
        errors: list[str] = []
        prices: dict[str, float] = {}
        for f in funds:
            info = catalog.get(f["symbol"])
            p = getattr(info, "price", None)
            if p is None or float(p) <= 0:
                errors.append(f"{f['symbol']}（{f.get('name', '')}）缺少最新价格，无法再平衡")
            else:
                prices[f["symbol"]] = float(p)
        if errors:
            return None, errors
        holdings = repo.holdings_map()
        cash = repo.account_cash()
        total = cash + sum(float(holdings.get(f["symbol"], 0) or 0) * prices[f["symbol"]]
                           for f in funds)
        weights = {"equity": float(plan["equity_weight"]),
                   "gold": float(plan["gold_weight"]),
                   "defensive": float(plan["defensive_weight"])}
        buckets = ("equity", "gold", "defensive")
        counts = {b: sum(1 for f in funds if f.get("bucket") == b) for b in buckets}
        rows, trades = [], []
        for f in funds:
            b = f.get("bucket")
            n = counts.get(b) or 1
            price = prices[f["symbol"]]
            target_amount = weights[b] * total / n
            venue = f.get("venue") or "etf"
            if venue == "etf":
                target_shares = float(int(target_amount / price / 100.0) * 100)
            else:
                target_shares = round(target_amount / price + 1e-12, 2)
            cur_shares = float(holdings.get(f["symbol"], 0) or 0)
            delta = target_shares - cur_shares
            rows.append(dict(
                symbol=f["symbol"], name=f.get("name", ""), bucket=b,
                bucket_label=BUCKET_LABELS.get(b, b),
                current_shares=cur_shares, target_shares=target_shares,
                delta_shares=delta, delta_amount=delta * price, price=price))
            if abs(delta) > 1e-9:
                trades.append(dict(
                    symbol=f["symbol"], bucket=b,
                    action="buy" if delta > 0 else "sell", kind="rebalance",
                    shares=abs(delta), price=price))
        cash_after = cash - sum(
            t["shares"] * t["price"] * (1 if t["action"] == "buy" else -1)
            for t in trades)
        if cash_after < -0.01:
            errors.append(f"现金不足：再平衡后现金将为 {cash_after:.2f}，未生成建议")
        return dict(total=total, cash=cash, rows=rows, trades=trades,
                    cash_after=cash_after), errors

    def render_wizard(step, state, errors, **kw):
        return _render_wizard(step, state, errors, start_pct=start_pct, **kw)

    # ------------------------------------------------------------ plan page
    def render_plan(error=None, notices=None):
        plan = repo.latest_plan()
        rows: list[dict] = []
        pending: list[dict] = []
        history: list[dict] = []
        round_rows: list[dict] = []
        if plan is not None:
            funds = repo.plan_funds(plan["plan_id"])
            weights = {"equity": float(plan["equity_weight"]),
                       "gold": float(plan["gold_weight"]),
                       "defensive": float(plan["defensive_weight"])}
            rows = _label_rows(plan_summary(
                funds, weights, float(plan["total_capital"]),
                float(plan["monthly_amount"])))
            for t in repo.trades(plan["plan_id"]):
                t["action_label"] = ACTION_LABELS.get(t.get("action"), t.get("action"))
                t["kind_label"] = KIND_LABELS.get(t.get("kind"), t.get("kind"))
                t["status_label"] = STATUS_LABELS.get(t.get("status"), t.get("status"))
                t["bucket_label"] = BUCKET_LABELS.get(t.get("bucket"), t.get("bucket"))
                t["category_label"] = CATEGORY_LABELS.get(t.get("category"), t.get("category"))
                if t.get("status") == "pending":
                    t["suggest_amount"] = float(t["suggest_shares"]) * float(t["suggest_price"])
                    pending.append(t)
                else:
                    if t.get("exec_shares") is not None and t.get("exec_price") is not None:
                        t["amount"] = float(t["exec_shares"]) * float(t["exec_price"])
                    else:
                        t["amount"] = None
                    history.append(t)
            by_round: dict[int, list[float]] = {}
            tp_by_round: dict[int, list[float]] = {}
            for lv in repo.round_levels(plan["plan_id"]):
                if lv.get("kind") == "pyramid":
                    by_round.setdefault(int(lv["round_id"]), []).append(
                        float(lv["level_pct"]))
                elif lv.get("kind") == "tp":
                    tp_by_round.setdefault(int(lv["round_id"]), []).append(
                        float(lv["level_pct"]))
            round_by_symbol = {r["symbol"]: r for r in repo.active_rounds(plan["plan_id"])}
            equity_rows = [row for row in rows if row.get("bucket") == "equity"]
            weekly_each = float(plan["monthly_amount"]) / 4.0 / (len(equity_rows) or 1)
            for row in rows:
                if row.get("bucket") != "equity":
                    continue
                rd = round_by_symbol.get(row["symbol"])
                if rd is None:
                    round_rows.append(dict(symbol=row["symbol"], name=row["name"],
                                           active=False, weekly=weekly_each))
                else:
                    lvls = sorted(set(by_round.get(int(rd["round_id"]), [])))
                    tps = tp_by_round.get(int(rd["round_id"]), [])
                    round_rows.append(dict(
                        symbol=row["symbol"], name=row["name"], active=True,
                        base_price=float(rd["base_price"]),
                        started_on=rd.get("started_on"),
                        levels_text="、".join(
                            f"-{int(round(x * 100))}%" for x in lvls) or "—",
                        next_dca_on=rd.get("next_dca_on"),
                        weekly=weekly_each,
                        tp_rule_label={"target": "目标止盈", "valuation": "估值止盈"}
                        .get(rd.get("tp_rule"), "未触发"),
                        tp_text="、".join(
                            f"卖 {int(round(x * 100))}%" for x in tps) or "—"))
        return render_template(
            "plan.html", plan=plan, rows=rows, pending=pending, history=history,
            error=error, notices=notices or [], round_rows=round_rows,
            created=request.args.get("created") == "1",
            updated=request.args.get("updated") == "1",
            status_labels={"active": "进行中", "paused": "已暂停", "ended": "已结束"})

    @app.get("/")
    def plan_page():
        return render_plan()

    # ------------------------------------------------------------ wizard
    @app.get("/plan/new")
    def plan_new():
        if open_plan() is not None:
            return redirect("/")
        return render_wizard(1, {}, [])

    @app.post("/plan/new")
    def plan_new_post():
        if open_plan() is not None:
            return redirect("/")
        form = request.form
        try:
            step = int(form.get("step") or "1")
        except ValueError:
            return redirect("/plan/new")
        action = (form.get("action") or "next").strip()
        state = _parse_state(form.get("state"))

        if action == "back":
            return render_wizard(max(1, step - 1), state, [])

        if step == 1:
            return render_wizard(2, state, [])

        if step == 2:
            state = {
                "codes": {b: parse_codes(form.get(f"codes_{b}", "")) for b in BUCKETS},
                "monthly": (form.get("monthly") or "").strip(),
                "weights": {b: (form.get(f"w_{b}") or "").strip() for b in BUCKETS},
            }
            catalog, cerr = catalog_and_error()
            if cerr:
                return render_wizard(2, state, [cerr])
            _spec, errors = _build_spec(state, catalog, indices_cfg)
            if errors:
                return render_wizard(2, state, errors)
            return render_wizard(3, state, [])

        if step == 3:
            return render_wizard(4, state, [])

        if step == 4:
            state = dict(state)
            state["total"] = (form.get("total") or "").strip()
            catalog, cerr = catalog_and_error()
            if cerr:
                return render_wizard(4, state, [cerr])
            spec, errors = _build_spec(state, catalog, indices_cfg)
            if not errors:
                total, terr = parse_positive(state["total"], "计划总资金")
                if terr:
                    errors.append(terr)
            if errors:
                return render_wizard(4, state, errors)
            rows = _label_rows(plan_summary(
                spec["funds"], spec["weights"], total, spec["monthly"]))
            initial_total = sum(r["initial"] for r in rows)
            return render_wizard(
                5, state, [], rows=rows, spec={**spec, "total": total},
                initial_total=initial_total, leftover=total - initial_total)

        if step == 5 and action == "confirm":
            catalog, cerr = catalog_and_error()
            if cerr:
                return render_wizard(5, state, [cerr])
            spec, errors = _build_spec(state, catalog, indices_cfg)
            total, terr = parse_positive(state.get("total"), "计划总资金")
            if terr:
                errors.append(terr)
            rows = None
            initial_total = leftover = None
            offers = None
            if not errors:
                rows = _label_rows(plan_summary(
                    spec["funds"], spec["weights"], total, spec["monthly"]))
                initial_total = sum(r["initial"] for r in rows)
                leftover = total - initial_total
                offers, errors = initial_offers(rows, catalog)
            if errors:
                if rows is not None:
                    return render_wizard(
                        5, state, errors, rows=rows,
                        spec={**spec, "total": total},
                        initial_total=initial_total, leftover=leftover)
                return render_wizard(5, state, errors)
            repo.create_plan(
                total_capital=total, monthly_amount=spec["monthly"],
                start_pct=start_pct, high_pct=high_pct,
                weights=spec["weights"], funds=spec["funds"],
                trades=offers)
            return redirect("/?created=1")

        return redirect("/plan/new")

    # ------------------------------------------------------------ trades
    @app.post("/plan/trades/<int:trade_id>")
    def trade_action(trade_id: int):
        plan = repo.latest_plan()
        if plan is None:
            return redirect("/")
        if plan.get("status") == "ended":
            return render_plan(error="计划已结束，不能修改"), 400
        action = (request.form.get("action") or "").strip()
        if action == "skip":
            try:
                repo.skip_trade(trade_id)
            except TradeError as e:
                return render_plan(error=str(e)), 400
            return redirect("/?updated=1")
        if action == "confirm":
            try:
                exec_price = float(request.form.get("exec_price") or "")
                exec_shares = float(request.form.get("exec_shares") or "")
            except ValueError:
                return render_plan(error="实际成交价与实际份额必须是数字"), 400
            try:
                repo.confirm_trade(trade_id, exec_price, exec_shares)
            except TradeError as e:
                return render_plan(error=str(e)), 400
            return redirect("/?updated=1")
        return redirect("/")

    # ------------------------------------------------------------ lifecycle
    @app.post("/plan/pause")
    def plan_pause():
        plan = repo.latest_plan()
        if plan is not None and plan.get("status") == "active":
            repo.set_plan_status(plan["plan_id"], "paused")
        return redirect("/")

    @app.post("/plan/resume")
    def plan_resume():
        plan = repo.latest_plan()
        if plan is not None and plan.get("status") == "paused":
            repo.set_plan_status(plan["plan_id"], "active")
        return redirect("/")

    @app.post("/plan/end")
    def plan_end():
        plan = repo.latest_plan()
        if plan is not None and plan.get("status") in ("active", "paused"):
            repo.set_plan_status(plan["plan_id"], "ended")
        return redirect("/")

    # ------------------------------------------------------------ rebalance
    @app.get("/plan/rebalance")
    def plan_rebalance():
        plan = repo.latest_plan()
        if plan is None:
            return redirect("/")
        if plan.get("status") != "active":
            return render_plan(notices=["只有进行中的计划可以手动再平衡"])
        funds = repo.plan_funds(plan["plan_id"])
        preview, errors = rebalance_preview(plan, funds)
        return render_template("rebalance.html", plan=plan,
                               preview=preview or {}, errors=errors)

    @app.post("/plan/rebalance/confirm")
    def plan_rebalance_confirm():
        plan = repo.latest_plan()
        if plan is None:
            return redirect("/")
        if plan.get("status") != "active":
            return render_plan(notices=["只有进行中的计划可以手动再平衡"])
        funds = repo.plan_funds(plan["plan_id"])
        preview, errors = rebalance_preview(plan, funds)
        if errors:
            return render_template("rebalance.html", plan=plan,
                                   preview=preview or {}, errors=errors)
        repo.add_suggestions(plan["plan_id"], preview["trades"], None, None,
                             close_rounds=True)
        return redirect("/?updated=1")

    # ------------------------------------------------------------ daily check
    @app.post("/plan/check")
    def plan_check():
        plan = repo.latest_plan()
        if plan is None:
            return redirect("/")
        if plan.get("status") != "active":
            return render_plan(notices=["计划当前不是进行中，未运行检查"])
        plan_id = int(plan["plan_id"])
        funds = repo.plan_funds(plan_id)
        equity = [f for f in funds if f.get("bucket") == "equity"]
        market, merr = market_and_error(equity)
        if merr:
            return render_plan(notices=[merr])
        pending_initial = {t["symbol"] for t in repo.trades(plan_id)
                           if t.get("status") == "pending"
                           and t.get("kind") == "initial"}
        result = evaluate_daily(
            plan=plan, funds=funds, rounds=repo.active_rounds(plan_id),
            levels=repo.round_levels(plan_id),
            pending_initial=pending_initial, market=market,
            holdings=repo.holdings_map(),
            confirmed_trades=[t for t in repo.trades(plan_id)
                              if t.get("status") == "confirmed"])
        if result["skipped"]:
            return render_plan(notices=[result["reason"]])
        suggestions = result["suggestions"]
        levels = result["levels"]
        round_updates = result.get("round_updates") or []
        if suggestions or levels or round_updates:
            repo.add_suggestions(plan_id, suggestions, levels, round_updates)
        notices = [f"已生成 {len(suggestions)} 条新建议"]
        notices.extend(result.get("errors") or [])
        return render_plan(notices=notices)

    # ------------------------------------------------------------ valuation
    def render_valuation(error=None):
        try:
            view = valuation_provider()
        except Exception as e:  # noqa: BLE001
            view = dict(
                data_date=None, groups=[],
                errors=[f"页面数据加载失败：{type(e).__name__}: {e}"])
        try:
            watch = repo.watchlist()
        except Exception:  # noqa: BLE001
            watch = []
        return render_template("valuation.html", view=view, watchlist=watch,
                               watch_error=error, watch_categories=WATCH_CATEGORIES)

    @app.get("/valuation")
    def valuation():
        return render_valuation()

    @app.post("/valuation/watchlist")
    def valuation_watchlist():
        form = request.form
        action = (form.get("action") or "").strip()
        code = (form.get("code") or "").strip()
        if action == "remove":
            repo.remove_watch(code)
            return redirect("/valuation")
        if action == "add":
            catalog, cerr = catalog_and_error()
            if cerr:
                return render_valuation(cerr), 400
            item, err = validate_watch(
                code, (form.get("category") or "").strip(), catalog)
            if err:
                return render_valuation(err), 400
            try:
                repo.add_watch(item["code"], item["name"], item["category"])
            except ValueError as e:
                return render_valuation(str(e)), 400
            return redirect("/valuation")
        return redirect("/valuation")

    return app


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="本机 Web（仅 127.0.0.1）")
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args(argv)

    from db import Repo, connect
    conn = connect()
    repo = Repo(conn)
    repo.ensure_schema()
    app = create_app(repo)
    print(f"plan page:        http://{HOST}:{args.port}/")
    print(f"valuation page:   http://{HOST}:{args.port}/valuation")
    app.run(host=HOST, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
