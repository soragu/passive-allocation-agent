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
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from flask import Flask, redirect, render_template, request  # noqa: E402
import yaml  # noqa: E402

from datasource import (DanjuanValuationSource, EastmoneyFundSource,  # noqa: E402
                        SinaUniverseSource)
from fundpool import (BUCKETS, BUCKET_LABELS, CATEGORY_LABELS,  # noqa: E402
                      DEFAULT_WEIGHTS_PCT, build_catalog, parse_codes,
                      parse_positive, parse_weights_pct, plan_summary,
                      validate_selection)
from trades import TradeError, initial_offers  # noqa: E402
from valuation import build_view  # noqa: E402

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


def create_app(repo, valuation_provider=None, catalog_provider=None) -> Flask:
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

    def catalog_and_error():
        try:
            return catalog_provider(), None
        except Exception as e:  # noqa: BLE001
            return None, f"基金池数据不可用：{type(e).__name__}: {e}"

    def render_wizard(step, state, errors, **kw):
        return _render_wizard(step, state, errors, start_pct=start_pct, **kw)

    # ------------------------------------------------------------ plan page
    def render_plan(error=None):
        plan = repo.latest_plan()
        rows: list[dict] = []
        pending: list[dict] = []
        history: list[dict] = []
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
        return render_template(
            "plan.html", plan=plan, rows=rows, pending=pending, history=history,
            error=error,
            created=request.args.get("created") == "1",
            updated=request.args.get("updated") == "1",
            status_labels={"active": "进行中", "paused": "已暂停", "ended": "已结束"})

    @app.get("/")
    def plan_page():
        return render_plan()

    # ------------------------------------------------------------ wizard
    @app.get("/plan/new")
    def plan_new():
        if repo.latest_plan() is not None:
            return redirect("/")
        return render_wizard(1, {}, [])

    @app.post("/plan/new")
    def plan_new_post():
        if repo.latest_plan() is not None:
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
        if repo.latest_plan() is None:
            return redirect("/")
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

    # ------------------------------------------------------------ valuation
    @app.get("/valuation")
    def valuation():
        try:
            view = valuation_provider()
        except Exception as e:  # noqa: BLE001
            view = dict(
                data_date=None, groups=[],
                errors=[f"页面数据加载失败：{type(e).__name__}: {e}"])
        return render_template("valuation.html", view=view)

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
