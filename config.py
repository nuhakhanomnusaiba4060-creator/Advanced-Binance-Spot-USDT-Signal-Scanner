
"""
File: config.py
Project: Binance Spot USDT Smart Signal Scanner V4
Version: 4.0.0
Formula: Seven-Layer Balanced Edition (100 Points)
Python: 3.11+

Purpose:
- Central configuration for the complete V4 scanner.
- Binance Spot USDT market only.
- Balanced Scalp and Short-term Swing strategies.
- Seven-layer weighted scoring.
- Fee and slippage-aware risk configuration.
- Canonical History and Analytics data paths.
- No Futures, Margin, or Short Selling.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


# ============================================================
# PROJECT INFORMATION
# ============================================================

PROJECT_NAME = "Binance Spot USDT Smart Signal Scanner"
PROJECT_VERSION = "4.0.0"
FORMULA_VERSION = "4.0"
PYTHON_VERSION = "3.11+"

TRADING_MARKET = "BINANCE_SPOT_USDT"
TRADING_MODE = "SPOT_ONLY"

ENABLE_FUTURES = False
ENABLE_MARGIN = False
ENABLE_SHORT_SELLING = False


# ============================================================
# BINANCE PUBLIC MARKET DATA
# ============================================================

BINANCE_BASE_URL = "https://data-api.binance.vision"

KLINE_ENDPOINT = "/api/v3/klines"
EXCHANGE_INFO_ENDPOINT = "/api/v3/exchangeInfo"
TICKER_24H_ENDPOINT = "/api/v3/ticker/24hr"
ORDERBOOK_ENDPOINT = "/api/v3/depth"
PRICE_ENDPOINT = "/api/v3/ticker/price"

HTTP_TIMEOUT_SECONDS = 15
HTTP_MAX_RETRIES = 3
HTTP_RETRY_DELAY_SECONDS = 1.5

KLINE_LIMIT = 300
ORDERBOOK_LIMIT = 100

# Only completed candles may be used for signal generation.
USE_CLOSED_CANDLES_ONLY = True


# ============================================================
# STRATEGY CONFIGURATION
# ============================================================

SCALP_ENABLED = True
SWING_ENABLED = True

STRATEGIES = {
    "SCALP": {
        "enabled": SCALP_ENABLED,
        "timeframes": ["5m", "15m", "30m"],
        "primary_timeframe": "5m",
        "confirmation_timeframes": ["15m", "30m"],
        "entry_validity_minutes": 15,
        "maximum_tracking_hours": 12,
        "cooldown_minutes": 60,
    },

    "SWING": {
        "enabled": SWING_ENABLED,
        "timeframes": ["15m", "30m", "1h", "4h"],
        "primary_timeframe": "30m",
        "confirmation_timeframes": ["1h", "4h"],
        "entry_validity_minutes": 60,
        "maximum_tracking_hours": 48,
        "cooldown_minutes": 180,
    },
}

# Both strategies receive equal strategic importance.
SCALP_STRATEGY_WEIGHT = 50
SWING_STRATEGY_WEIGHT = 50


# ============================================================
# SEVEN-LAYER INTELLIGENCE FORMULA
# TOTAL = 100 POINTS
# ============================================================

SCORING_WEIGHTS = {
    "btc_market_regime": 15,
    "technical_structure": 20,
    "volume_momentum": 15,
    "liquidity_order_flow": 15,
    "entry_quality": 15,
    "risk_reward": 10,
    "fundamental_onchain": 10,
}

MAX_TOTAL_SCORE = 100

# Balanced classification thresholds.
# Final signal validation must also pass risk and market checks.
SIGNAL_THRESHOLDS = {
    "STRONG_BUY": 75,
    "EXCELLENT_BUY": 85,
}

MINIMUM_LAYER_SCORE = 0


# ============================================================
# MARKET FILTERS
# ============================================================

MARKET_FILTERS = {
    "quote_asset": "USDT",
    "spot_trading_only": True,

    "minimum_24h_quote_volume_usdt": 1_000_000,
    "minimum_price": 0.000001,

    "maximum_spread_percent": 0.20,
    "minimum_orderbook_depth_usdt": 10_000,

    "exclude_stablecoins": True,
    "exclude_tokenized_stocks": True,
    "exclude_leveraged_tokens": True,

    "excluded_symbol_suffixes": (
        "UPUSDT",
        "DOWNUSDT",
        "BULLUSDT",
        "BEARUSDT",
    ),
}


# ============================================================
# TECHNICAL INDICATOR DEFAULTS
# ============================================================

INDICATORS = {
    "rsi_period": 14,
    "adx_period": 14,
    "atr_period": 14,

    "ema_fast": 9,
    "ema_medium": 20,
    "ema_slow": 50,
    "ema_trend": 200,

    "volume_sma_period": 20,
    "macd_fast": 12,
    "macd_slow": 26,
    "macd_signal": 9,

    "bollinger_period": 20,
    "bollinger_std": 2,
}


# ============================================================
# BALANCED STRATEGY FILTERS
# ============================================================

STRATEGY_FILTERS = {
    "SCALP": {
        "minimum_relative_volume": 1.20,
        "minimum_adx": 18,
        "rsi_minimum": 45,
        "rsi_maximum": 75,
    },

    "SWING": {
        "minimum_relative_volume": 1.25,
        "minimum_adx": 20,
        "rsi_minimum": 45,
        "rsi_maximum": 75,
    },
}


# ============================================================
# RISK MANAGEMENT
# ============================================================

RISK_CONFIG = {
    # Percentage of available capital risked per trade.
    "risk_per_trade_percent": 1.0,
    "maximum_risk_per_trade_percent": 1.0,

    "maximum_open_positions": 3,
    "maximum_signals_per_scan": 3,

    # Balanced starting threshold; must be validated by backtesting.
    "minimum_net_risk_reward_ratio": 1.50,

    "minimum_stop_loss_percent": 0.30,
    "maximum_stop_loss_percent": 3.00,

    "maximum_portfolio_exposure_percent": 30.0,

    "use_atr_based_stop_loss": True,
    "use_structure_based_stop_loss": True,
}


# ============================================================
# FEES AND SLIPPAGE
# ============================================================

EXECUTION_COSTS = {
    # Default assumptions. Actual account fees may differ.
    "spot_fee_percent_per_side": 0.10,
    "estimated_slippage_percent_per_side": 0.05,

    "include_entry_fee": True,
    "include_exit_fee": True,
    "include_slippage": True,
}


# ============================================================
# ENTRY AND TARGET CONFIGURATION
# ============================================================

ENTRY_CONFIG = {
    "use_support_resistance": True,
    "use_atr_confirmation": True,
    "use_volume_confirmation": True,
    "use_orderbook_confirmation": True,

    "maximum_entry_deviation_percent": 0.50,
    "require_closed_candle_confirmation": True,
}

TARGET_CONFIG = {
    "target_1_net_rr": 1.0,
    "target_2_net_rr": 1.5,
    "target_3_net_rr": 2.0,

    "use_resistance_based_targets": True,
    "use_atr_based_targets": True,
}


# ============================================================
# BTC MARKET REGIME
# ============================================================

BTC_CONFIG = {
    "symbol": "BTCUSDT",
    "timeframes": ["15m", "1h", "4h"],

    "block_new_buys_on_extreme_bearish_regime": True,
    "reduce_score_on_bearish_regime": True,

    "bearish_score_penalty": 5,
    "neutral_score_penalty": 0,
}


# ============================================================
# SCANNER CONTROL
# ============================================================

SCANNER_CONFIG = {
    "scan_interval_seconds": 300,
    "maximum_coins_per_scan": 150,
    "maximum_workers": 5,

    "continue_on_single_symbol_error": True,
    "continue_on_tracking_error": True,
    "continue_on_telegram_error": True,
}


# ============================================================
# TELEGRAM CONFIGURATION
# ============================================================

TELEGRAM_CONFIG = {
    "enabled": True,

    # Configure these in GitHub Actions Secrets.
    "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
    "chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),

    "send_strong_buy": True,
    "send_excellent_buy": True,
    "send_error_notifications": True,
}


# ============================================================
# CAPITAL CONFIGURATION
# ============================================================

CAPITAL_CONFIG = {
    "capital_usdt": float(
        os.getenv("SCANNER_CAPITAL_USDT", "100")
    ),

    "default_capital_usdt": 100.0,
}


# ============================================================
# CANONICAL DATA PATHS
# ============================================================

# One shared source of truth for signal history.
# Tracker and Analytics should use the same path.

SIGNAL_HISTORY_FILE = (
    os.getenv("SIGNAL_HISTORY_FILE", "").strip()
    or "signal_history.json"
)

# Analytics output is separate from source history.
SIGNAL_ANALYTICS_FILE = (
    os.getenv("SIGNAL_ANALYTICS_FILE", "").strip()
    or "signal_analytics.json"
)

DATA_CONFIG = {
    # Other project data directories.
    "data_directory": "data",
    "logs_directory": "logs",
    "reports_directory": "reports",

    # Canonical Root-level files.
    "signal_history_file": SIGNAL_HISTORY_FILE,
    "signal_analytics_file": SIGNAL_ANALYTICS_FILE,

    "backup_enabled": True,
}


# ============================================================
# VALIDATION
# ============================================================

@dataclass(frozen=True)
class ConfigValidation:
    valid: bool
    errors: tuple[str, ...]


def validate_config() -> ConfigValidation:
    errors: list[str] = []

    # Spot-only restrictions.
    if TRADING_MODE != "SPOT_ONLY":
        errors.append(
            "Only SPOT_ONLY mode is permitted."
        )

    if (
        ENABLE_FUTURES
        or ENABLE_MARGIN
        or ENABLE_SHORT_SELLING
    ):
        errors.append(
            "Futures, Margin and Short Selling must remain disabled."
        )

    if MARKET_FILTERS["quote_asset"] != "USDT":
        errors.append(
            "Only USDT quote pairs are permitted."
        )

    if not MARKET_FILTERS["spot_trading_only"]:
        errors.append(
            "Spot trading restriction must remain enabled."
        )

    # Scoring validation.
    if sum(SCORING_WEIGHTS.values()) != MAX_TOTAL_SCORE:
        errors.append(
            "Seven-layer scoring weights must total 100."
        )

    if (
        SCALP_STRATEGY_WEIGHT
        + SWING_STRATEGY_WEIGHT
        != 100
    ):
        errors.append(
            "Scalp and Swing weights must total 100."
        )

    if not SCALP_ENABLED and not SWING_ENABLED:
        errors.append(
            "At least one strategy must be enabled."
        )

    if not (
        0 <= SIGNAL_THRESHOLDS["STRONG_BUY"]
        <= SIGNAL_THRESHOLDS["EXCELLENT_BUY"]
        <= MAX_TOTAL_SCORE
    ):
        errors.append(
            "Invalid signal classification thresholds."
        )

    # Risk validation.
    risk = RISK_CONFIG["risk_per_trade_percent"]
    maximum_risk = RISK_CONFIG[
        "maximum_risk_per_trade_percent"
    ]

    if risk <= 0 or risk > maximum_risk:
        errors.append(
            "Invalid risk_per_trade_percent."
        )

    if maximum_risk > 1.0:
        errors.append(
            "Maximum risk per trade cannot exceed 1%."
        )

    if (
        RISK_CONFIG["minimum_net_risk_reward_ratio"]
        <= 0
    ):
        errors.append(
            "Minimum net risk/reward ratio must be positive."
        )

    if (
        RISK_CONFIG["minimum_stop_loss_percent"]
        <= 0
        or RISK_CONFIG["maximum_stop_loss_percent"]
        < RISK_CONFIG["minimum_stop_loss_percent"]
    ):
        errors.append(
            "Invalid stop-loss percentage configuration."
        )

    # Capital validation.
    if CAPITAL_CONFIG["capital_usdt"] <= 0:
        errors.append(
            "Capital must be greater than zero."
        )

    # Network validation.
    if HTTP_TIMEOUT_SECONDS <= 0:
        errors.append(
            "HTTP timeout must be positive."
        )

    if HTTP_MAX_RETRIES < 0:
        errors.append(
            "HTTP retries cannot be negative."
        )

    if KLINE_LIMIT < 1 or ORDERBOOK_LIMIT < 1:
        errors.append(
            "Market data limits must be positive."
        )

    # Strategy validation.
    for strategy_name, filters in STRATEGY_FILTERS.items():
        if (
            filters["rsi_minimum"]
            >= filters["rsi_maximum"]
        ):
            errors.append(
                f"Invalid RSI range for {strategy_name}."
            )

    for strategy_name, strategy in STRATEGIES.items():
        if (
            strategy["enabled"]
            and not strategy["timeframes"]
        ):
            errors.append(
                f"No timeframes configured for {strategy_name}."
            )

    # Canonical path validation.
    if not SIGNAL_HISTORY_FILE.strip():
        errors.append(
            "Signal history file path cannot be empty."
        )

    if not SIGNAL_ANALYTICS_FILE.strip():
        errors.append(
            "Signal analytics file path cannot be empty."
        )

    if (
        SIGNAL_HISTORY_FILE
        == SIGNAL_ANALYTICS_FILE
    ):
        errors.append(
            "History and Analytics must use separate files."
        )

    return ConfigValidation(
        valid=not errors,
        errors=tuple(errors),
    )


# ============================================================
# CONFIGURATION SUMMARY
# ============================================================

def get_config_summary() -> dict:
    return {
        "project": PROJECT_NAME,
        "version": PROJECT_VERSION,
        "formula": FORMULA_VERSION,
        "market": TRADING_MARKET,
        "mode": TRADING_MODE,

        "scalp_enabled": SCALP_ENABLED,
        "swing_enabled": SWING_ENABLED,

        "maximum_score": MAX_TOTAL_SCORE,
        "scoring_weights": SCORING_WEIGHTS.copy(),
        "signal_thresholds": SIGNAL_THRESHOLDS.copy(),

        "risk_per_trade_percent": RISK_CONFIG[
            "risk_per_trade_percent"
        ],

        "minimum_net_risk_reward_ratio": RISK_CONFIG[
            "minimum_net_risk_reward_ratio"
        ],

        "capital_usdt": CAPITAL_CONFIG["capital_usdt"],

        "signal_history_file": SIGNAL_HISTORY_FILE,
        "signal_analytics_file": SIGNAL_ANALYTICS_FILE,
    }


# ============================================================
# DIRECT CONFIGURATION CHECK
# ============================================================

if __name__ == "__main__":
    result = validate_config()

    if result.valid:
        print("V4 CONFIGURATION: VALID")
        print(get_config_summary())

    else:
        print("V4 CONFIGURATION: INVALID")

        for error in result.errors:
            print(f"ERROR: {error}")
