
"""
File: main.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.3
Python: 3.11+

Purpose:
- Main application entry point.
- Connect the nine scanner pipeline stages.
- Keep all processing Binance Spot USDT BUY-only.
- Use the real EntryEngine interface.
- Normalize market timestamps for validation.
- Connect SignalTracker and SignalTrackerAdapter.
- Preserve original validated candidates after ranking.
- Register complete TradingSignal objects using real trade levels.
- Use Scanner.scan_once() and ScannerResult.final_signals.
- Send approved RankedSignal objects to Telegram.
- No order execution.

No strategy, scoring threshold, or ranking formula changes.
"""

from __future__ import annotations

import importlib
import inspect
import logging
import math
import os
import sys
import traceback
import uuid

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable


VERSION = "4.0.3"
SYSTEM_NAME = "Binance Spot Smart Signal Scanner V4"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


# =========================================================
# LOGGING
# =========================================================

def setup_logging() -> logging.Logger:
    logger = logging.getLogger("spot_scanner_v4")

    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s"
    )

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    return logger


logger = setup_logging()


# =========================================================
# EXCEPTIONS
# =========================================================

class StartupError(RuntimeError):
    pass


class IntegrationError(RuntimeError):
    pass


class PipelineError(RuntimeError):
    pass


# =========================================================
# GENERAL HELPERS
# =========================================================

def get_value(
    obj: Any,
    *names: str,
    default: Any = None,
) -> Any:

    if obj is None:
        return default

    for name in names:

        if isinstance(obj, dict):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)

        if value is not None:
            return value

    return default


def as_list(value: Any) -> list:

    if value is None:
        return []

    if isinstance(value, list):
        return value

    if isinstance(value, (tuple, set)):
        return list(value)

    return [value]


def symbol_of(obj: Any) -> str:

    return str(
        get_value(
            obj,
            "symbol",
            default="",
        ) or ""
    ).upper().strip()


def is_spot_usdt_symbol(symbol: str) -> bool:

    symbol = str(symbol or "").upper().strip()

    if not symbol.endswith("USDT") or len(symbol) <= 4:
        return False

    blocked_suffixes = (
        "UPUSDT",
        "DOWNUSDT",
        "BULLUSDT",
        "BEARUSDT",
    )

    return not symbol.endswith(blocked_suffixes)


def enum_value(value: Any) -> str:

    return str(
        getattr(value, "value", value) or ""
    ).upper().strip()


def is_approved_buy_signal(signal: Any) -> bool:

    symbol = symbol_of(signal)

    if not is_spot_usdt_symbol(symbol):
        return False

    side = enum_value(
        get_value(
            signal,
            "side",
            "direction",
            default="BUY",
        )
    )

    if side not in ("BUY", "LONG"):
        return False

    classification = enum_value(
        get_value(
            signal,
            "classification",
            "signal_type",
            default="",
        )
    )

    return classification in (
        "STRONG BUY",
        "EXCELLENT BUY",
    )


def finite_float(value: Any, default=None):

    try:
        number = float(value)

        if not math.isfinite(number):
            return default

        return number

    except (TypeError, ValueError):
        return default


def to_timestamp(value: Any):

    if value is None:
        return None

    if isinstance(value, datetime):

        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)

        return value.timestamp()

    if isinstance(value, (int, float)):

        number = finite_float(value)

        if number is None:
            return None

        # Milliseconds to seconds.
        if number > 100_000_000_000:
            number /= 1000.0

        return number

    if isinstance(value, str):

        try:
            parsed = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )

            if parsed.tzinfo is None:
                parsed = parsed.replace(
                    tzinfo=timezone.utc
                )

            return parsed.timestamp()

        except ValueError:
            return None

    return None


def object_to_dict(obj: Any) -> dict:

    if isinstance(obj, dict):
        return dict(obj)

    try:
        module = importlib.import_module("models")
        converter = getattr(
            module,
            "to_plain_dict",
            None,
        )

        if callable(converter):
            result = converter(obj)

            if isinstance(result, dict):
                return dict(result)

    except Exception:
        pass

    if hasattr(obj, "__dict__"):
        return dict(vars(obj))

    return {}


def normalize_market_snapshot(snapshot: Any) -> dict:

    data = object_to_dict(snapshot)

    timestamp = to_timestamp(
        get_value(
            snapshot,
            "timestamp",
            "captured_at",
            "updated_at",
            "time",
        )
    )

    last_price = finite_float(
        get_value(
            snapshot,
            "last_price",
            "price",
        )
    )

    bid = finite_float(
        get_value(
            snapshot,
            "bid_price",
            "bid",
        )
    )

    ask = finite_float(
        get_value(
            snapshot,
            "ask_price",
            "ask",
        )
    )

    spread = finite_float(
        get_value(
            snapshot,
            "spread_percent",
        )
    )

    if spread is None and bid and ask and bid > 0:
        spread = ((ask - bid) / bid) * 100.0

    data.update({
        "symbol": symbol_of(snapshot),
        "last_price": last_price,
        "timestamp": timestamp,
        "bid_price": bid,
        "ask_price": ask,
        "spread_percent": spread,
    })

    return data


def normalize_liquidity(liquidity: Any) -> dict:

    data = object_to_dict(liquidity)

    timestamp = to_timestamp(
        get_value(
            liquidity,
            "timestamp",
            "captured_at",
            "updated_at",
            "time",
        )
    )

    data["timestamp"] = timestamp

    return data


def call_with_supported_kwargs(
    function: Callable,
    **kwargs,
) -> Any:
    """
    Pass only supported keyword arguments.
    Required arguments are never fabricated.
    """

    try:
        signature = inspect.signature(function)

    except (TypeError, ValueError):
        return function(**kwargs)

    parameters = signature.parameters

    accepts_kwargs = any(
        parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )

    if accepts_kwargs:
        return function(**kwargs)

    filtered = {
        key: value
        for key, value in kwargs.items()
        if key in parameters
    }

    return function(**filtered)


def load_module(module_name: str):

    try:
        return importlib.import_module(module_name)

    except Exception as exc:
        raise StartupError(
            f"Cannot import module '{module_name}': {exc}"
        ) from exc


def load_class(
    module_name: str,
    class_names: tuple[str, ...],
):

    module = load_module(module_name)

    for class_name in class_names:

        cls = getattr(module, class_name, None)

        if inspect.isclass(cls):
            return cls

    raise StartupError(
        f"No supported class found in '{module_name}'. "
        f"Expected one of: {', '.join(class_names)}"
    )


def resolve_method(
    instance: Any,
    method_names: tuple[str, ...],
    component_name: str,
) -> Callable:

    for method_name in method_names:

        method = getattr(instance, method_name, None)

        if callable(method):
            return method

    raise IntegrationError(
        f"{component_name}: no compatible method found. "
        f"Expected one of: {', '.join(method_names)}"
    )


def call_engine(
    instance: Any,
    method_names: tuple[str, ...],
    component_name: str,
    **kwargs,
) -> Any:

    method = resolve_method(
        instance,
        method_names,
        component_name,
    )

    try:
        return call_with_supported_kwargs(
            method,
            **kwargs,
        )

    except Exception as exc:
        raise IntegrationError(
            f"{component_name} execution failed: {exc}"
        ) from exc


def require_result(value: Any, stage_name: str):

    if value is None:
        raise PipelineError(
            f"{stage_name} returned None."
        )

    return value


def env_bool(value: Any, default: bool = False) -> bool:

    if value is None:
        return default

    if isinstance(value, bool):
        return value

    return str(value).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
        "enabled",
    )


# =========================================================
# CONFIGURATION
# =========================================================

@dataclass
class RuntimeConfig:

    max_candidates: int = 30
    max_signals: int = 3

    capital_usdt: float = 100.0
    risk_percent: float = 1.0
    allocation_percent: float = 50.0

    scan_timeframes: tuple[str, ...] = (
        "5m",
        "15m",
        "30m",
        "1h",
    )

    btc_timeframes: tuple[str, ...] = (
        "15m",
        "1h",
        "4h",
    )

    def validate(self):

        if self.max_candidates < 1:
            raise StartupError(
                "MAX_CANDIDATES must be at least 1."
            )

        if not 1 <= self.max_signals <= 3:
            raise StartupError(
                "MAX_SIGNALS must be between 1 and 3."
            )

        if (
            not math.isfinite(self.capital_usdt)
            or self.capital_usdt <= 0
        ):
            raise StartupError(
                "SCANNER_CAPITAL_USDT must be greater than zero."
            )

        if (
            not math.isfinite(self.risk_percent)
            or not 0 < self.risk_percent <= 1.0
        ):
            raise StartupError(
                "Risk percentage must be above 0 and at most 1%."
            )

        if (
            not math.isfinite(self.allocation_percent)
            or not 0 < self.allocation_percent <= 100
        ):
            raise StartupError(
                "Allocation percentage must be between 0 and 100."
            )


def load_runtime_config() -> RuntimeConfig:

    try:
        config_module = importlib.import_module("config")

    except Exception as exc:
        logger.warning(
            "config.py could not be imported; "
            "environment variables will be used: %s",
            exc,
        )
        config_module = None

    def config_value(names, default):

        # Environment variables take precedence.
        for name in names:

            value = os.getenv(name)

            if value is not None:
                return value

        if config_module is not None:

            for name in names:

                value = getattr(
                    config_module,
                    name,
                    None,
                )

                if value is not None:
                    return value

        return default

    capital = config_value(
        (
            "SCANNER_CAPITAL_USDT",
            "CAPITAL_USDT",
        ),
        100.0,
    )

    risk = config_value(
        (
            "RISK_PERCENT",
            "MAX_RISK_PERCENT",
        ),
        1.0,
    )

    allocation = config_value(
        (
            "ALLOCATION_PERCENT",
            "MAX_ALLOCATION_PERCENT",
        ),
        50.0,
    )

    candidates = config_value(
        ("MAX_CANDIDATES",),
        30,
    )

    signals = config_value(
        (
            "MAX_SIGNALS_PER_RUN",
            "MAX_SIGNALS",
        ),
        3,
    )

    try:

        runtime = RuntimeConfig(
            max_candidates=int(candidates),
            max_signals=int(signals),
            capital_usdt=float(capital),
            risk_percent=float(risk),
            allocation_percent=float(allocation),
        )

    except (TypeError, ValueError) as exc:

        raise StartupError(
            f"Invalid runtime configuration: {exc}"
        ) from exc

    runtime.validate()

    return runtime


# =========================================================
# ENGINE CONTAINER
# =========================================================

class EngineContainer:

    def __init__(self):

        self.market_data = None
        self.coin_selector = None
        self.market_filter = None
        self.btc_regime = None

        self.technical_engine = None
        self.structure_engine = None
        self.volume_engine = None
        self.liquidity_engine = None
        self.fundamental_engine = None

        self.entry_engine = None
        self.risk_manager = None
        self.scoring_engine = None
        self.signal_validator = None
        self.signal_ranker = None

        self.signal_tracker = None
        self.signal_tracker_adapter = None

        self.scanner = None

    @staticmethod
    def _create(
        module_name: str,
        class_names: tuple[str, ...],
        component_name: str,
    ):

        cls = load_class(
            module_name,
            class_names,
        )

        try:
            return cls()

        except Exception as exc:
            raise StartupError(
                f"Cannot initialize {component_name}: {exc}"
            ) from exc

    def initialize(self):

        logger.info("Initializing V4 engines.")

        self.market_data = self._create(
            "market_data",
            ("MarketDataService",),
            "MarketDataService",
        )

        self.coin_selector = self._create(
            "coin_selector",
            ("CoinSelector",),
            "CoinSelector",
        )

        self.market_filter = self._create(
            "market_filter",
            ("MarketFilter",),
            "MarketFilter",
        )

        self.btc_regime = self._create(
            "btc_regime",
            (
                "BTCRegimeEngine",
                "BTCRegimeAnalyzer",
                "BTCRegime",
            ),
            "BTC Regime Engine",
        )

        self.technical_engine = self._create(
            "technical_engine",
            (
                "TechnicalEngine",
                "TechnicalAnalyzer",
            ),
            "Technical Engine",
        )

        self.structure_engine = self._create(
            "structure_engine",
            (
                "StructureEngine",
                "StructureAnalyzer",
            ),
            "Structure Engine",
        )

        self.volume_engine = self._create(
            "volume_engine",
            (
                "VolumeEngine",
                "VolumeAnalyzer",
            ),
            "Volume Engine",
        )

        self.liquidity_engine = self._create(
            "liquidity_engine",
            (
                "LiquidityEngine",
                "LiquidityAnalyzer",
            ),
            "Liquidity Engine",
        )

        self.fundamental_engine = self._create(
            "fundamental_engine",
            (
                "FundamentalEngine",
                "FundamentalAnalyzer",
            ),
            "Fundamental Engine",
        )

        self.entry_engine = self._create(
            "entry_engine",
            ("EntryEngine",),
            "Entry Engine",
        )

        self.risk_manager = self._create(
            "risk_manager",
            ("RiskManager",),
            "Risk Manager",
        )

        self.scoring_engine = self._create(
            "scoring_engine",
            ("ScoringEngine",),
            "Scoring Engine",
        )

        self.signal_validator = self._create(
            "signal_validator",
            ("SignalValidator",),
            "Signal Validator",
        )

        self.signal_ranker = self._create(
            "signal_ranker",
            (
                "SignalRanker",
                "SignalRankingEngine",
            ),
            "Signal Ranker",
        )

        # Tracker and adapter are mandatory integrations.
        tracker_class = load_class(
            "signal_tracker",
            ("SignalTracker",),
        )

        adapter_class = load_class(
            "signal_tracker_adapter",
            ("SignalTrackerAdapter",),
        )

        try:
            self.signal_tracker = tracker_class()

            self.signal_tracker_adapter = adapter_class(
                self.signal_tracker
            )

        except Exception as exc:
            raise StartupError(
                f"Cannot initialize SignalTracker integration: {exc}"
            ) from exc

        logger.info(
            "Engine initialization completed."
        )


# =========================================================
# PIPELINE HANDLERS
# =========================================================

class PipelineHandlers:

    def __init__(
        self,
        engines: EngineContainer,
        config: RuntimeConfig,
    ):

        self.e = engines
        self.config = config

        # Original validated candidates retained after ranking.
        self.ranked_candidate_map = {}

        self.handlers = {
            "fetch_market": self.fetch_market,
            "select_coins": self.select_coins,
            "filter_market": self.filter_market,
            "analyze_btc": self.analyze_btc,
            "analyze_candidates": self.analyze_candidates,
            "build_entries": self.build_entries,
            "calculate_risk": self.calculate_risk,
            "validate_signals": self.validate_signals,
            "rank_signals": self.rank_signals,
        }

    # -----------------------------------------------------
    # Stage 1: Fetch Market
    # -----------------------------------------------------

    def fetch_market(self, context: dict) -> dict:

        snapshots = self.e.market_data.get_all_market_tickers()

        snapshots = as_list(
            require_result(
                snapshots,
                "fetch_market",
            )
        )

        if not snapshots:
            raise PipelineError(
                "Market data returned no snapshots."
            )

        snapshots = [
            item
            for item in snapshots
            if is_spot_usdt_symbol(symbol_of(item))
        ]

        if not snapshots:
            raise PipelineError(
                "No eligible Binance Spot USDT market snapshots."
            )

        return {
            "market_data": snapshots,
            "market_snapshot_count": len(snapshots),
        }

    # -----------------------------------------------------
    # Stage 2: Select Coins
    # -----------------------------------------------------

    def select_coins(self, context: dict) -> dict:

        snapshots = context.get("market_data", [])

        result = self.e.coin_selector.select_from_snapshots(
            snapshots,
            max_candidates=self.config.max_candidates,
        )

        result = require_result(
            result,
            "select_coins",
        )

        candidates = as_list(
            get_value(
                result,
                "candidates",
                default=[],
            )
        )

        candidates = [
            item
            for item in candidates
            if is_spot_usdt_symbol(symbol_of(item))
        ]

        return {
            "selection_result": result,
            "selected_candidates": candidates,
        }

    # -----------------------------------------------------
    # Stage 3: Filter Market
    # -----------------------------------------------------

    def filter_market(self, context: dict) -> dict:

        candidates = context.get(
            "selected_candidates",
            [],
        )

        snapshots = context.get(
            "market_data",
            [],
        )

        snapshots_by_symbol = {
            symbol_of(item): item
            for item in snapshots
            if symbol_of(item)
        }

        result = self.e.market_filter.filter_candidates(
            candidates,
            snapshots_by_symbol=snapshots_by_symbol,
        )

        result = require_result(
            result,
            "filter_market",
        )

        accepted = as_list(
            get_value(
                result,
                "accepted",
                default=[],
            )
        )

        accepted = [
            item
            for item in accepted
            if is_spot_usdt_symbol(symbol_of(item))
        ]

        return {
            "market_filter_result": result,
            "filtered_candidates": accepted,
            "snapshots_by_symbol": snapshots_by_symbol,
        }

    # -----------------------------------------------------
    # Stage 4: Analyze BTC
    # -----------------------------------------------------

    def analyze_btc(self, context: dict) -> dict:

        candles = {}

        for timeframe in self.config.btc_timeframes:

            candles[timeframe] = (
                self.e.market_data.get_klines(
                    "BTCUSDT",
                    timeframe,
                    limit=300,
                    closed_only=True,
                )
            )

            if not candles[timeframe]:
                raise PipelineError(
                    f"BTC {timeframe} closed candles unavailable."
                )

        result = call_engine(
            self.e.btc_regime,
            (
                "analyze",
                "analyze_market",
                "detect_regime",
                "evaluate",
                "get_regime",
            ),
            "BTC Regime Engine",
            symbol="BTCUSDT",
            candles=candles,
            candles_by_timeframe=candles,
            timeframes=candles,
        )

        result = require_result(
            result,
            "analyze_btc",
        )

        permission = get_value(
            result,
            "allow_new_longs",
            "buy_allowed",
            "allow_long",
            "long_allowed",
            default=None,
        )

        if permission is None:
            raise PipelineError(
                "BTC regime result does not expose BUY permission."
            )

        return {
            "btc_regime": result,
            "btc_candles": candles,
            "btc_permission": bool(permission),
        }

    # -----------------------------------------------------
    # Stage 5: Analyze Candidates
    # -----------------------------------------------------

    def analyze_candidates(self, context: dict) -> dict:

        candidates = context.get(
            "filtered_candidates",
            [],
        )

        snapshots = context.get(
            "snapshots_by_symbol",
            {},
        )

        results = []

        for candidate in candidates:

            symbol = symbol_of(candidate)

            if not is_spot_usdt_symbol(symbol):
                continue

            snapshot = snapshots.get(symbol)

            if snapshot is None:
                logger.info(
                    "%s skipped: market snapshot missing.",
                    symbol,
                )
                continue

            candles = {}

            for timeframe in self.config.scan_timeframes:

                candles[timeframe] = (
                    self.e.market_data.get_klines(
                        symbol,
                        timeframe,
                        limit=300,
                        closed_only=True,
                    )
                )

            if (
                not candles.get("5m")
                or not candles.get("15m")
            ):
                logger.info(
                    "Skipping %s: required closed candles unavailable.",
                    symbol,
                )
                continue

            common = {
                "symbol": symbol,
                "candidate": candidate,
                "market": snapshot,
                "snapshot": snapshot,
                "candles": candles,
                "candles_by_timeframe": candles,
                "timeframes": candles,
            }

            technical = call_engine(
                self.e.technical_engine,
                (
                    "analyze",
                    "evaluate",
                    "analyze_symbol",
                ),
                "Technical Engine",
                **common,
            )

            structure = call_engine(
                self.e.structure_engine,
                (
                    "analyze",
                    "evaluate",
                    "analyze_structure",
                ),
                "Structure Engine",
                **common,
                technical=technical,
            )

            volume = call_engine(
                self.e.volume_engine,
                (
                    "analyze",
                    "evaluate",
                    "analyze_volume",
                ),
                "Volume Engine",
                **common,
            )

            liquidity = call_engine(
                self.e.liquidity_engine,
                (
                    "analyze",
                    "evaluate",
                    "analyze_liquidity",
                ),
                "Liquidity Engine",
                **common,
            )

            fundamental = call_engine(
                self.e.fundamental_engine,
                (
                    "analyze",
                    "evaluate",
                    "analyze_fundamentals",
                ),
                "Fundamental Engine",
                **common,
            )

            results.append({
                "symbol": symbol,
                "candidate": candidate,
                "market": snapshot,
                "candles": candles,

                "technical": require_result(
                    technical,
                    f"{symbol} technical",
                ),

                "structure": require_result(
                    structure,
                    f"{symbol} structure",
                ),

                "volume": require_result(
                    volume,
                    f"{symbol} volume",
                ),

                "liquidity": require_result(
                    liquidity,
                    f"{symbol} liquidity",
                ),

                "fundamental": require_result(
                    fundamental,
                    f"{symbol} fundamental",
                ),
            })

        return {
            "analysis_results": results,
        }

    # -----------------------------------------------------
    # Stage 6: Build Entries and Score Inputs
    # -----------------------------------------------------

    def build_entries(self, context: dict) -> dict:

        analysis_results = context.get(
            "analysis_results",
            [],
        )

        entry_plans = []
        scored_candidates = []

        for analysis in analysis_results:

            symbol = analysis["symbol"]

            # EntryEngine expects a sequence of Candle objects,
            # not a dictionary containing multiple timeframes.
            candles_15m = analysis["candles"].get("15m", [])

            if not candles_15m:
                logger.info(
                    "%s skipped: 15m candles unavailable for entry.",
                    symbol,
                )
                continue

            market = normalize_market_snapshot(
                analysis["market"]
            )

            current_price = finite_float(
                market.get("last_price")
            )

            if current_price is None or current_price <= 0:
                logger.info(
                    "%s skipped: invalid current market price.",
                    symbol,
                )
                continue

            entry_plan = call_engine(
                self.e.entry_engine,
                (
                    "analyze",
                    "evaluate",
                ),
                "Entry Engine",
                symbol=symbol,
                candles=candles_15m,
                current_price=current_price,
                technical=analysis["technical"],
                structure=analysis["structure"],
                timeframe="15m",
            )

            entry_plan = require_result(
                entry_plan,
                f"{symbol} entry plan",
            )

            if get_value(
                entry_plan,
                "valid",
                default=False,
            ) is not True:
                continue

            layer_scores = {
                "entry_quality": get_value(
                    entry_plan,
                    "entry_quality_score",
                    default=None,
                ),

                "technical": get_value(
                    analysis["technical"],
                    "score",
                    "technical_score",
                    default=None,
                ),

                "structure": get_value(
                    analysis["structure"],
                    "score",
                    "structure_score",
                    default=None,
                ),

                "volume": get_value(
                    analysis["volume"],
                    "score",
                    "volume_score",
                    default=None,
                ),

                "liquidity": get_value(
                    analysis["liquidity"],
                    "score",
                    "liquidity_score",
                    default=None,
                ),

                "fundamental": get_value(
                    analysis["fundamental"],
                    "score",
                    "fundamental_score",
                    default=None,
                ),

                "risk_reward": None,
            }

            scored_candidates.append({
                **analysis,
                "market_normalized": market,
                "entry_plan": entry_plan,
                "layer_scores": layer_scores,
            })

            entry_plans.append(entry_plan)

        return {
            "entry_plans": entry_plans,
            "scored_candidates": scored_candidates,
        }

    # -----------------------------------------------------
    # Stage 7: Calculate Risk and Complete Scoring
    # -----------------------------------------------------

    def calculate_risk(self, context: dict) -> dict:

        results = []

        for item in context.get(
            "scored_candidates",
            [],
        ):

            symbol = item["symbol"]
            entry_plan = item["entry_plan"]

            risk = self.e.risk_manager.calculate(
                candidate=item["candidate"],
                entry_plan=entry_plan,
                capital_usdt=self.config.capital_usdt,
                risk_percent=self.config.risk_percent,
                allocation_percent=self.config.allocation_percent,
            )

            risk = require_result(
                risk,
                f"{symbol} risk",
            )

            if (
                get_value(risk, "valid", default=False) is not True
                or get_value(risk, "approved", default=False) is not True
            ):
                continue

            layers = dict(item["layer_scores"])

            net_rr = get_value(
                risk,
                "net_rr_t2",
                "net_rr",
                default=None,
            )

            net_rr = finite_float(net_rr)

            if net_rr is None or net_rr <= 0:
                continue

            layers["risk_reward"] = min(
                100.0,
                max(
                    0.0,
                    net_rr / 3.0 * 100.0,
                ),
            )

            normalized_layers = {}

            for name, value in layers.items():

                number = finite_float(value)

                if number is None:
                    normalized_layers[name] = None
                else:
                    normalized_layers[name] = number

            if any(
                value is None
                for value in normalized_layers.values()
            ):
                logger.info(
                    "Skipping %s: one or more scoring layers missing.",
                    symbol,
                )
                continue

            liquidity_valid = (
                get_value(
                    item["liquidity"],
                    "valid",
                    "approved",
                    default=False,
                ) is True
            )

            score_input = {
                "symbol": symbol,
                "layer_scores": normalized_layers,
                "data_valid": True,
                "spot_pair_valid": is_spot_usdt_symbol(symbol),
                "entry_valid": True,
                "risk_valid": True,
                "liquidity_valid": liquidity_valid,
                "btc_permission": context["btc_permission"],
            }

            scoring = call_engine(
                self.e.scoring_engine,
                (
                    "score",
                    "evaluate",
                    "calculate",
                    "calculate_score",
                ),
                "Scoring Engine",
                candidate=score_input,
                data=score_input,
                **score_input,
            )

            scoring = require_result(
                scoring,
                f"{symbol} scoring",
            )

            results.append({
                **item,
                "risk_result": risk,
                "layer_scores": normalized_layers,
                "scoring": scoring,
            })

        return {
            "risk_results": [
                item["risk_result"]
                for item in results
            ],
            "risk_scored_candidates": results,
        }

    # -----------------------------------------------------
    # Stage 8: Validate Signals
    # -----------------------------------------------------

    def validate_signals(self, context: dict) -> dict:

        validated = []

        tracker = self.e.signal_tracker

        if tracker is None:
            raise PipelineError(
                "SignalTracker is not connected."
            )

        for item in context.get(
            "risk_scored_candidates",
            [],
        ):

            symbol = item["symbol"]

            duplicate_method = resolve_method(
                tracker,
                (
                    "is_duplicate",
                    "check_duplicate",
                    "has_active_signal",
                ),
                "SignalTracker duplicate check",
            )

            duplicate_check = call_with_supported_kwargs(
                duplicate_method,
                symbol=symbol,
            )

            # Only the exact boolean False allows continuation.
            if duplicate_check is not False:
                logger.info(
                    "%s skipped: duplicate check did not return False.",
                    symbol,
                )
                continue

            market = item["market_normalized"]
            liquidity = normalize_liquidity(
                item["liquidity"]
            )

            validation = self.e.signal_validator.validate(
                candidate=item["candidate"],
                market=market,
                btc_regime=context["btc_regime"],
                scoring=item["scoring"],
                entry_plan=item["entry_plan"],
                risk_result=item["risk_result"],
                liquidity=liquidity,
                technical=item["technical"],
                structure=item["structure"],
                volume=item["volume"],
                duplicate_check=False,
            )

            validation = require_result(
                validation,
                f"{symbol} validation",
            )

            if get_value(
                validation,
                "valid",
                "approved",
                default=False,
            ) is not True:
                continue

            validated.append({
                **item,
                "validation": validation,
            })

        return {
            "validated_signals": validated,
        }

    # -----------------------------------------------------
    # Stage 9: Rank Signals
    # -----------------------------------------------------

    def rank_signals(self, context: dict) -> dict:

        signals = context.get(
            "validated_signals",
            [],
        )

        self.ranked_candidate_map = {}

        if not signals:
            return {
                "ranked_signals": [],
                "signal_count": 0,
            }

        result = call_engine(
            self.e.signal_ranker,
            (
                "rank",
                "rank_signals",
                "sort_signals",
                "select_top_signals",
            ),
            "Signal Ranker",
            candidates=signals,
            max_signals=self.config.max_signals,
        )

        result = require_result(
            result,
            "rank_signals",
        )

        ranked = as_list(
            get_value(
                result,
                "signals",
                "ranked_signals",
                "results",
                default=result,
            )
        )

        safe_signals = [
            signal
            for signal in ranked
            if is_approved_buy_signal(signal)
        ]

        safe_signals = safe_signals[
            :self.config.max_signals
        ]

        # Preserve the full original candidate for each RankedSignal.
        validated_by_symbol = {
            item["symbol"]: item
            for item in signals
        }

        for ranked_signal in safe_signals:

            symbol = symbol_of(ranked_signal)

            original = validated_by_symbol.get(symbol)

            if original is not None:
                self.ranked_candidate_map[symbol] = original

        return {
            "ranked_signals": safe_signals,
            "signal_count": len(safe_signals),
        }


# =========================================================
# TRACKER SIGNAL CONSTRUCTION
# =========================================================

def create_trading_signal(
    ranked_signal: Any,
    original: dict,
):
    """
    Build the complete models.TradingSignal from the original
    validated candidate. Never invent missing price levels.
    """

    models = load_module("models")

    required_names = (
        "TradingSignal",
        "TradeLevels",
        "SignalScore",
        "LayerScore",
        "StrategyType",
        "SignalType",
        "SignalStatus",
        "MarketRegime",
    )

    missing = [
        name
        for name in required_names
        if not hasattr(models, name)
    ]

    if missing:
        raise IntegrationError(
            "models.py missing required model definitions: "
            + ", ".join(missing)
        )

    symbol = symbol_of(ranked_signal)

    if not is_spot_usdt_symbol(symbol):
        raise IntegrationError(
            "Tracker rejected a non-USDT Spot symbol."
        )

    classification = enum_value(
        get_value(
            ranked_signal,
            "classification",
            "signal_type",
        )
    )

    if classification not in (
        "STRONG BUY",
        "EXCELLENT BUY",
    ):
        raise IntegrationError(
            "Tracker rejected an unapproved signal classification."
        )

    entry_plan = original["entry_plan"]
    risk = original["risk_result"]
    scoring = original["scoring"]

    entry = finite_float(
        get_value(
            risk,
            "entry_price",
            default=get_value(entry_plan, "entry_price"),
        )
    )

    stop = finite_float(
        get_value(
            risk,
            "stop_loss",
            default=get_value(entry_plan, "stop_loss"),
        )
    )

    target_1 = finite_float(
        get_value(
            risk,
            "target_1",
            default=get_value(entry_plan, "target_1"),
        )
    )

    target_2 = finite_float(
        get_value(
            risk,
            "target_2",
            default=get_value(entry_plan, "target_2"),
        )
    )

    target_3 = finite_float(
        get_value(
            risk,
            "target_3",
            default=get_value(entry_plan, "target_3"),
        )
    )

    levels = (stop, entry, target_1, target_2, target_3)

    if any(value is None or value <= 0 for value in levels):
        raise IntegrationError(
            f"{symbol}: incomplete or invalid trade levels; "
            "signal will not be registered."
        )

    if not stop < entry < target_1 <= target_2 <= target_3:
        raise IntegrationError(
            f"{symbol}: invalid SL/Entry/Target ordering."
        )

    risk_percent = finite_float(
        get_value(
            risk,
            "actual_risk_percent",
            default=get_value(entry_plan, "risk_percent"),
        )
    )

    if risk_percent is None or risk_percent <= 0:
        raise IntegrationError(
            f"{symbol}: invalid risk percentage."
        )

    trade_levels = models.TradeLevels(
        entry_price=entry,
        stop_loss=stop,
        target_1=target_1,
        target_2=target_2,
        target_3=target_3,
        risk_percent=risk_percent,
        net_rr_1=finite_float(
            get_value(risk, "net_rr_t1", "net_rr_1")
        ),
        net_rr_2=finite_float(
            get_value(risk, "net_rr_t2", "net_rr_2")
        ),
        net_rr_3=finite_float(
            get_value(risk, "net_rr_t3", "net_rr_3")
        ),
    )

    layer_mapping = (
        ("btc_market_regime", "btc_market_regime"),
        ("technical_structure", "technical"),
        ("volume_momentum", "volume"),
        ("liquidity_order_flow", "liquidity"),
        ("entry_quality", "entry_quality"),
        ("risk_reward", "risk_reward"),
        ("fundamental_onchain", "fundamental"),
    )

    original_layers = original.get(
        "layer_scores",
        {},
    )

    layer_objects = []
    model_layer_values = {}

    for model_name, source_name in layer_mapping:

        value = finite_float(
            original_layers.get(source_name)
        )

        if value is None:
            # BTC regime score must come from scoring output.
            value = finite_float(
                get_value(
                    scoring,
                    model_name,
                    default=None,
                )
            )

        if value is None:
            raise IntegrationError(
                f"{symbol}: missing score layer '{model_name}'."
            )

        if not 0 <= value <= 100:
            raise IntegrationError(
                f"{symbol}: score layer '{model_name}' "
                "is outside 0-100."
            )

        model_layer_values[model_name] = value

        layer_objects.append(
            models.LayerScore(
                name=model_name,
                weight=1.0,
                score=value,
                reasons=[],
            )
        )

    signal_score = models.SignalScore(
        btc_market_regime=model_layer_values["btc_market_regime"],
        technical_structure=model_layer_values["technical_structure"],
        volume_momentum=model_layer_values["volume_momentum"],
        liquidity_order_flow=model_layer_values["liquidity_order_flow"],
        entry_quality=model_layer_values["entry_quality"],
        risk_reward=model_layer_values["risk_reward"],
        fundamental_onchain=model_layer_values["fundamental_onchain"],
        layers=layer_objects,
    )

    timeframe = str(
        get_value(
            entry_plan,
            "timeframe",
            default="15m",
        )
    )

    strategy_name = (
        "SCALP"
        if timeframe in ("5m", "15m")
        else "SWING"
    )

    strategy = getattr(
        models.StrategyType,
        strategy_name,
        None,
    )

    if strategy is None:
        raise IntegrationError(
            f"models.py does not support strategy {strategy_name}."
        )

    signal_type = (
        models.SignalType.EXCELLENT_BUY
        if classification == "EXCELLENT BUY"
        else models.SignalType.STRONG_BUY
    )

    regime_value = enum_value(
        get_value(
            original.get("btc_regime", {}),
            "regime",
            "market_regime",
            default="UNKNOWN",
        )
    )

    market_regime = getattr(
        models.MarketRegime,
        regime_value,
        models.MarketRegime.UNKNOWN,
    )

    now = datetime.now(timezone.utc)

    return models.TradingSignal(
        signal_id=str(uuid.uuid4()),
        symbol=symbol,
        strategy=strategy,
        signal_type=signal_type,
        score=signal_score,
        trade_levels=trade_levels,
        timeframe=timeframe,
        status=models.SignalStatus.PENDING,
        market_regime=market_regime,
        created_at=now,
        expires_at=now + timedelta(hours=24),
        reasons=as_list(
            get_value(
                ranked_signal,
                "reasons",
                default=[],
            )
        ),
        warnings=[],
    )


# =========================================================
# SCANNER CONNECTION
# =========================================================

def create_scanner(handlers: PipelineHandlers):

    cls = load_class(
        "scanner",
        ("Scanner",),
    )

    try:
        scanner = cls(
            stage_handlers=handlers.handlers,
            max_signals=handlers.config.max_signals,
        )

    except TypeError as exc:
        raise IntegrationError(
            "Scanner constructor does not match the expected "
            "V4 interface. Expected Scanner("
            "stage_handlers=..., max_signals=...). "
            f"Original error: {exc}"
        ) from exc

    if not callable(
        getattr(scanner, "scan_once", None)
    ):
        raise IntegrationError(
            "Scanner does not expose the required scan_once() method."
        )

    return scanner


# =========================================================
# MAIN APPLICATION
# =========================================================

class V4Application:

    def __init__(self):

        self.config = load_runtime_config()
        self.engines = EngineContainer()
        self.handlers = None

    def initialize(self):

        logger.info(
            "%s starting.",
            SYSTEM_NAME,
        )

        logger.info(
            "Version: %s",
            VERSION,
        )

        self.engines.initialize()

        self.handlers = PipelineHandlers(
            self.engines,
            self.config,
        )

        self.engines.scanner = create_scanner(
            self.handlers
        )

        logger.info(
            "Scanner initialized. Maximum signals: %s",
            self.config.max_signals,
        )

        logger.info(
            "Capital: %.2f USDT | Risk: %.2f%% | Allocation: %.2f%%",
            self.config.capital_usdt,
            self.config.risk_percent,
            self.config.allocation_percent,
        )

    # -----------------------------------------------------
    # Telegram Configuration
    # -----------------------------------------------------

    def telegram_is_enabled(self) -> bool:

        try:
            config_module = importlib.import_module(
                "config"
            )

            enabled = getattr(
                config_module,
                "TELEGRAM_ENABLED",
                None,
            )

            if enabled is not None:
                return env_bool(enabled)

        except Exception as exc:
            logger.warning(
                "Could not read TELEGRAM_ENABLED from config.py: %s",
                exc,
            )

        return env_bool(
            os.getenv("TELEGRAM_ENABLED"),
            default=True,
        )

    # -----------------------------------------------------
    # Telegram Notifications
    # -----------------------------------------------------

    def send_telegram_notifications(
        self,
        signals: list,
    ) -> int:
        """
        Telegram failure must never stop scanner execution.
        """

        if not signals:
            logger.info(
                "No approved signals to send to Telegram."
            )
            return 0

        if not self.telegram_is_enabled():
            logger.info(
                "Telegram notifications are disabled."
            )
            return 0

        safe_signals = [
            signal
            for signal in signals
            if is_approved_buy_signal(signal)
        ]

        if not safe_signals:
            logger.warning(
                "Telegram skipped: no valid Spot BUY signals."
            )
            return 0

        try:
            telegram_module = importlib.import_module(
                "telegram_bot"
            )

            send_method = getattr(
                telegram_module,
                "send_signals",
                None,
            )

            if not callable(send_method):
                logger.error(
                    "Telegram send_signals() method not found."
                )
                return 0

            result = send_method(safe_signals)

            if isinstance(result, bool):
                sent_count = int(result)

            elif isinstance(result, int):
                sent_count = max(0, result)

            else:
                logger.warning(
                    "Telegram returned an unexpected result type: %s",
                    type(result).__name__,
                )
                sent_count = 0

            logger.info(
                "Telegram notification completed. "
                "Reported sent count: %d",
                sent_count,
            )

            return sent_count

        except Exception:
            logger.exception(
                "Telegram notification failed. "
                "Scanner will continue safely."
            )

            return 0

    # -----------------------------------------------------
    # Register Complete Signals
    # -----------------------------------------------------

    def register_tracker_signals(
        self,
        ranked_signals: list,
    ) -> int:

        registered = 0

        adapter = self.engines.signal_tracker_adapter

        if adapter is None:
            logger.error(
                "SignalTrackerAdapter unavailable."
            )
            return 0

        register_method = getattr(
            adapter,
            "register_signal",
            None,
        )

        if not callable(register_method):
            logger.error(
                "SignalTrackerAdapter.register_signal() unavailable."
            )
            return 0

        for ranked_signal in ranked_signals:

            symbol = symbol_of(ranked_signal)

            original = self.handlers.ranked_candidate_map.get(
                symbol
            )

            if original is None:
                logger.warning(
                    "%s: original validated candidate not found; "
                    "tracker registration skipped.",
                    symbol,
                )
                continue

            try:
                trading_signal = create_trading_signal(
                    ranked_signal,
                    original,
                )

                result = register_method(
                    trading_signal
                )

                success = (
                    isinstance(result, dict)
                    and result.get("success") is True
                )

                if success:
                    registered += 1

                    logger.info(
                        "%s: complete TradingSignal registered.",
                        symbol,
                    )

                else:
                    logger.warning(
                        "%s: tracker registration not confirmed: %s",
                        symbol,
                        result,
                    )

            except Exception:
                logger.exception(
                    "%s: tracker registration failed.",
                    symbol,
                )

        logger.info(
            "Tracker registration completed: %d/%d",
            registered,
            len(ranked_signals),
        )

        return registered

    # -----------------------------------------------------
    # Run Scanner
    # -----------------------------------------------------

    def run(self):

        if self.engines.scanner is None:
            raise StartupError(
                "Scanner has not been initialized."
            )

        # The supplied Scanner interface uses scan_once().
        result = self.engines.scanner.scan_once()

        if result is None:
            logger.warning(
                "Scanner completed without a result object."
            )
            return None

        success = get_value(
            result,
            "success",
            default=False,
        )

        status = get_value(
            result,
            "status",
            default="UNKNOWN",
        )

        if success is not True:
            logger.error(
                "Scanner reported unsuccessful execution. Status: %s",
                status,
            )
            return result

        # ScannerResult exposes final_signals.
        signals = as_list(
            get_value(
                result,
                "final_signals",
                default=[],
            )
        )

        safe_signals = [
            signal
            for signal in signals
            if is_approved_buy_signal(signal)
        ]

        safe_signals = safe_signals[
            :self.config.max_signals
        ]

        logger.info(
            "Scanner run completed. Status: %s | "
            "Approved Spot BUY signals: %d",
            status,
            len(safe_signals),
        )

        if safe_signals:

            # Register full TradingSignal objects separately.
            self.register_tracker_signals(
                safe_signals
            )

            # Telegram continues to receive RankedSignal objects.
            self.send_telegram_notifications(
                safe_signals
            )

        else:
            logger.info(
                "No approved signals available for notification."
            )

        return result

    # -----------------------------------------------------
    # Shutdown
    # -----------------------------------------------------

    def close(self):

        market_data = self.engines.market_data

        if market_data is not None:

            close_method = getattr(
                market_data,
                "close",
                None,
            )

            if callable(close_method):

                try:
                    close_method()

                except Exception:
                    logger.exception(
                        "Market data shutdown error."
                    )


# =========================================================
# APPLICATION ENTRY POINT
# =========================================================

def main() -> int:

    app = V4Application()

    try:
        app.initialize()
        app.run()

    except Exception as exc:

        logger.error(
            "V4 execution stopped safely: %s",
            exc,
        )

        logger.debug(
            traceback.format_exc()
        )

        return 1

    finally:
        app.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
