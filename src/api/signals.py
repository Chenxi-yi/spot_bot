from __future__ import annotations

import traceback

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from src.strategy.signal_engine import SignalEngine

router = APIRouter()


def _html_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


@router.get("/signals", response_class=HTMLResponse)
def signals_page() -> HTMLResponse:
    """
    HTML page for strategy signals.
    If any exception occurs, render the full traceback on the page
    to make debugging easy (instead of only "Internal Server Error").
    """
    try:
        engine = SignalEngine()
        try:
            snapshots = engine.get_snapshots()
        finally:
            engine.close()

        rows = []
        for s in snapshots:
            trend_reasons = "<br/>".join(
                [
                    f"[{_html_escape(e.rule_name)}] {'✅' if e.passed else '❌'} {_html_escape(e.reason)}"
                    for e in s.trend_explanations
                ]
            )
            entry_reasons = "<br/>".join(
                [
                    f"[{_html_escape(e.rule_name)}] {'✅' if e.passed else '❌'} {_html_escape(e.reason)}"
                    for e in s.entry_explanations
                ]
            )

            rows.append(
                f"""
                <tr>
                  <td>{_html_escape(s.inst_id)}</td>
                  <td><b>{_html_escape(s.trend_state)}</b></td>
                  <td style="max-width:520px; word-break:break-word;">{trend_reasons}</td>
                  <td><b>{_html_escape(s.entry_signal)}</b></td>
                  <td style="max-width:520px; word-break:break-word;">{entry_reasons}</td>
                  <td><b>{_html_escape(s.suggestion)}</b></td>
                  <td style="max-width:420px; word-break:break-word;">{_html_escape(s.summary)}</td>
                </tr>
                """
            )

        html = f"""
        <html>
        <head>
          <meta charset="utf-8"/>
          <title>OKX Strategy Signals (Read-only)</title>
          <style>
            body {{
              font-family: Arial, Helvetica, sans-serif;
              padding: 24px;
            }}
            table {{
              border-collapse: collapse;
              width: 100%;
            }}
            th, td {{
              border: 1px solid #ddd;
              padding: 10px;
              vertical-align: top;
              font-size: 14px;
            }}
            th {{
              background: #f6f6f6;
              text-align: left;
            }}
            .hint {{
              margin: 12px 0 20px;
              color: #444;
            }}
            .tag {{
              display: inline-block;
              padding: 2px 8px;
              border-radius: 8px;
              background: #eee;
              margin-left: 8px;
              font-size: 12px;
            }}
          </style>
        </head>
        <body>
          <h2>OKX Strategy Signals (Read-only) <span class="tag">Spot</span><span class="tag">BTC/ETH</span></h2>
          <div class="hint">
            4H = trend filter, 1H = entry signal. This page only outputs signals & suggestions (no trading actions).
          </div>

          <table>
            <thead>
              <tr>
                <th>Symbol</th>
                <th>4H Trend</th>
                <th>4H Explanation</th>
                <th>1H Entry</th>
                <th>1H Explanation</th>
                <th>Suggestion</th>
                <th>Summary</th>
              </tr>
            </thead>
            <tbody>
              {''.join(rows)}
            </tbody>
          </table>
        </body>
        </html>
        """
        return HTMLResponse(content=html)

    except Exception:
        tb = traceback.format_exc()
        err_html = f"""
        <html>
        <head>
          <meta charset="utf-8"/>
          <title>/signals Error</title>
          <style>
            body {{ font-family: Arial, Helvetica, sans-serif; padding: 24px; }}
            pre {{
              background: #111;
              color: #f1f1f1;
              padding: 16px;
              border-radius: 8px;
              overflow-x: auto;
              white-space: pre-wrap;
            }}
          </style>
        </head>
        <body>
          <h2>/signals Internal Server Error</h2>
          <div>Below is the Python traceback (copy it back to ChatGPT):</div>
          <pre>{_html_escape(tb)}</pre>
        </body>
        </html>
        """
        return HTMLResponse(content=err_html, status_code=500)
