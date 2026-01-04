from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional


class Timeframe(str, Enum):
    H1 = "1H"
    H4 = "4H"


class TrendState(str, Enum):
    UP = "UP"
    DOWN = "DOWN"
    RANGE = "RANGE"
    UNKNOWN = "UNKNOWN"


class EntrySignal(str, Enum):
    # For spot trading, we express signals in "buy-bias" language.
    NO_SIGNAL = "NO_SIGNAL"
    PULLBACK_BUY = "PULLBACK_BUY"
    BREAKOUT_BUY = "BREAKOUT_BUY"
    RISKY = "RISKY"


class ActionSuggestion(str, Enum):
    HOLD = "HOLD"     # do nothing
    WATCH = "WATCH"   # watchlist / wait for confirmation
    READY = "READY"   # ready to place order (but we won't place orders in this stage)


@dataclass(frozen=True)
class RuleExplanation:
    rule_name: str
    passed: bool
    reason: str
    inputs_used: Dict[str, Any]


@dataclass(frozen=True)
class SignalSnapshot:
    inst_id: str
    ts_ms: int

    trend_tf: Timeframe
    trend_state: TrendState
    trend_explanations: List[RuleExplanation]

    entry_tf: Timeframe
    entry_signal: EntrySignal
    entry_explanations: List[RuleExplanation]

    suggestion: ActionSuggestion

    # A short human-readable summary for the page.
    summary: str


@dataclass(frozen=True)
class Candle:
    ts_ms: int
    open: float
    high: float
    low: float
    close: float
    vol: float
