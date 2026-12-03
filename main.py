
"""Binance Spot Smart Signal Scanner V4 - main application entry point.

Spot USDT BUY-only. No order execution. Existing scoring thresholds and ranking
formula are not modified. Missing/unverified scoring data fails closed.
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

from signal_tracker import DEFAULT_SIGNAL_EXPIRY_HOURS

VERSION = "4.0.6"
SYSTEM_NAME = "Binance Spot Smart Signal Scanner V4"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


# ---------------------------------------------------------------------------
# Logging and exceptions
# ---------------------------------------------------------------------------

def setup_logging() -> logging.Logger:
    log = logging.getLogger("spot_scanner_v4")
    if log.handlers:
        return log

    log.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)s | %(message)s"
        )
    )
    log.addHandler(handler)
    return log


logger = setup_logging()


class StartupError(RuntimeError):
    pass


class IntegrationError(RuntimeError):
    pass


class PipelineError(RuntimeError):
    pass


def calculate_signal_expiry(created_at: datetime) -> datetime:
    """Return the canonical V4 signal expiry timestamp."""
    if not isinstance(created_at, datetime):
        raise IntegrationError(
            "Signal creation time must be a datetime"
        )

    expiry_hours = DEFAULT_SIGNAL_EXPIRY_HOURS

    if (
        isinstance(expiry_hours, bool)
        or not isinstance(expiry_hours, int)
        or expiry_hours <= 0
    ):
        raise IntegrationError(
            "DEFAULT_SIGNAL_EXPIRY_HOURS must be a positive integer"
        )

    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    return created_at + timedelta(hours=expiry_hours)


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------

def get_value(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, dict):
            value = obj.get(name)
        else:
            value = (
                getattr(obj, name, None)
                if obj is not None
                else None
            )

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
        get_value(obj, "symbol", default="") or ""
    ).upper().strip()


def is_spot_usdt_symbol(symbol: str) -> bool:
    symbol = str(symbol or "").upper().strip()

    if not symbol.endswith("USDT") or len(symbol) <= 4:
        return False

    return not symbol.endswith(
        ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")
    )


def enum_value(value: Any) -> str:
    return str(
        getattr(value, "value", value) or ""
    ).upper().strip()


def is_approved_buy_signal(signal: Any) -> bool:
    symbol = symbol_of(signal)

    if not is_spot_usdt_symbol(symbol):
        return False

    side_value = get_value(
        signal, "side", "direction", default=None
    )
    side = enum_value(side_value)

    if side_value is None:
        signal_type = type(signal)

        if not (
            signal_type.__name__ == "RankedSignal"
            and signal_type.__module__ == "signal_ranker"
        ):
            return False

    elif side not in ("BUY", "LONG"):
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
        "STRONG_BUY",
        "EXCELLENT_BUY",
    )


def finite_float(value: Any, default=None):
    try:
        number = float(value)
        return number if math.isfinite(number) else default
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

        return (
            number / 1000.0
            if number > 100_000_000_000
            else number
        )

    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )

            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)

            return parsed.timestamp()

        except ValueError:
            return None

    return None


def object_to_dict(obj: Any) -> dict:
    if isinstance(obj, dict):
        return dict(obj)

    if obj is None:
        return {}

    try:
        models = importlib.import_module("models")
        converter = getattr(models, "to_plain_dict", None)

        if callable(converter):
            converted = converter(obj)

            if isinstance(converted, dict):
                return dict(converted)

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

    last = finite_float(
        get_value(snapshot, "last_price", "price")
    )
    bid = finite_float(
        get_value(snapshot, "bid_price", "bid")
    )
    ask = finite_float(
        get_value(snapshot, "ask_price", "ask")
    )
    spread = finite_float(
        get_value(snapshot, "spread_percent")
    )

    if (
        spread is None
        and bid is not None
        and ask is not None
        and bid > 0
        and ask >= bid
    ):
        spread = ((ask - bid) / bid) * 100.0

    data.update({
        "symbol": symbol_of(snapshot),
        "last_price": last,
        "timestamp": timestamp,
        "bid_price": bid,
        "ask_price": ask,
        "spread_percent": spread,
    })

    return data


def normalize_liquidity(value: Any) -> dict:
    data = object_to_dict(value)

    data["timestamp"] = to_timestamp(
        get_value(
            value,
            "timestamp",
            "captured_at",
            "updated_at",
            "time",
        )
    )

    return data


def import_module(name: str):
    try:
        return importlib.import_module(name)

    except Exception as exc:
        raise StartupError(
            f"Cannot import module '{name}': {exc}"
        ) from exc


def load_class(module_name: str, names: tuple[str, ...]):
    module = import_module(module_name)

    for name in names:
        cls = getattr(module, name, None)

        if inspect.isclass(cls):
            return cls

    raise StartupError(
        f"No supported class in {module_name}; "
        f"expected {', '.join(names)}"
    )


def instantiate(
    module_name: str,
    class_names: tuple[str, ...],
    component: str,
    *args,
):
    cls = load_class(module_name, class_names)

    try:
        return cls(*args)

    except Exception as exc:
        raise StartupError(
            f"Cannot initialize {component}: {exc}"
        ) from exc


def resolve_method(
    instance: Any,
    names: tuple[str, ...],
    component: str,
) -> Callable:
    for name in names:
        method = getattr(instance, name, None)

        if callable(method):
            return method

    raise IntegrationError(
        f"{component}: no compatible method; "
        f"expected {', '.join(names)}"
    )


def invoke_by_signature(
    method: Callable,
    values: dict[str, Any],
    aliases: dict[str, tuple[str, ...]] | None = None,
):
    """Bind only real supplied values to declared parameters."""
    aliases = aliases or {}

    try:
        sig = inspect.signature(method)

    except (TypeError, ValueError):
        return method(**values)

    params = sig.parameters

    if any(
        p.kind == inspect.Parameter.VAR_KEYWORD
        for p in params.values()
    ):
        return method(**values)

    kwargs = {}
    positional = []

    for name, param in params.items():
        if name in ("self", "cls"):
            continue

        source = name if name in values else None

        if source is None:
            for canonical, alternatives in aliases.items():
                if name in alternatives and canonical in values:
                    source = canonical
                    break

        if source is not None:
            if param.kind == inspect.Parameter.POSITIONAL_ONLY:
                positional.append(values[source])
            else:
                kwargs[name] = values[source]

        elif (
            param.default is inspect.Parameter.empty
            and param.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ):
            raise IntegrationError(
                f"Cannot bind required parameter '{name}' "
                f"for {method.__qualname__}"
            )

    return method(*positional, **kwargs)


def call_engine(
    instance: Any,
    method_names: tuple[str, ...],
    component: str,
    **values,
):
    method = resolve_method(
        instance, method_names, component
    )

    try:
        return invoke_by_signature(
            method,
            values,
            {
                "candles": ("klines", "ohlcv", "data"),
                "symbol": ("pair", "trading_pair"),
                "timeframe": ("interval", "tf"),
                "order_book": ("orderbook", "depth", "book"),
                "reference_price": (
                    "current_price",
                    "price",
                    "last_price",
                ),
            },
        )

    except Exception as exc:
        raise IntegrationError(
            f"{component} failed: {exc}"
        ) from exc


def require_result(value: Any, stage: str):
    if value is None:
        raise PipelineError(f"{stage} returned None")

    return value


def env_bool(value: Any, default=False) -> bool:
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


def explicit_bool(value: Any):
    return value if isinstance(value, bool) else None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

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
                "MAX_CANDIDATES must be at least 1"
            )

        if not 1 <= self.max_signals <= 3:
            raise StartupError(
                "MAX_SIGNALS must be between 1 and 3"
            )

        if (
            not math.isfinite(self.capital_usdt)
            or self.capital_usdt <= 0
        ):
            raise StartupError(
                "SCANNER_CAPITAL_USDT must be greater than zero"
            )

        if (
            not math.isfinite(self.risk_percent)
            or not 0 < self.risk_percent <= 1.0
        ):
            raise StartupError(
                "Risk percentage must be above 0 and at most 1%"
            )

        if (
            not math.isfinite(self.allocation_percent)
            or not 0 < self.allocation_percent <= 100
        ):
            raise StartupError(
                "Allocation percentage must be between 0 and 100"
            )


def load_runtime_config() -> RuntimeConfig:
    try:
        cfg = importlib.import_module("config")

    except Exception:
        cfg = None

    def value(names, default):
        for name in names:
            env = os.getenv(name)

            if env is not None:
                return env

        if cfg is not None:
            for name in names:
                found = getattr(cfg, name, None)

                if found is not None:
                    return found

        return default

    try:
        result = RuntimeConfig(
            max_candidates=int(
                value(("MAX_CANDIDATES",), 30)
            ),
            max_signals=int(
                value(
                    ("MAX_SIGNALS_PER_RUN", "MAX_SIGNALS"),
                    3,
                )
            ),
            capital_usdt=float(
                value(
                    ("SCANNER_CAPITAL_USDT", "CAPITAL_USDT"),
                    100.0,
                )
            ),
            risk_percent=float(
                value(
                    ("RISK_PERCENT", "MAX_RISK_PERCENT"),
                    1.0,
                )
            ),
            allocation_percent=float(
                value(
                    (
                        "ALLOCATION_PERCENT",
                        "MAX_ALLOCATION_PERCENT",
                    ),
                    50.0,
                )
            ),
        )

    except (TypeError, ValueError) as exc:
        raise StartupError(
            f"Invalid runtime configuration: {exc}"
        ) from exc

    result.validate()
    return result


# ---------------------------------------------------------------------------
# Engine initialization
# ---------------------------------------------------------------------------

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
        self.fundamental_provider = None
        self.entry_engine = None
        self.risk_manager = None
        self.scoring_engine = None
        self.signal_validator = None
        self.signal_ranker = None
        self.signal_tracker = None
        self.signal_tracker_adapter = None
        self.scanner = None

    def initialize(self):
        specs = (
            ("market_data", "market_data", ("MarketDataService",)),
            ("coin_selector", "coin_selector", ("CoinSelector",)),
            ("market_filter", "market_filter", ("MarketFilter",)),
            (
                "btc_regime",
                "btc_regime",
                ("BTCRegimeEngine", "BTCRegimeAnalyzer", "BTCRegime"),
            ),
            (
                "technical_engine",
                "technical_engine",
                ("TechnicalEngine", "TechnicalAnalyzer"),
            ),
            (
                "structure_engine",
                "structure_engine",
                ("StructureEngine", "StructureAnalyzer"),
            ),
            (
                "volume_engine",
                "volume_engine",
                ("VolumeEngine", "VolumeAnalyzer"),
            ),
            (
                "liquidity_engine",
                "liquidity_engine",
                ("LiquidityEngine", "LiquidityAnalyzer"),
            ),
            (
                "fundamental_engine",
                "fundamental_engine",
                ("FundamentalEngine", "FundamentalAnalyzer"),
            ),
            ("entry_engine", "entry_engine", ("EntryEngine",)),
            ("risk_manager", "risk_manager", ("RiskManager",)),
            ("scoring_engine", "scoring_engine", ("ScoringEngine",)),
            (
                "signal_validator",
                "signal_validator",
                ("SignalValidator",),
            ),
            (
                "signal_ranker",
                "signal_ranker",
                ("SignalRanker", "SignalRankingEngine"),
            ),
        )

        for attr, module, classes in specs:
            setattr(
                self,
                attr,
                instantiate(module, classes, attr),
            )

        try:
            self.fundamental_provider = instantiate(
                "fundamental_data_provider",
                ("FundamentalDataProvider",),
                "FundamentalDataProvider",
            )

        except StartupError as exc:
            logger.warning(
                "Fundamental data provider unavailable: %s",
                exc,
            )

        tracker_cls = load_class(
            "signal_tracker", ("SignalTracker",)
        )
        adapter_cls = load_class(
            "signal_tracker_adapter",
            ("SignalTrackerAdapter",),
        )

        try:
            self.signal_tracker = tracker_cls()
            self.signal_tracker_adapter = adapter_cls(
                self.signal_tracker
            )

        except Exception as exc:
            raise StartupError(
                f"Cannot initialize tracker integration: {exc}"
            ) from exc

        logger.info("Engine initialization completed")


# ---------------------------------------------------------------------------
# Pipeline handlers
# ---------------------------------------------------------------------------

class PipelineHandlers:
    LAYER_NAMES = (
        "btc_regime",
        "technical_structure",
        "volume_momentum",
        "liquidity_orderflow",
        "entry_quality",
        "risk_reward",
        "fundamental",
    )

    def __init__(
        self,
        engines: EngineContainer,
        config: RuntimeConfig,
    ):
        self.e = engines
        self.config = config
        self.ranked_candidate_map: dict[str, dict] = {}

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

    def fetch_market(self, context: dict) -> dict:
        rows = require_result(
            self.e.market_data.get_all_market_tickers(),
            "fetch_market",
        )

        snapshots = [
            x for x in as_list(rows)
            if is_spot_usdt_symbol(symbol_of(x))
        ]

        if not snapshots:
            raise PipelineError(
                "No eligible Binance Spot USDT market snapshots"
            )

        return {
            "market_data": snapshots,
            "market_snapshot_count": len(snapshots),
        }

    def select_coins(self, context: dict) -> dict:
        result = require_result(
            self.e.coin_selector.select_from_snapshots(
                context["market_data"],
                max_candidates=self.config.max_candidates,
            ),
            "select_coins",
        )

        candidates = as_list(
            get_value(result, "candidates", default=[])
        )

        candidates = [
            x for x in candidates
            if is_spot_usdt_symbol(symbol_of(x))
        ]

        return {
            "selection_result": result,
            "selected_candidates": candidates,
        }

    def filter_market(self, context: dict) -> dict:
        by_symbol = {
            symbol_of(x): x
            for x in context["market_data"]
            if symbol_of(x)
        }

        result = require_result(
            self.e.market_filter.filter_candidates(
                context.get("selected_candidates", []),
                snapshots_by_symbol=by_symbol,
            ),
            "filter_market",
        )

        accepted = as_list(
            get_value(result, "accepted", default=[])
        )

        accepted = [
            x for x in accepted
            if is_spot_usdt_symbol(symbol_of(x))
        ]

        return {
            "market_filter_result": result,
            "filtered_candidates": accepted,
            "snapshots_by_symbol": by_symbol,
        }

    def analyze_btc(self, context: dict) -> dict:
        candles = {}

        for tf in self.config.btc_timeframes:
            data = self.e.market_data.get_klines(
                "BTCUSDT",
                tf,
                limit=300,
                closed_only=True,
            )

            if not data:
                raise PipelineError(
                    f"BTC {tf} closed candles unavailable"
                )

            candles[tf] = data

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
            candles=candles,
            candles_by_timeframe=candles,
            symbol="BTCUSDT",
            timeframes=candles,
        )

        result = require_result(result, "analyze_btc")

        permission = explicit_bool(
            get_value(
                result,
                "allow_new_longs",
                "buy_allowed",
                "allow_long",
                "long_allowed",
            )
        )

        if permission is None:
            raise PipelineError(
                "BTC regime BUY permission is missing or not a boolean"
            )

        return {
            "btc_regime": result,
            "btc_candles": candles,
            "btc_permission": permission,
        }

    def _get_order_book(self, symbol: str):
        method = resolve_method(
            self.e.market_data,
            (
                "get_order_book",
                "get_orderbook",
                "get_depth",
                "get_order_book_snapshot",
            ),
            "MarketData order book",
        )

        return invoke_by_signature(
            method,
            {
                "symbol": symbol,
                "limit": 100,
                "depth": 100,
            },
        )

    def _analyze_timeframe(
        self,
        engine,
        component: str,
        symbol: str,
        candles_by_tf: dict,
        timeframe: str,
        **extra,
    ):
        candles = candles_by_tf.get(timeframe)

        if not candles:
            raise PipelineError(
                f"{symbol} {timeframe} candles unavailable for {component}"
            )

        return call_engine(
            engine,
            (
                "analyze",
                "evaluate",
                "analyze_symbol",
                "analyze_structure",
                "analyze_volume",
            ),
            component,
            candles=candles,
            symbol=symbol,
            timeframe=timeframe,
            **extra,
        )

    def _get_fundamental_data(self, symbol: str):
        provider = self.e.fundamental_provider

        if provider is None:
            return None

        method = None

        for name in (
            "get_fundamental_data",
            "fetch_fundamentals",
            "get_data",
            "fetch",
            "analyze",
        ):
            candidate = getattr(provider, name, None)

            if callable(candidate):
                method = candidate
                break

        if method is None:
            logger.warning(
                "Fundamental provider has no recognized data method"
            )
            return None

        try:
            return invoke_by_signature(
                method,
                {
                    "symbol": symbol,
                    "now": datetime.now(timezone.utc),
                },
            )

        except Exception as exc:
            logger.warning(
                "%s fundamental data unavailable: %s",
                symbol,
                exc,
            )
            return None

    def _fundamental_score(self, symbol: str, raw_data: Any):
        """Only pass provider data in the engine's six-category schema."""
        if not isinstance(raw_data, dict):
            return None

        categories = (
            "tokenomics",
            "security",
            "adoption",
            "development",
            "decentralization",
            "valuation",
        )

        if not all(
            isinstance(raw_data.get(key), dict)
            for key in categories
        ):
            return None

        for category in categories:
            for metric in raw_data[category].values():
                if not isinstance(metric, dict):
                    return None

                score = finite_float(metric.get("score"))

                if (
                    score is None
                    or not metric.get("source")
                    or not metric.get("timestamp")
                ):
                    return None

        try:
            return self.e.fundamental_engine.analyze(
                raw_data,
                now=datetime.now(timezone.utc),
            )

        except Exception as exc:
            logger.warning(
                "%s fundamental scoring failed: %s",
                symbol,
                exc,
            )
            return None

    def analyze_candidates(self, context: dict) -> dict:
        results = []
        snapshots = context.get("snapshots_by_symbol", {})

        for candidate in context.get("filtered_candidates", []):
            symbol = symbol_of(candidate)

            if not is_spot_usdt_symbol(symbol):
                continue

            market = snapshots.get(symbol)

            if market is None:
                continue

            candles = {}

            try:
                for tf in self.config.scan_timeframes:
                    candles[tf] = self.e.market_data.get_klines(
                        symbol,
                        tf,
                        limit=300,
                        closed_only=True,
                    )

                if not candles.get("15m"):
                    logger.info(
                        "%s skipped: 15m candles unavailable",
                        symbol,
                    )
                    continue

                technical = self._analyze_timeframe(
                    self.e.technical_engine,
                    "Technical Engine",
                    symbol,
                    candles,
                    "15m",
                )

                structure = self._analyze_timeframe(
                    self.e.structure_engine,
                    "Structure Engine",
                    symbol,
                    candles,
                    "15m",
                )

                volume = self._analyze_timeframe(
                    self.e.volume_engine,
                    "Volume Engine",
                    symbol,
                    candles,
                    "15m",
                )

                price = finite_float(
                    get_value(market, "last_price", "price")
                )

                if price is None or price <= 0:
                    continue

                order_book = self._get_order_book(symbol)

                liquidity = call_engine(
                    self.e.liquidity_engine,
                    (
                        "analyze",
                        "evaluate",
                        "analyze_liquidity",
                    ),
                    "Liquidity Engine",
                    order_book=order_book,
                    reference_price=price,
                    symbol=symbol,
                )

                fundamental_raw = self._get_fundamental_data(
                    symbol
                )

                fundamental = self._fundamental_score(
                    symbol,
                    fundamental_raw,
                )

                if fundamental is None:
                    logger.info(
                        "%s skipped: no verified six-category "
                        "fundamental scores",
                        symbol,
                    )
                    continue

                results.append({
                    "symbol": symbol,
                    "candidate": candidate,
                    "market": market,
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
                    "fundamental": fundamental,
                })

            except Exception as exc:
                logger.warning(
                    "%s skipped during analysis: %s",
                    symbol,
                    exc,
                )

        return {"analysis_results": results}

    # -----------------------------------------------------------------------
    # Stage 5: Build entries
    # -----------------------------------------------------------------------

    def build_entries(self, context: dict) -> dict:
        built = []

        for item in context.get("analysis_results", []):
            symbol = item["symbol"]
            candles_15m = item["candles"].get("15m", [])
            market = normalize_market_snapshot(item["market"])
            price = finite_float(market.get("last_price"))

            if not candles_15m or price is None or price <= 0:
                continue

            entry = call_engine(
                self.e.entry_engine,
                ("analyze", "evaluate"),
                "Entry Engine",
                candles=candles_15m,
                symbol=symbol,
                current_price=price,
                timeframe="15m",
                technical=item["technical"],
                structure=item["structure"],
            )

            if get_value(entry, "valid", default=False) is not True:
                continue

            layer_scores = {
                "btc_regime": get_value(
                    context.get("btc_regime"),
                    "score",
                    "btc_regime_score",
                ),
                "technical_structure": get_value(
                    item["technical"],
                    "score",
                    "technical_score",
                ),
                "volume_momentum": get_value(
                    item["volume"],
                    "score",
                    "volume_score",
                ),
                "liquidity_orderflow": get_value(
                    item["liquidity"],
                    "score",
                    "liquidity_score",
                ),
                "entry_quality": get_value(
                    entry,
                    "entry_quality_score",
                    "score",
                ),
                "risk_reward": None,
                "fundamental": get_value(
                    item["fundamental"],
                    "score",
                    "fundamental_score",
                ),
            }

            built.append({
                **item,
                "btc_regime": context.get("btc_regime"),
                "market_normalized": market,
                "entry_plan": entry,
                "layer_scores": layer_scores,
            })

        return {
            "entry_plans": built,
            "scored_candidates": built,
        }

    # -----------------------------------------------------------------------
    # Stage 6: Calculate risk and complete scoring inputs
    # -----------------------------------------------------------------------

    def calculate_risk(self, context: dict) -> dict:
        output = []

        for item in context.get("scored_candidates", []):
            symbol = item["symbol"]

            risk = self.e.risk_manager.calculate(
                item["candidate"],
                item["entry_plan"],
                self.config.capital_usdt,
                self.config.risk_percent,
                self.config.allocation_percent,
            )

            if (
                get_value(risk, "valid", default=False) is not True
                or get_value(risk, "approved", default=False) is not True
            ):
                continue

            layers = dict(item["layer_scores"])

            rr = finite_float(
                get_value(risk, "net_rr_t2", "net_rr")
            )

            if rr is None or rr <= 0:
                continue

            # Preserve the existing RR normalization rule.
            layers["risk_reward"] = min(
                100.0,
                max(0.0, rr / 3.0 * 100.0),
            )

            normalized = {
                key: finite_float(value)
                for key, value in layers.items()
            }

            if (
                set(normalized) != set(self.LAYER_NAMES)
                or any(
                    value is None or not 0 <= value <= 100
                    for value in normalized.values()
                )
            ):
                logger.info(
                    "%s skipped: one or more of seven verified "
                    "scoring layers are missing/invalid",
                    symbol,
                )
                continue

            gates = {
                "data_valid": True,
                "spot_pair_valid": is_spot_usdt_symbol(symbol),
                "entry_valid": True,
                "risk_valid": True,
                "liquidity_valid": get_value(
                    item["liquidity"],
                    "valid",
                    "approved",
                    default=False,
                ) is True,
                "btc_permission": (
                    context.get("btc_permission") is True
                ),
            }

            scoring = self.e.scoring_engine.analyze(
                normalized,
                gates=gates,
            )

            output.append({
                **item,
                "risk_result": risk,
                "layer_scores": normalized,
                "scoring": require_result(
                    scoring,
                    f"{symbol} scoring",
                ),
            })

        return {
            "risk_results": output,
            "risk_scored_candidates": output,
        }

    # -----------------------------------------------------------------------
    # Stage 7: Validate signals
    # -----------------------------------------------------------------------

    def validate_signals(self, context: dict) -> dict:
        validated = []
        tracker = self.e.signal_tracker

        duplicate_method = resolve_method(
            tracker,
            (
                "is_duplicate",
                "check_duplicate",
                "has_active_signal",
            ),
            "SignalTracker duplicate check",
        )

        for item in context.get("risk_scored_candidates", []):
            symbol = item["symbol"]

            duplicate = invoke_by_signature(
                duplicate_method,
                {"symbol": symbol},
            )

            if duplicate is not False:
                logger.info(
                    "%s skipped: duplicate check not explicitly False",
                    symbol,
                )
                continue

            validation = self.e.signal_validator.validate(
                item["candidate"],
                market=item["market_normalized"],
                btc_regime=context["btc_regime"],
                scoring=item["scoring"],
                entry_plan=item["entry_plan"],
                risk_result=item["risk_result"],
                liquidity=normalize_liquidity(item["liquidity"]),
                technical=item["technical"],
                structure=item["structure"],
                volume=item["volume"],
                duplicate_check=False,
            )

            if get_value(
                validation,
                "valid",
                "approved",
                default=False,
            ) is True:
                validated.append({
                    **item,
                    "validation": validation,
                })

        return {"validated_signals": validated}

    # -----------------------------------------------------------------------
    # Stage 9: Rank signals
    # -----------------------------------------------------------------------

    def rank_signals(self, context: dict) -> dict:
        validated = context.get("validated_signals", [])
        self.ranked_candidate_map = {}

        if not validated:
            return {
                "ranked_signals": [],
                "signal_count": 0,
            }

        result = self.e.signal_ranker.rank(
            validated,
            max_signals=self.config.max_signals,
        )

        ranked = as_list(
            get_value(
                result,
                "ranked_signals",
                "signals",
                "results",
                default=result,
            )
        )

        safe = [
            x for x in ranked
            if is_approved_buy_signal(x)
        ][:self.config.max_signals]

        by_symbol = {
            x["symbol"]: x
            for x in validated
        }

        for signal in safe:
            original = by_symbol.get(symbol_of(signal))

            if original is not None:
                self.ranked_candidate_map[
                    symbol_of(signal)
                ] = original

        return {
            "ranked_signals": safe,
            "signal_count": len(safe),
        }


# ---------------------------------------------------------------------------
# Tracker model construction
# ---------------------------------------------------------------------------

def create_trading_signal(
    ranked_signal: Any,
    original: dict,
):
    models = import_module("models")

    required = (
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
        name for name in required
        if not hasattr(models, name)
    ]

    if missing:
        raise IntegrationError(
            "models.py missing: " + ", ".join(missing)
        )

    symbol = symbol_of(ranked_signal)

    if (
        not is_spot_usdt_symbol(symbol)
        or not is_approved_buy_signal(ranked_signal)
    ):
        raise IntegrationError(
            "Tracker rejected non-approved Spot BUY signal"
        )

    entry_plan = original["entry_plan"]
    risk = original["risk_result"]

    def level(name):
        return finite_float(
            get_value(
                risk,
                name,
                default=get_value(entry_plan, name),
            )
        )

    entry = level("entry_price")
    stop = level("stop_loss")
    t1 = level("target_1")
    t2 = level("target_2")
    t3 = level("target_3")

    if (
        any(
            value is None or value <= 0
            for value in (entry, stop, t1, t2, t3)
        )
        or not stop < entry < t1 <= t2 <= t3
    ):
        raise IntegrationError(
            f"{symbol}: invalid or incomplete trade levels"
        )

    risk_pct = finite_float(
        get_value(
            risk,
            "actual_risk_percent",
            default=get_value(entry_plan, "risk_percent"),
        )
    )

    if risk_pct is None or risk_pct <= 0:
        raise IntegrationError(
            f"{symbol}: invalid risk percentage"
        )

    levels = models.TradeLevels(
        entry_price=entry,
        stop_loss=stop,
        target_1=t1,
        target_2=t2,
        target_3=t3,
        risk_percent=risk_pct,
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

    scoring = original.get("scoring")
    weighted = get_value(
        scoring, "weighted_scores", default=None
    )
    weights = get_value(
        scoring, "layer_weights", default=None
    )

    if (
        not isinstance(weighted, dict)
        or not isinstance(weights, dict)
    ):
        raise IntegrationError(
            f"{symbol}: ScoringEngine weighted scores/weights are missing"
        )

    layer_mapping = {
        "btc_market_regime": "btc_regime",
        "technical_structure": "technical_structure",
        "volume_momentum": "volume_momentum",
        "liquidity_order_flow": "liquidity_orderflow",
        "entry_quality": "entry_quality",
        "risk_reward": "risk_reward",
        "fundamental_onchain": "fundamental",
    }

    score_fields = {}
    layer_objects = []

    for model_name, engine_name in layer_mapping.items():
        contribution = finite_float(
            weighted.get(engine_name)
        )
        weight = finite_float(
            weights.get(engine_name)
        )

        if (
            contribution is None
            or weight is None
            or weight <= 0
            or not 0 <= contribution <= weight
        ):
            raise IntegrationError(
                f"{symbol}: invalid weighted scoring value "
                f"for {engine_name}"
            )

        score_fields[model_name] = contribution

        layer_objects.append(
            models.LayerScore(
                name=model_name,
                weight=weight,
                score=contribution,
                reasons=[],
            )
        )

    score = models.SignalScore(
        **score_fields,
        layers=layer_objects,
    )

    timeframe = str(
        get_value(entry_plan, "timeframe", default="15m")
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
            f"Unsupported strategy enum: {strategy_name}"
        )

    classification = enum_value(
        get_value(
            ranked_signal,
            "classification",
            "signal_type",
        )
    )

    signal_type = (
        models.SignalType.EXCELLENT_BUY
        if classification in (
            "EXCELLENT BUY",
            "EXCELLENT_BUY",
        )
        else models.SignalType.STRONG_BUY
    )

    regime_name = enum_value(
        get_value(
            original.get("btc_regime"),
            "regime",
            "market_regime",
            default="UNKNOWN",
        )
    )

    regime = getattr(
        models.MarketRegime,
        regime_name,
        getattr(
            models.MarketRegime,
            "UNKNOWN",
            None,
        ),
    )

    now = datetime.now(timezone.utc)

    return models.TradingSignal(
        signal_id=str(uuid.uuid4()),
        symbol=symbol,
        strategy=strategy,
        signal_type=signal_type,
        score=score,
        trade_levels=levels,
        timeframe=timeframe,
        status=models.SignalStatus.PENDING,
        market_regime=regime,
        created_at=now,
        expires_at=calculate_signal_expiry(now),
        reasons=as_list(
            get_value(ranked_signal, "reasons", default=[])
        ),
        warnings=[],
    )


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

def create_scanner(handlers: PipelineHandlers):
    cls = load_class("scanner", ("Scanner",))

    try:
        scanner = cls(
            stage_handlers=handlers.handlers,
            max_signals=handlers.config.max_signals,
        )

    except Exception as exc:
        raise IntegrationError(
            f"Scanner initialization failed: {exc}"
        ) from exc

    if not callable(getattr(scanner, "scan_once", None)):
        raise IntegrationError(
            "Scanner must expose scan_once()"
        )

    return scanner


class V4Application:
    def __init__(self):
        self.config = load_runtime_config()
        self.engines = EngineContainer()
        self.handlers = None

    def initialize(self):
        logger.info(
            "%s starting | version %s",
            SYSTEM_NAME,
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
            "Scanner initialized | max signals %d",
            self.config.max_signals,
        )

        logger.info(
            "Capital %.2f USDT | risk %.2f%% | allocation %.2f%%",
            self.config.capital_usdt,
            self.config.risk_percent,
            self.config.allocation_percent,
        )

    def telegram_is_enabled(self) -> bool:
        env = os.getenv("TELEGRAM_ENABLED")

        if env is not None:
            return env_bool(env)

        try:
            return env_bool(
                getattr(
                    importlib.import_module("config"),
                    "TELEGRAM_ENABLED",
                    True,
                ),
                True,
            )

        except Exception:
            return True

    def send_telegram_notifications(
        self,
        signals: list,
    ) -> int:
        if not signals or not self.telegram_is_enabled():
            return 0

        safe = [
            x for x in signals
            if is_approved_buy_signal(x)
        ]

        if not safe:
            return 0

        try:
            module = import_module("telegram_bot")
            sender = getattr(
                module,
                "send_signals",
                None,
            )

            if not callable(sender):
                logger.error(
                    "telegram_bot.send_signals() unavailable"
                )
                return 0

            result = sender(safe)

            if isinstance(result, bool):
                return int(result)

            if isinstance(result, int):
                return max(0, result)

            logger.warning(
                "Telegram returned unrecognized result: %s",
                type(result).__name__,
            )
            return 0

        except Exception:
            logger.exception(
                "Telegram failed; scanner run remains complete"
            )
            return 0

    @staticmethod
    def _registration_succeeded(result: Any) -> bool:
        if result is True:
            return True

        if isinstance(result, dict):
            return (
                result.get("success") is True
                or result.get("registered") is True
            )

        return get_value(
            result,
            "success",
            "registered",
            default=False,
        ) is True

    def register_tracker_signals(
        self,
        ranked_signals: list,
    ) -> int:
        adapter = self.engines.signal_tracker_adapter

        register = (
            getattr(adapter, "register_signal", None)
            if adapter is not None
            else None
        )

        if not callable(register):
            logger.error(
                "SignalTrackerAdapter.register_signal() unavailable"
            )
            return 0

        count = 0

        for signal in ranked_signals:
            symbol = symbol_of(signal)

            original = (
                self.handlers.ranked_candidate_map.get(symbol)
            )

            if original is None:
                logger.warning(
                    "%s: original validated candidate missing; "
                    "registration skipped",
                    symbol,
                )
                continue

            try:
                trading_signal = create_trading_signal(
                    signal,
                    original,
                )

                result = register(trading_signal)

                if self._registration_succeeded(result):
                    count += 1
                    logger.info(
                        "%s registered in tracker",
                        symbol,
                    )

                else:
                    logger.warning(
                        "%s tracker registration not confirmed: %r",
                        symbol,
                        result,
                    )

            except Exception:
                logger.exception(
                    "%s tracker registration failed",
                    symbol,
                )

        logger.info(
            "Tracker registration confirmed: %d/%d",
            count,
            len(ranked_signals),
        )

        return count

    def run(self):
        if self.engines.scanner is None:
            raise StartupError(
                "Scanner is not initialized"
            )

        result = self.engines.scanner.scan_once()

        if result is None:
            logger.error(
                "Scanner returned no result object"
            )
            return None

        if get_value(
            result,
            "success",
            default=False,
        ) is not True:
            logger.error(
                "Scanner unsuccessful | status=%s",
                get_value(
                    result,
                    "status",
                    default="UNKNOWN",
                ),
            )
            return result

        signals = as_list(
            get_value(
                result,
                "final_signals",
                default=[],
            )
        )

        safe = [
            x for x in signals
            if is_approved_buy_signal(x)
        ][:self.config.max_signals]

        logger.info(
            "Scan completed | approved Spot BUY signals=%d",
            len(safe),
        )

        if safe:
            self.register_tracker_signals(safe)
            self.send_telegram_notifications(safe)

        return result

    def close(self):
        close = (
            getattr(
                self.engines.market_data,
                "close",
                None,
            )
            if self.engines.market_data
            else None
        )

        if callable(close):
            try:
                close()

            except Exception:
                logger.exception(
                    "Market data shutdown failed"
                )


def main() -> int:
    app = V4Application()

    try:
        app.initialize()
        app.run()
        return 0

    except Exception as exc:
        logger.error(
            "V4 execution stopped safely: %s",
            exc,
        )
        logger.debug(traceback.format_exc())
        return 1

    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
