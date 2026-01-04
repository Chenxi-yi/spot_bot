from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List

import yaml
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from src.data.okx_public import OkxPublicClient, OkxConfig
from src.data.okx_private import OkxPrivateClient, OkxPrivateConfig

import os
from dotenv import load_dotenv

# ✅ NEW: include signals router
from src.api.signals import router as signals_router

# 启动服务器的指令
# uvicorn src.app.main:app --reload


app = FastAPI()
load_dotenv()

# ✅ NEW: register signals router
app.include_router(signals_router)


def _load_config():
    base_dir = Path(__file__).resolve().parents[1]  # D:\trading
    cfg_path = base_dir / "config" / "config.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(f"Missing config: {cfg_path}")
    return yaml.safe_load(cfg_path.read_text(encoding="utf-8"))


def _ms_to_utc_str(ms: str) -> str:
    dt = datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


@app.get("/", response_class=HTMLResponse)
def home():
    cfg = _load_config()
    symbols: List[str] = cfg["symbols"]
    tf_1h = cfg["timeframes"]["signal_tf"]
    tf_4h = cfg["timeframes"]["trend_tf"]

    okx_cfg = OkxConfig(
        base_url=cfg["okx"]["public_base_url"],
        timeout_sec=int(cfg["okx"]["timeout_sec"]),
    )
    client = OkxPublicClient(okx_cfg)

    rows = []
    try:
        for s in symbols:
            ticker = client.get_ticker(s)
            last = ticker.get("last")

            c1 = client.get_candles(s, tf_1h, limit=1)[0]
            c4 = client.get_candles(s, tf_4h, limit=1)[0]

            rows.append(
                {
                    "instId": s,
                    "last": last,
                    "t1": _ms_to_utc_str(c1[0]),
                    "t4": _ms_to_utc_str(c4[0]),
                }
            )
    finally:
        client.close()

    # very minimal HTML (no CSS needed)
    html = [
        "<h2>OKX Spot Bot - Market Snapshot (Public)</h2>",
        f"<div>Symbols: {', '.join(symbols)}</div>",
        f"<div>Timeframes: 1H={tf_1h}, 4H={tf_4h}</div>",
        "<hr/>",
        "<table border='1' cellpadding='6' cellspacing='0'>",
        "<tr><th>InstId</th><th>Last</th><th>Latest 1H candle time</th><th>Latest 4H candle time</th></tr>",
    ]
    for r in rows:
        html.append(
            f"<tr><td>{r['instId']}</td><td>{r['last']}</td><td>{r['t1']}</td><td>{r['t4']}</td></tr>"
        )
    html.append("</table>")
    return "\n".join(html)


@app.get("/health")
def health():
    return {"status": "ok", "env": "okx_spot_bot"}


@app.get("/api/market")
def api_market():
    cfg = _load_config()
    symbols = cfg["symbols"]
    tf_1h = cfg["timeframes"]["signal_tf"]
    tf_4h = cfg["timeframes"]["trend_tf"]

    okx_cfg = OkxConfig(
        base_url=cfg["okx"]["public_base_url"],
        timeout_sec=int(cfg["okx"]["timeout_sec"]),
    )
    client = OkxPublicClient(okx_cfg)

    out = []
    try:
        for s in symbols:
            ticker = client.get_ticker(s)
            c1 = client.get_candles(s, tf_1h, limit=1)[0]
            c4 = client.get_candles(s, tf_4h, limit=1)[0]
            out.append(
                {
                    "instId": s,
                    "last": ticker.get("last"),
                    "candle_1h_ts": c1[0],
                    "candle_4h_ts": c4[0],
                }
            )
    finally:
        client.close()

    return {"symbols": symbols, "timeframes": {"1h": tf_1h, "4h": tf_4h}, "data": out}


@app.get("/account", response_class=HTMLResponse)
def account_page():
    cfg = _load_config()
    mode = str(cfg.get("okx_private", {}).get("mode", os.getenv("OKX_MODE", "demo"))).strip()

    api_key = os.getenv("OKX_API_KEY", "").strip()
    api_secret = os.getenv("OKX_API_SECRET", "").strip()
    passphrase = os.getenv("OKX_PASSPHRASE", "").strip()

    if not api_key or not api_secret or not passphrase:
        return (
            "<h3>OKX Private not configured (.env missing)</h3>"
            "<div>Please set OKX_API_KEY / OKX_API_SECRET / OKX_PASSPHRASE in .env</div>"
            f"<div>Current mode: {mode}</div>"
        )

    client = OkxPrivateClient(
        OkxPrivateConfig(
            mode=mode,
            api_key=api_key,
            api_secret=api_secret,
            passphrase=passphrase,
            timeout_sec=int(cfg["okx"]["timeout_sec"]),
        )
    )

    try:
        bal = client.get_balances()  # raw response
        # oo = client.get_open_orders("SPOT")
    except Exception as e:
        client.close()
        return (
            "<h3>OKX Private request failed</h3>"
            f"<div>Mode: {mode}</div>"
            f"<pre>{type(e).__name__}: {e}</pre>"
        )
    finally:
        try:
            client.close()
        except Exception:
            pass

    # ---- Parse balances (OKX: bal["data"][0]["details"] list) ----
    details = []
    total_eq = ""
    try:
        d0 = (bal.get("data") or [])[0]
        total_eq = d0.get("totalEq", "")
        details = d0.get("details", []) or []
    except Exception:
        details = []

    # focus on these coins for now
    focus = {"USDT", "BTC", "ETH"}
    rows = []
    for x in details:
        ccy = x.get("ccy")
        if ccy in focus:
            rows.append(
                {
                    "ccy": ccy,
                    "availEq": x.get("availEq", ""),
                    "eq": x.get("eq", ""),
                    "frozenBal": x.get("frozenBal", ""),
                    "cashBal": x.get("cashBal", ""),
                }
            )

    open_orders_cnt = 0
    try:
        open_orders_cnt = len(oo.get("data", []) or [])
    except Exception:
        open_orders_cnt = 0

    # ---- Render ----
    html = [
        "<h2>OKX Account Snapshot (Read-only)</h2>",
        f"<div>Mode: <b>{mode}</b></div>",
        f"<div>Total Equity (USDT): <b>{total_eq}</b></div>",
        f"<div>Open Orders (SPOT): <b>{open_orders_cnt}</b></div>",
        "<hr/>",
        "<h3>Balances (USDT/BTC/ETH)</h3>",
        "<table border='1' cellpadding='6' cellspacing='0'>",
        "<tr><th>CCY</th><th>Equity(eq)</th><th>Available(availEq)</th><th>Frozen</th><th>CashBal</th></tr>",
    ]
    for r in sorted(rows, key=lambda z: z["ccy"]):
        html.append(
            f"<tr><td>{r['ccy']}</td><td>{r['eq']}</td><td>{r['availEq']}</td><td>{r['frozenBal']}</td><td>{r['cashBal']}</td></tr>"
        )
    html.append("</table>")

    return "\n".join(html)
