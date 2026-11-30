
"""
File: config.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Python: 3.11+

Purpose:
- Centralized runtime configuration.
- Compatible with main.py V4.0.1.
- Binance Spot USDT BUY-only.
- No order execution.
- Secrets are loaded only from environment variables.
"""

from __future__ import annotations

import os
from typing import Any


VERSION = "4.0.1"


# =========================================================
# ENVIRONMENT HELPERS
# =========================================================

def _env(names: tuple[str, ...], default: Any) -> Any:
    for name in names:
        value = os.getenv(name)
        if value is not None and value.strip() != "":
            return value.strip()
    return default


def _int_env(names: tuple[str, ...], default: int) -> int:
    raw = _env(names, default)
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Invalid integer environment value for {names}: {raw}"
        ) from exc


def _float_env(names: tuple[str, ...], default: float) -> float:
    raw = _env(names, default)
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Invalid numeric environment value for {names}: {raw}"
        ) from exc


def _bool_env(names: tuple[str, ...], default: bool) -> bool:
    raw = str(_env(names, str(default))).strip().lower()

    if raw in ("1", "true", "yes", "on"):
        return True

    if raw in ("0", "false", "no", "off"):
        return False

    raise ValueError(
        f"Invalid boolean environment value for {names}: {raw}"
    )


# =========================================================
# MARKET / EXCHANGE
# =========================================================

EXCHANGE_NAME = "BINANCE"
MARKET_TYPE = "SPOT"
QUOTE_ASSET = "USDT"

BINANCE_BASE_URL = _env(
    ("BINANCE_BASE_URL",),
    "https://data-api.binance.vision",
)

BINANCE_API_TIMEOUT = _float_env(
    ("BINANCE_API_TIMEOUT",),
    12.0,
)

KLINE_LIMIT = _int_env(
    ("KLINE_LIMIT",),
    300,
)

ORDERBOOK_LIMIT = _int_env(
    ("ORDERBOOK_LIMIT",),
    100,
)

USE_CLOSED_CANDLES_ONLY = True
ALLOW_FUTURES = False
ALLOW_MARGIN = False
ALLOW_SHORT_SELLING = False
ENABLE_ORDER_EXECUTION = False


# =========================================================
# SCANNER RUNTIME
# =========================================================

MAX_CANDIDATES = _int_env(
    ("MAX_CANDIDATES",),
    30,
)

MAX_SIGNALS_PER_RUN = _int_env(
    ("MAX_SIGNALS_PER_RUN", "MAX_SIGNALS"),
    3,
)

MAX_SIGNALS = MAX_SIGNALS_PER_RUN

SCAN_INTERVAL_SECONDS = _int_env(
    ("SCAN_INTERVAL_SECONDS",),
    300,
)

SCAN_TIMEFRAMES = ("5m", "15m", "30m", "1h")
BTC_TIMEFRAMES = ("15m", "1h", "4h")

MAX_SPREAD_PERCENT = _float_env(
    ("MAX_SPREAD_PERCENT",),
    0.30,
)

MIN_24H_QUOTE_VOLUME_USDT = _float_env(
    ("MIN_24H_QUOTE_VOLUME_USDT",),
    1_000_000.0,
)


# =========================================================
# CAPITAL / RISK
# =========================================================

SCANNER_CAPITAL_USDT = _float_env(
    ("SCANNER_CAPITAL_USDT", "CAPITAL_USDT"),
    100.0,
)

CAPITAL_USDT = SCANNER_CAPITAL_USDT

RISK_PERCENT = _float_env(
    ("RISK_PERCENT", "MAX_RISK_PERCENT"),
    1.0,
)

MAX_RISK_PERCENT = RISK_PERCENT

ALLOCATION_PERCENT = _float_env(
    ("ALLOCATION_PERCENT", "MAX_ALLOCATION_PERCENT"),
    50.0,
)

MAX_ALLOCATION_PERCENT = ALLOCATION_PERCENT

# Fee/slippage estimates are configurable.
# They are estimates, not guaranteed exchange execution costs.
FEE_RATE = _float_env(
    ("FEE_RATE",),
    0.001,
)

SLIPPAGE_RATE = _float_env(
    ("SLIPPAGE_RATE",),
    0.001,
)

MIN_NET_RR_T2 = _float_env(
    ("MIN_NET_RR_T2",),
    1.5,
)


# =========================================================
# SIGNAL RULES
# =========================================================

ALLOWED_SIGNAL_SIDES = ("BUY",)
ALLOWED_SIGNAL_CLASSIFICATIONS = (
    "STRONG BUY",
    "EXCELLENT BUY",
)

MIN_SIGNAL_SCORE = _int_env(
    ("MIN_SIGNAL_SCORE",),
    75,
)

EXCELLENT_SIGNAL_SCORE = _int_env(
    ("EXCELLENT_SIGNAL_SCORE",),
    85,
)

DUPLICATE_COOLDOWN_MINUTES = _int_env(
    ("DUPLICATE_COOLDOWN_MINUTES",),
    360,
)


# =========================================================
# TELEGRAM
# =========================================================

TELEGRAM_BOT_TOKEN = _env(
    ("TELEGRAM_BOT_TOKEN",),
    "",
)

TELEGRAM_CHAT_ID = _env(
    ("TELEGRAM_CHAT_ID",),
    "",
)

TELEGRAM_ENABLED = _bool_env(
    ("TELEGRAM_ENABLED",),
    True,
)

TELEGRAM_TIMEOUT_SECONDS = _float_env(
    ("TELEGRAM_TIMEOUT_SECONDS",),
    15.0,
)

TELEGRAM_MAX_MESSAGE_LENGTH = 4000

TELEGRAM_PARSE_MODE = "HTML"
TELEGRAM_DISABLE_WEB_PAGE_PREVIEW = True


# =========================================================
# LOGGING
# =========================================================

LOG_LEVEL = _env(
    ("LOG_LEVEL",),
    "INFO",
).upper()

LOG_TO_FILE = _bool_env(
    ("LOG_TO_FILE",),
    False,
)

LOG_FILE_PATH = _env(
    ("LOG_FILE_PATH",),
    "scanner_v4.log",
)


# =========================================================
# VALIDATION
# =========================================================

def validate_config() -> None:
    if EXCHANGE_NAME != "BINANCE":
        raise ValueError("Only Binance is supported.")

    if MARKET_TYPE != "SPOT":
        raise ValueError("Only Spot market is allowed.")

    if QUOTE_ASSET != "USDT":
        raise ValueError("Only USDT quote pairs are allowed.")

    if ALLOW_FUTURES or ALLOW_MARGIN or ALLOW_SHORT_SELLING:
        raise ValueError("Futures, margin and short selling are disabled.")

    if ENABLE_ORDER_EXECUTION:
        raise ValueError("Order execution must remain disabled.")

    if MAX_CANDIDATES < 1:
        raise ValueError("MAX_CANDIDATES must be at least 1.")

    if not 1 <= MAX_SIGNALS_PER_RUN <= 3:
        raise ValueError("MAX_SIGNALS_PER_RUN must be between 1 and 3.")

    if SCANNER_CAPITAL_USDT <= 0:
        raise ValueError("SCANNER_CAPITAL_USDT must be greater than zero.")

    if not 0 < RISK_PERCENT <= 1.0:
        raise ValueError("RISK_PERCENT must be above 0 and at most 1%.")

    if not 0 < ALLOCATION_PERCENT <= 100:
        raise ValueError("ALLOCATION_PERCENT must be between 0 and 100.")

    if not 0 <= FEE_RATE < 0.05:
        raise ValueError("FEE_RATE is outside the accepted range.")

    if not 0 <= SLIPPAGE_RATE < 0.05:
        raise ValueError("SLIPPAGE_RATE is outside the accepted range.")

    if MIN_NET_RR_T2 < 1.0:
        raise ValueError("MIN_NET_RR_T2 must be at least 1.0.")

    if BINANCE_API_TIMEOUT <= 0:
        raise ValueError("BINANCE_API_TIMEOUT must be positive.")

    if TELEGRAM_TIMEOUT_SECONDS <= 0:
        raise ValueError("TELEGRAM_TIMEOUT_SECONDS must be positive.")

    if LOG_LEVEL not in (
        "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"
    ):
        raise ValueError("Invalid LOG_LEVEL.")


validate_config()
