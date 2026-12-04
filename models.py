"""
File: models.py
Project: Binance Spot USDT Smart Signal Scanner V4
Version: 4.0.2 (Candle Interval Alias Patched)
Python: 3.11+

Central data models shared by all scanner engines.

Trading scope:
- Binance Spot
- USDT pairs
- Long-only BUY signals
- No Futures or Margin
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


# ============================================================
# ENUMS
# ============================================================

class StrategyType(str, Enum):
    SCALP = "SCALP"
    SWING = "SWING"


class SignalType(str, Enum):
    STRONG_BUY = "STRONG BUY"
    EXCELLENT_BUY = "EXCELLENT BUY"


class SignalStatus(str, Enum):
    PENDING = "PENDING"
    ENTRY_HIT = "ENTRY_HIT"
    ACTIVE = "ACTIVE"
    TARGET_1 = "TARGET_1"
    TARGET_2 = "TARGET_2"
    TARGET_3 = "TARGET_3"
    STOP_LOSS = "STOP_LOSS"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class MarketRegime(str, Enum):
    BULLISH = "BULLISH"
    NEUTRAL = "NEUTRAL"
    BEARISH = "BEARISH"
    EXTREME_BEARISH = "EXTREME_BEARISH"
    UNKNOWN = "UNKNOWN"


class ValidationStatus(str, Enum):
    VALID = "VALID"
    INVALID = "INVALID"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


# ============================================================
# COMMON HELPERS
# ============================================================

def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def validate_positive(
    name: str,
    value: float,
    allow_zero: bool = False,
) -> None:
    """Validate a numeric value."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be numeric.")

    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite.")

    if allow_zero:
        if value < 0:
            raise ValueError(f"{name} cannot be negative.")
    elif value <= 0:
        raise ValueError(f"{name} must be greater than zero.")


# ============================================================
# MARKET CANDLE
# ============================================================

@dataclass
class Candle:
    symbol: str
    timeframe: str = ""
    interval: Optional[str] = None  # Added alias for market_data compatibility

    open_time: int = 0
    close_time: int = 0

    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0

    volume: float = 0.0
    quote_volume: float = 0.0

    trades: int = 0
    taker_buy_base_volume: float = 0.0
    taker_buy_quote_volume: float = 0.0

    is_closed: bool = True

    def __post_init__(self) -> None:
        # If 'interval' is passed, use it as 'timeframe'
        if self.interval and not self.timeframe:
            self.timeframe = self.interval

        if not self.symbol.endswith("USDT"):
            raise ValueError("Only USDT trading pairs are supported.")

        # Only validate prices if they are set (to allow fallbacks)
        if self.open > 0 or self.close > 0:
            for name in ("open", "high", "low", "close"):
                validate_positive(name, getattr(self, name))

            if self.high < max(self.open, self.close, self.low):
                raise ValueError("Invalid candle high.")

            if self.low > min(self.open, self.close, self.high):
                raise ValueError("Invalid candle low.")

        if self.close_time < self.open_time and self.close_time > 0:
            raise ValueError("Invalid candle timestamps.")


# ============================================================
# ORDER BOOK
# ============================================================

@dataclass(frozen=True)
class OrderBookLevel:
    price: float
    quantity: float

    def __post_init__(self) -> None:
        validate_positive("price", self.price)
        validate_positive("quantity", self.quantity)


@dataclass
class OrderBookSnapshot:
    symbol: str
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)

    last_update_id: Optional[int] = None
    captured_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.symbol.endswith("USDT"):
            raise ValueError("Only USDT pairs are supported.")

    @property
    def best_bid(self) -> Optional[float]:
        return max(
            (level.price for level in self.bids),
            default=None,
        )

    @property
    def best_ask(self) -> Optional[float]:
        return min(
            (level.price for level in self.asks),
            default=None,
        )

    @property
    def spread_percent(self) -> Optional[float]:
        bid = self.best_bid
        ask = self.best_ask

        if bid is None or ask is None:
            return None

        midpoint = (bid + ask) / 2

        if midpoint <= 0:
            return None

        return ((ask - bid) / midpoint) * 100


# ============================================================
# MARKET SNAPSHOT
# ============================================================

@dataclass
class MarketSnapshot:
    symbol: str

    last_price: float = 0.0
    
    price_change_percent_24h: Optional[float] = 0.0
    quote_volume_24h: Optional[float] = 0.0
    base_volume_24h: Optional[float] = 0.0
    high_24h: Optional[float] = 0.0
    low_24h: Optional[float] = 0.0

    bid_price: Optional[float] = None
    ask_price: Optional[float] = None

    captured_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.symbol.endswith("USDT"):
            raise ValueError("Only USDT pairs are supported.")

        self.price_change_percent_24h = self.price_change_percent_24h or 0.0
        self.quote_volume_24h = self.quote_volume_24h or 0.0
        self.base_volume_24h = self.base_volume_24h or 0.0
        self.high_24h = self.high_24h or self.last_price
        self.low_24h = self.low_24h or self.last_price

        if self.last_price > 0:
            validate_positive("last_price", self.last_price)
            validate_positive("quote_volume_24h", self.quote_volume_24h, True)
            validate_positive("base_volume_24h", self.base_volume_24h, True)
            validate_positive("high_24h", self.high_24h)
            validate_positive("low_24h", self.low_24h)

            if self.high_24h < self.low_24h:
                raise ValueError("24h high cannot be below 24h low.")


# ============================================================
# TECHNICAL ANALYSIS
# ============================================================

@dataclass
class TechnicalSnapshot:
    symbol: str
    timeframe: str

    rsi: Optional[float] = None
    adx: Optional[float] = None
    atr: Optional[float] = None

    ema_9: Optional[float] = None
    ema_20: Optional[float] = None
    ema_50: Optional[float] = None
    ema_200: Optional[float] = None

    macd: Optional[float] = None
    macd_signal: Optional[float] = None

    relative_volume: Optional[float] = None

    support: Optional[float] = None
    resistance: Optional[float] = None

    calculated_at: datetime = field(default_factory=utc_now)


# ============================================================
# BTC MARKET CONTEXT
# ============================================================

@dataclass
class BTCMarketContext:
    regime: MarketRegime = MarketRegime.UNKNOWN

    score: float = 0.0
    btc_price: Optional[float] = None

    trend_15m: Optional[str] = None
    trend_1h: Optional[str] = None
    trend_4h: Optional[str] = None

    reasons: list[str] = field(default_factory=list)

    analyzed_at: datetime = field(default_factory=utc_now)


# ============================================================
# SCORING
# ============================================================

@dataclass
class LayerScore:
    name: str
    weight: float
    score: float

    reasons: list[str] = field(default_factory=list)

    @property
    def percentage(self) -> float:
        if self.weight <= 0:
            return 0.0

        return (self.score / self.weight) * 100


@dataclass
class SignalScore:
    btc_market_regime: float = 0.0
    technical_structure: float = 0.0
    volume_momentum: float = 0.0
    liquidity_order_flow: float = 0.0
    entry_quality: float = 0.0
    risk_reward: float = 0.0
    fundamental_onchain: float = 0.0

    layers: list[LayerScore] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(
            (
                self.btc_market_regime,
                self.technical_structure,
                self.volume_momentum,
                self.liquidity_order_flow,
                self.entry_quality,
                self.risk_reward,
                self.fundamental_onchain,
            )
        )


# ============================================================
# ENTRY AND RISK
# ============================================================

@dataclass(frozen=True)
class TradeLevels:
    entry_price: float
    stop_loss: float

    target_1: float
    target_2: float
    target_3: float

    risk_percent: float

    net_rr_1: Optional[float] = None
    net_rr_2: Optional[float] = None
    net_rr_3: Optional[float] = None

    def __post_init__(self) -> None:
        for name in (
            "entry_price",
            "stop_loss",
            "target_1",
            "target_2",
            "target_3",
            "risk_percent",
        ):
            validate_positive(name, getattr(self, name))

        if not (
            self.stop_loss < self.entry_price
            < self.target_1
            <= self.target_2
            <= self.target_3
        ):
            raise ValueError(
                "Invalid Spot BUY price structure."
            )


# ============================================================
# FINAL SIGNAL
# ============================================================

@dataclass
class TradingSignal:
    signal_id: str

    symbol: str
    strategy: StrategyType
    signal_type: SignalType

    score: SignalScore
    trade_levels: TradeLevels

    timeframe: str

    status: SignalStatus = SignalStatus.PENDING

    market_regime: MarketRegime = MarketRegime.UNKNOWN

    created_at: datetime = field(default_factory=utc_now)
    expires_at: Optional[datetime] = None

    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.symbol.endswith("USDT"):
            raise ValueError("Signal must use a USDT pair.")

        if self.score.total > 100 or self.score.total < 0:
            raise ValueError("Signal score must be between 0 and 100.")


# ============================================================
# VALIDATION RESULT
# ============================================================

@dataclass
class ValidationResult:
    status: ValidationStatus

    approved: bool

    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ============================================================
# SCAN RESULT
# ============================================================

@dataclass
class ScanResult:
    scan_id: str

    started_at: datetime = field(default_factory=utc_now)
    completed_at: Optional[datetime] = None

    symbols_scanned: int = 0
    symbols_rejected: int = 0

    signals_generated: int = 0

    signals: list[TradingSignal] = field(default_factory=list)

    errors: list[str] = field(default_factory=list)

    @property
    def duration_seconds(self) -> Optional[float]:
        if self.completed_at is None:
            return None

        return (
            self.completed_at - self.started_at
        ).total_seconds()


# ============================================================
# SERIALIZATION HELPER
# ============================================================

def to_plain_dict(value: Any) -> Any:
    """
    Convert supported models into JSON-compatible data.

    Datetimes are serialized as ISO 8601 strings.
    Enums are serialized using their values.
    """

    from dataclasses import fields, is_dataclass
    from enum import Enum

    if isinstance(value, Enum):
        return value.value

    if isinstance(value, datetime):
        return value.isoformat()

    if is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: to_plain_dict(
                getattr(value, item.name)
            )
            for item in fields(value)
        }

    if isinstance(value, dict):
        return {
            str(key): to_plain_dict(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [to_plain_dict(item) for item in value]

    return value
