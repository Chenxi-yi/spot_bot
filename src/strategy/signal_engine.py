from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from src.data.okx_public import OkxPublicClient, OkxConfig
from .types import Candle, SignalSnapshot, Timeframe
from .rules import evaluate_trend_4h, evaluate_entry_1h, suggest_action


class SignalEngine:
    """
    Read-only signal engine:
    - Load config.yaml (auto-detect, but prefer your current structure: D:\\trading\\src\\config\\config.yaml)
    - Use OkxPublicClient to fetch candles
    - Apply 4H trend filter + 1H entry signal (explainable rules)
    - Output SignalSnapshot for BTC/ETH
    """

    def __init__(self) -> None:
        self.cfg = self._load_config()
        self.sig_cfg = self._load_signal_params_with_defaults(self.cfg)

        self.client = OkxPublicClient(
            OkxConfig(
                base_url=self.cfg["okx"]["public_base_url"],
                timeout_sec=int(self.cfg["okx"]["timeout_sec"]),
            )
        )

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass

    # ----------------------------
    # Config loading (robust)
    # ----------------------------
    def _find_config_path(self) -> Optional[Path]:
        """
        Your current actual structure (as shown in your screenshot):
          D:\\trading\\src\\config\\config.yaml

        We will try in this order:
        1) <...>/src/config/config.yaml   (preferred, matches src/app/main.py)
        2) <...>/config/config.yaml       (fallback)
        3) Search upward for config/config.yaml
        """
        here = Path(__file__).resolve()  # ...\src\strategy\signal_engine.py

        # 1) Preferred: ...\src\config\config.yaml
        # here.parents[1] -> ...\src
        p1 = here.parents[1] / "config" / "config.yaml"
        if p1.exists():
            return p1

        # 2) Fallback: ...\config\config.yaml (project root style)
        # here.parents[2] -> ...\trading (typically)
        p2 = here.parents[2] / "config" / "config.yaml"
        if p2.exists():
            return p2

        # 3) Search upward
        for parent in here.parents:
            cand = parent / "config" / "config.yaml"
            if cand.exists():
                return cand

        return None

    def _load_config(self) -> Dict[str, Any]:
        cfg_path = self._find_config_path()
        if cfg_path is None:
            raise FileNotFoundError(
                "Missing config: cannot locate config/config.yaml. "
                "Expected at D:\\trading\\src\\config\\config.yaml (preferred) or D:\\trading\\config\\config.yaml."
            )
        return yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}

    # ----------------------------
    # Params defaults (no need to edit config yet)
    # ----------------------------
    def _load_signal_params_with_defaults(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        """
        If signals section not present, we provide conservative defaults.
        This ensures /signals works immediately.
        """
        sig = dict(cfg.get("signals") or {})

        # Only BTC/ETH spot by constraints
        sig.setdefault("symbols", ["BTC-USDT", "ETH-USDT"])

        # Use existing timeframe settings as defaults
        tf_1h = (cfg.get("timeframes") or {}).get("signal_tf", "1H")
        tf_4h = (cfg.get("timeframes") or {}).get("trend_tf", "4H")
        sig.setdefault("timeframes", {"signal_tf": tf_1h, "trend_tf": tf_4h})

        # candles amount
        sig.setdefault("candles", {})
        sig["candles"].setdefault("h4_limit", 200)
        sig["candles"].setdefault("h1_limit", 300)

        # 4H trend params
        sig.setdefault("trend_4h", {})
        sig["trend_4h"].setdefault("ema_fast", 20)
        sig["trend_4h"].setdefault("ema_slow", 50)
        sig["trend_4h"].setdefault("slope_lookback", 6)
        sig["trend_4h"].setdefault("range_band_pct", 0.004)

        # 1H entry params
        sig.setdefault("entry_1h", {})
        sig["entry_1h"].setdefault("ema_entry", 20)
        sig["entry_1h"].setdefault("pullback_band_pct", 0.003)
        sig["entry_1h"].setdefault("rsi_period", 14)
        sig["entry_1h"].setdefault("rsi_min", 45)
        sig["entry_1h"].setdefault("rsi_max", 70)
        sig["entry_1h"].setdefault("need_close_above_ema", True)

        return sig

    # ----------------------------
    # Candles parsing
    # ----------------------------
    def _rows_to_candles(self, rows: List[list]) -> List[Candle]:
        """
        OkxPublicClient.get_candles returns rows like:
        [ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]
        Convert to Candle list sorted by ts asc.
        """
        candles: List[Candle] = []
        for row in rows or []:
            try:
                candles.append(
                    Candle(
                        ts_ms=int(row[0]),
                        open=float(row[1]),
                        high=float(row[2]),
                        low=float(row[3]),
                        close=float(row[4]),
                        vol=float(row[5]),
                    )
                )
            except Exception:
                continue
        candles.sort(key=lambda x: x.ts_ms)
        return candles

    # ----------------------------
    # Public API
    # ----------------------------
    def get_snapshots(self) -> List[SignalSnapshot]:
        symbols = self.sig_cfg["symbols"]

        tf_1h = self.sig_cfg["timeframes"]["signal_tf"]
        tf_4h = self.sig_cfg["timeframes"]["trend_tf"]

        h4_limit = int(self.sig_cfg["candles"]["h4_limit"])
        h1_limit = int(self.sig_cfg["candles"]["h1_limit"])

        out: List[SignalSnapshot] = []

        for inst in symbols:
            h4_rows = self.client.get_candles(inst, tf_4h, limit=h4_limit)
            h1_rows = self.client.get_candles(inst, tf_1h, limit=h1_limit)

            h4 = self._rows_to_candles(h4_rows)
            h1 = self._rows_to_candles(h1_rows)

            trend_state, trend_exps = evaluate_trend_4h(h4, self.sig_cfg["trend_4h"])
            entry_signal, entry_exps = evaluate_entry_1h(h1, self.sig_cfg["entry_1h"], trend_state)

            suggestion, summary = suggest_action(trend_state, entry_signal)

            out.append(
                SignalSnapshot(
                    inst_id=inst,
                    ts_ms=int(time.time() * 1000),
                    trend_tf=Timeframe.H4,
                    trend_state=trend_state,
                    trend_explanations=trend_exps,
                    entry_tf=Timeframe.H1,
                    entry_signal=entry_signal,
                    entry_explanations=entry_exps,
                    suggestion=suggestion,
                    summary=summary,
                )
            )

        return out
