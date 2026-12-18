"""本机录入页（Flask，仅监听 127.0.0.1）。

用法：
    python src/webapp/app.py --port 5173
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from flask import Flask, redirect, render_template, request, url_for  # noqa: E402
import yaml  # noqa: E402

from datasource import (DanjuanValuationSource, EastmoneyFundSource,  # noqa: E402
                        SinaUniverseSource)
from portfolio.models import CASH, DcaPlan  # noqa: E402
from valuation import build_view  # noqa: E402
from webapp.validation import validate_form  # noqa: E402

ROOT = SRC.parent
HOST = "127.0.0.1"
PORT = 5173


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
            _, target, holdings = repo.load_inputs()
            target_symbols = {str(t.get("symbol")) for t in target} - {CASH}
            holding_symbols = {str(k) for k in holdings}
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


def _pool() -> dict[str, str]:
    """可选池：新浪 etf_hq_fund 列表的 code -> name。"""
    src = SinaUniverseSource(cache_dir=ROOT / "cache" / "universe")
    df = src.etfs()
    return {str(c): str(n) for c, n in zip(df["code"], df["name"])}


def state_to_form(state: dict) -> dict:
    return {
        "cash": f"{float(state['cash']):.2f}",
        "holdings": [dict(symbol=s, shares=str(int(v)))
                     for s, v in state["holdings"].items()],
        "target": [dict(symbol=t["symbol"], weight=str(t["weight"]),
                        asset_class=t.get("asset_class", "equity"),
                        tier=t.get("tier", "core")) for t in state["target"]],
        "dca": [dict(symbol=p.symbol, amount=str(p.amount), period=p.period,
                     lot=str(p.lot),
                     next_date=p.next_date.isoformat() if p.next_date else "")
                for p in state["dca"]],
    }


def form_from_request(rf) -> dict:
    hs = rf.getlist("h_symbol")
    hsh = rf.getlist("h_shares")
    holdings = [dict(symbol=a, shares=b) for a, b in zip(hs, hsh)]
    ts = rf.getlist("t_symbol")
    tw = rf.getlist("t_weight")
    tc = rf.getlist("t_class")
    tt = rf.getlist("t_tier")
    target = [dict(symbol=a, weight=b, asset_class=c, tier=d)
              for a, b, c, d in zip(ts, tw, tc, tt)]
    ds = rf.getlist("d_symbol")
    da = rf.getlist("d_amount")
    dp = rf.getlist("d_period")
    dl = rf.getlist("d_lot")
    dn = rf.getlist("d_next")
    dca = [dict(symbol=a, amount=b, period=c, lot=d, next_date=e)
           for a, b, c, d, e in zip(ds, da, dp, dl, dn)]
    return dict(cash=rf.get("cash", ""), holdings=holdings, target=target, dca=dca)


def load_state(repo) -> dict:
    cash, target, holdings = repo.load_inputs()
    return dict(cash=cash, target=target, holdings=holdings, dca=repo.list_dca())


def save_state(repo, state: dict) -> None:
    repo.save_inputs(state["cash"], state["target"], state["holdings"])
    old = {p.symbol for p in repo.list_dca()}
    new = {d["symbol"] for d in state["dca"]}
    for sym in old - new:
        repo.delete_dca(sym)
    for d in state["dca"]:
        repo.upsert_dca(DcaPlan(symbol=d["symbol"], amount=d["amount"],
                                lot=d["lot"], period=d["period"],
                                next_date=d["next_date"]))


def create_app(repo, get_pool=None, valuation_provider=None) -> Flask:
    app = Flask(__name__)
    pool_fn = get_pool or _pool
    if valuation_provider is None:
        valuation_provider = _make_valuation_provider(repo, _load_settings())

    @app.get("/")
    def index():
        message = "已保存" if request.args.get("saved") else None
        return render_template("form.html", form=state_to_form(load_state(repo)),
                               errors=[], message=message)

    @app.get("/valuation")
    def valuation():
        try:
            view = valuation_provider()
        except Exception as e:  # noqa: BLE001
            view = dict(groups=[], data_date=None,
                        errors=[f"页面数据加载失败：{type(e).__name__}: {e}"])
        return render_template("valuation.html", view=view)

    @app.post("/save")
    def save():
        form = form_from_request(request.form)
        try:
            pool = pool_fn()
        except Exception as e:  # noqa: BLE001
            errors = [f"加载可选池失败：{type(e).__name__}: {e}"]
            return render_template("form.html", form=form, errors=errors,
                                   message=None), 400
        state, errors = validate_form(form, pool)
        if errors:
            return render_template("form.html", form=form, errors=errors,
                                   message=None), 400
        save_state(repo, state)
        return redirect(url_for("index", saved="1"), code=303)

    return app


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="本机录入页（仅 127.0.0.1）")
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args(argv)

    from db import Repo, connect
    conn = connect()
    repo = Repo(conn)
    repo.ensure_schema()
    app = create_app(repo)
    print(f"local entry page: http://{HOST}:{args.port}")
    print(f"valuation page:   http://{HOST}:{args.port}/valuation")
    app.run(host=HOST, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
