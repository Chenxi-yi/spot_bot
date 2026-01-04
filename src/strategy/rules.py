from __future__ import annotations

from typing import Dict, List, Tuple

from .types import Candle, RuleExplanation, TrendState, EntrySignal, ActionSuggestion


def _ema(values: List[float], period: int) -> List[float]:
    """
    Simple EMA implementation (no pandas dependency).
    Returns list aligned with values length; leading values are computed progressively.
    """
    if period <= 1 or len(values) == 0:
        return values[:]

    k = 2.0 / (period + 1.0)
    ema: List[float] = []
    prev = values[0]
    ema.append(prev)
    for v in values[1:]:
        prev = (v - prev) * k + prev
        ema.append(prev)
    return ema


def _rsi(values: List[float], period: int) -> List[float]:
    """
    Wilder RSI implementation (no pandas dependency).
    Returns RSI list aligned with values length; initial values are filled with 50.
    """
    n = len(values)
    if period <= 1 or n == 0:
        return [50.0] * n

    rsis = [50.0] * n
    gains = [0.0] * n
    losses = [0.0] * n

    for i in range(1, n):
        diff = values[i] - values[i - 1]
        gains[i] = max(diff, 0.0)
        losses[i] = max(-diff, 0.0)

    # initial avg
    avg_gain = sum(gains[1 : period + 1]) / period if n > period else sum(gains[1:]) / max(n - 1, 1)
    avg_loss = sum(losses[1 : period + 1]) / period if n > period else sum(losses[1:]) / max(n - 1, 1)

    start = period + 1 if n > period else n
    for i in range(start):
        rsis[i] = 50.0

    for i in range(start, n):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsis[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsis[i] = 100.0 - (100.0 / (1.0 + rs))

    return rsis


def evaluate_trend_4h(candles: List[Candle], params: Dict) -> Tuple[TrendState, List[RuleExplanation]]:
    """
    Explainable 4H trend filter:
    - Compute EMA_fast and EMA_slow on close
    - Trend UP if EMA_fast > EMA_slow and fast EMA slope > 0
    - Trend DOWN if EMA_fast < EMA_slow and slope < 0
    - Otherwise RANGE (with a band threshold)
    """
    exps: List[RuleExplanation] = []

    if len(candles) < 60:
        exps.append(
            RuleExplanation(
                rule_name="4H_DATA_SUFFICIENT",
                passed=False,
                reason=f"Not enough 4H candles (got {len(candles)}; need >= 60).",
                inputs_used={"required": 60, "got": len(candles)},
            )
        )
        return TrendState.UNKNOWN, exps

    closes = [c.close for c in candles]
    ema_fast_n = int(params.get("ema_fast", 20))
    ema_slow_n = int(params.get("ema_slow", 50))
    slope_lb = int(params.get("slope_lookback", 6))
    band = float(params.get("range_band_pct", 0.004))

    ema_fast = _ema(closes, ema_fast_n)
    ema_slow = _ema(closes, ema_slow_n)

    fast_now = ema_fast[-1]
    slow_now = ema_slow[-1]

    # slope proxy: difference between now and N bars ago
    idx = max(0, len(ema_fast) - 1 - slope_lb)
    slope = fast_now - ema_fast[idx]

    # band check: if fast and slow too close -> range
    mid = (fast_now + slow_now) / 2.0
    diff_pct = abs(fast_now - slow_now) / mid if mid != 0 else 0.0
    in_range_band = diff_pct < band

    exps.append(
        RuleExplanation(
            rule_name="4H_EMA_RELATION",
            passed=not in_range_band,
            reason=(
                f"EMA fast={fast_now:.2f}, slow={slow_now:.2f}, diff_pct={diff_pct:.4f}. "
                + ("Within range band -> treat as RANGE." if in_range_band else "Outside band -> trend possible.")
            ),
            inputs_used={
                "ema_fast_n": ema_fast_n,
                "ema_slow_n": ema_slow_n,
                "range_band_pct": band,
                "fast": fast_now,
                "slow": slow_now,
                "diff_pct": diff_pct,
            },
        )
    )

    exps.append(
        RuleExplanation(
            rule_name="4H_FAST_EMA_SLOPE",
            passed=abs(slope) > 0,
            reason=f"Fast EMA slope over last {slope_lb} bars is {slope:.4f}.",
            inputs_used={"slope_lookback": slope_lb, "slope": slope},
        )
    )

    if in_range_band:
        return TrendState.RANGE, exps

    if fast_now > slow_now and slope > 0:
        exps.append(
            RuleExplanation(
                rule_name="4H_TREND_UP",
                passed=True,
                reason="EMA fast > EMA slow AND slope > 0 -> UP trend.",
                inputs_used={"fast": fast_now, "slow": slow_now, "slope": slope},
            )
        )
        return TrendState.UP, exps

    if fast_now < slow_now and slope < 0:
        exps.append(
            RuleExplanation(
                rule_name="4H_TREND_DOWN",
                passed=True,
                reason="EMA fast < EMA slow AND slope < 0 -> DOWN trend.",
                inputs_used={"fast": fast_now, "slow": slow_now, "slope": slope},
            )
        )
        return TrendState.DOWN, exps

    exps.append(
        RuleExplanation(
            rule_name="4H_TREND_RANGE_FALLBACK",
            passed=True,
            reason="EMA/slope not aligned strongly -> treat as RANGE for safety.",
            inputs_used={"fast": fast_now, "slow": slow_now, "slope": slope},
        )
    )
    return TrendState.RANGE, exps


def evaluate_entry_1h(
    candles: List[Candle],
    params: Dict,
    trend_state: TrendState,
) -> Tuple[EntrySignal, List[RuleExplanation]]:
    """
    Explainable 1H entry logic (conservative pullback):
    Preconditions:
    - If 4H trend is UP: allow PULLBACK_BUY
    - If 4H is RANGE: only WATCH (NO_SIGNAL)
    - If 4H is DOWN: NO_SIGNAL (avoid catching falling knife)

    Entry rule (when 4H is UP):
    - price is near EMA_entry (within pullback_band_pct)
    - RSI within [rsi_min, rsi_max]
    - optionally require close above EMA (avoid buying below trend line)
    """
    exps: List[RuleExplanation] = []

    if len(candles) < 120:
        exps.append(
            RuleExplanation(
                rule_name="1H_DATA_SUFFICIENT",
                passed=False,
                reason=f"Not enough 1H candles (got {len(candles)}; need >= 120).",
                inputs_used={"required": 120, "got": len(candles)},
            )
        )
        return EntrySignal.NO_SIGNAL, exps

    if trend_state in (TrendState.DOWN, TrendState.UNKNOWN):
        exps.append(
            RuleExplanation(
                rule_name="1H_TREND_GATING",
                passed=False,
                reason=f"4H trend is {trend_state}. Entry disabled for safety.",
                inputs_used={"trend_state": trend_state},
            )
        )
        return EntrySignal.NO_SIGNAL, exps

    if trend_state == TrendState.RANGE:
        exps.append(
            RuleExplanation(
                rule_name="1H_TREND_GATING",
                passed=False,
                reason="4H trend is RANGE. Avoid entries; keep WATCH only.",
                inputs_used={"trend_state": trend_state},
            )
        )
        return EntrySignal.NO_SIGNAL, exps

    closes = [c.close for c in candles]
    ema_n = int(params.get("ema_entry", 20))
    band = float(params.get("pullback_band_pct", 0.003))
    rsi_n = int(params.get("rsi_period", 14))
    rsi_min = float(params.get("rsi_min", 45))
    rsi_max = float(params.get("rsi_max", 70))
    need_close_above = bool(params.get("need_close_above_ema", True))

    ema_line = _ema(closes, ema_n)
    rsi_line = _rsi(closes, rsi_n)

    last_close = closes[-1]
    last_ema = ema_line[-1]
    last_rsi = rsi_line[-1]

    # price proximity to EMA
    dist_pct = abs(last_close - last_ema) / last_ema if last_ema != 0 else 999.0
    near_ema = dist_pct <= band

    exps.append(
        RuleExplanation(
            rule_name="1H_PULLBACK_NEAR_EMA",
            passed=near_ema,
            reason=f"Close={last_close:.2f}, EMA{ema_n}={last_ema:.2f}, dist_pct={dist_pct:.4f}, band={band:.4f}.",
            inputs_used={"close": last_close, "ema": last_ema, "dist_pct": dist_pct, "band": band, "ema_n": ema_n},
        )
    )

    # RSI filter
    rsi_ok = (last_rsi >= rsi_min) and (last_rsi <= rsi_max)
    exps.append(
        RuleExplanation(
            rule_name="1H_RSI_FILTER",
            passed=rsi_ok,
            reason=f"RSI{rsi_n}={last_rsi:.2f}, allowed range [{rsi_min}, {rsi_max}].",
            inputs_used={"rsi": last_rsi, "rsi_min": rsi_min, "rsi_max": rsi_max, "rsi_n": rsi_n},
        )
    )

    close_above = last_close >= last_ema
    exps.append(
        RuleExplanation(
            rule_name="1H_CLOSE_ABOVE_EMA",
            passed=(close_above if need_close_above else True),
            reason=(
                f"Close {'>=' if close_above else '<'} EMA. "
                + ("Required." if need_close_above else "Not required by config.")
            ),
            inputs_used={"need_close_above_ema": need_close_above, "close": last_close, "ema": last_ema},
        )
    )

    if near_ema and rsi_ok and (close_above or not need_close_above):
        exps.append(
            RuleExplanation(
                rule_name="1H_ENTRY_PULLBACK_BUY",
                passed=True,
                reason="4H trend UP and 1H pullback conditions met -> PULLBACK_BUY.",
                inputs_used={"trend_state": trend_state, "near_ema": near_ema, "rsi_ok": rsi_ok, "close_above": close_above},
            )
        )
        return EntrySignal.PULLBACK_BUY, exps

    return EntrySignal.NO_SIGNAL, exps


def suggest_action(trend_state: TrendState, entry_signal: EntrySignal) -> Tuple[ActionSuggestion, str]:
    """
    Map states to action suggestion.
    """
    if trend_state == TrendState.UP and entry_signal == EntrySignal.PULLBACK_BUY:
        return ActionSuggestion.READY, "Trend is UP (4H) and 1H pullback signal is valid -> READY (no order placed)."

    if trend_state == TrendState.UP and entry_signal == EntrySignal.NO_SIGNAL:
        return ActionSuggestion.WATCH, "Trend is UP (4H) but no entry yet -> WATCH for pullback/confirmation."

    if trend_state == TrendState.RANGE:
        return ActionSuggestion.HOLD, "Trend is RANGE (4H) -> HOLD to avoid chop."

    if trend_state == TrendState.DOWN:
        return ActionSuggestion.HOLD, "Trend is DOWN (4H) -> HOLD (spot strategy avoids catching falling markets)."

    return ActionSuggestion.WATCH, "Trend is uncertain -> WATCH."
