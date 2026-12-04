"""
File: main.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.1.0 (Final Live Integration)
Python: 3.11+

Purpose:
- Application startup & preflight validation
- Core module import validation
- Live execution of the scanner pipeline
- Safe handoff to Telegram notifications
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
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

# ============================================================
# PROJECT INFORMATION & CONSTANTS
# ============================================================

PROJECT_NAME = "Binance Spot Smart Signal Scanner V4"
PROJECT_VERSION = "4.1.0"
LOGGER_NAME = "v4.main"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

CORE_MODULES = (
    "config", "logger", "models", "utils", "binance_client",
    "market_data", "orderbook_engine", "data_validator",
    "coin_selector", "market_filter", "btc_regime",
    "technical_engine", "structure_engine", "volume_engine",
    "liquidity_engine", "fundamental_engine", "scoring_engine",
    "entry_engine", "risk_manager", "signal_validator",
    "signal_ranker", "scanner", "telegram_bot",
    "message_formatter", "signal_tracker", "signal_analytics",
    "backtest_engine", "performance_metrics",
)

REQUIRED_ENVIRONMENT = (
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
)

# ============================================================
# LOGGING & EXCEPTIONS
# ============================================================

class StartupError(RuntimeError):
    """Raised when the application cannot start safely."""

class IntegrationError(RuntimeError):
    pass

class PipelineError(RuntimeError):
    pass

def setup_logging() -> logging.Logger:
    try:
        logger_module = importlib.import_module("logger")
        setup_function = getattr(logger_module, "setup_logger", None)
        if callable(setup_function):
            result = setup_function(LOGGER_NAME)
            if isinstance(result, logging.Logger):
                return result
        get_function = getattr(logger_module, "get_logger", None)
        if callable(get_function):
            result = get_function(LOGGER_NAME)
            if isinstance(result, logging.Logger):
                return result
    except Exception:
        pass

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    return logging.getLogger(LOGGER_NAME)

logger = setup_logging()

# ============================================================
# HELPER FUNCTIONS
# ============================================================

def get_value(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, dict):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None) if obj is not None else None
        if value is not None:
            return value
    return default

def as_list(value: Any) -> list:
    if value is None: return []
    if isinstance(value, list): return value
    if isinstance(value, (tuple, set)): return list(value)
    return [value]

def symbol_of(obj: Any) -> str:
    return str(get_value(obj, "symbol", default="") or "").upper().strip()

def is_spot_usdt_symbol(symbol: str) -> bool:
    symbol = str(symbol or "").upper().strip()
    if not symbol.endswith("USDT") or len(symbol) <= 4:
        return False
    return not symbol.endswith(("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT"))

def enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "").upper().strip()

def is_approved_buy_signal(signal: Any) -> bool:
    symbol = symbol_of(signal)
    if not is_spot_usdt_symbol(symbol): return False
    side_value = get_value(signal, "side", "direction", default=None)
    side = enum_value(side_value)
    if side_value is not None and side not in ("BUY", "LONG"): return False
    classification = enum_value(get_value(signal, "classification", "signal_type", default=""))
    return classification in ("STRONG BUY", "EXCELLENT BUY", "STRONG_BUY", "EXCELLENT_BUY")

def finite_float(value: Any, default=None):
    try:
        number = float(value)
        return number if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default

def to_timestamp(value: Any):
    if value is None: return None
    if isinstance(value, datetime):
        if value.tzinfo is None: value = value.replace(tzinfo=timezone.utc)
        return value.timestamp()
    if isinstance(value, (int, float)):
        number = finite_float(value)
        if number is None: return None
        return number / 1000.0 if number > 100_000_000_000 else number
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None: parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            return None
    return None

def object_to_dict(obj: Any) -> dict:
    if isinstance(obj, dict): return dict(obj)
    if obj is None: return {}
    try:
        models = importlib.import_module("models")
        converter = getattr(models, "to_plain_dict", None)
        if callable(converter):
            converted = converter(obj)
            if isinstance(converted, dict): return dict(converted)
    except Exception:
        pass
    if hasattr(obj, "__dict__"): return dict(vars(obj))
    return {}

def normalize_market_snapshot(snapshot: Any) -> dict:
    data = object_to_dict(snapshot)
    timestamp = to_timestamp(get_value(snapshot, "timestamp", "captured_at", "updated_at", "time"))
    last = finite_float(get_value(snapshot, "last_price", "price"))
    bid = finite_float(get_value(snapshot, "bid_price", "bid"))
    ask = finite_float(get_value(snapshot, "ask_price", "ask"))
    spread = finite_float(get_value(snapshot, "spread_percent"))
    if spread is None and bid is not None and ask is not None and bid > 0 and ask >= bid:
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
    data["timestamp"] = to_timestamp(get_value(value, "timestamp", "captured_at", "updated_at", "time"))
    return data

def import_module(name: str):
    try:
        return importlib.import_module(name)
    except Exception as exc:
        raise StartupError(f"Cannot import module '{name}': {exc}") from exc

def load_class(module_name: str, names: tuple):
    module = import_module(module_name)
    for name in names:
        cls = getattr(module, name, None)
        if inspect.isclass(cls): return cls
    raise StartupError(f"No supported class in {module_name}; expected {', '.join(names)}")

def instantiate(module_name: str, class_names: tuple, component: str, *args):
    cls = load_class(module_name, class_names)
    try:
        return cls(*args)
    except Exception as exc:
        raise StartupError(f"Cannot initialize {component}: {exc}") from exc

def resolve_method(instance: Any, names: tuple, component: str) -> Callable:
    for name in names:
        method = getattr(instance, name, None)
        if callable(method): return method
    raise IntegrationError(f"{component}: no compatible method; expected {', '.join(names)}")

def invoke_by_signature(method: Callable, values: dict, aliases: dict | None = None):
    aliases = aliases or {}
    try:
        sig = inspect.signature(method)
    except (TypeError, ValueError):
        return method(**values)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return method(**values)
    kwargs = {}
    positional = []
    for name, param in params.items():
        if name in ("self", "cls"): continue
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
        elif (param.default is inspect.Parameter.empty and param.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)):
            raise IntegrationError(f"Cannot bind required parameter '{name}' for {method.__qualname__}")
    return method(*positional, **kwargs)

def call_engine(instance: Any, method_names: tuple, component: str, **values):
    method = resolve_method(instance, method_names, component)
    try:
        return invoke_by_signature(
            method, values,
            {
                "candles": ("klines", "ohlcv", "data"),
                "symbol": ("pair", "trading_pair"),
                "timeframe": ("interval", "tf"),
                "order_book": ("orderbook", "depth", "book"),
                "reference_price": ("current_price", "price", "last_price"),
            },
        )
    except Exception as exc:
        raise IntegrationError(f"{component} failed: {exc}") from exc

def require_result(value: Any, stage: str):
    if value is None: raise PipelineError(f"{stage} returned None")
    return value

def env_bool(value: Any, default=False) -> bool:
    if value is None: return default
    if isinstance(value, bool): return value
    return str(value).strip().lower() in ("1", "true", "yes", "on", "enabled")

def explicit_bool(value: Any):
    return value if isinstance(value, bool) else None

# ============================================================
# PREFLIGHT VALIDATION (Moved from old main.py)
# ============================================================

def import_core_modules(log: logging.Logger) -> dict[str, Any]:
    imported = {}
    failures = []
    for module_name in CORE_MODULES:
        try:
            imported[module_name] = importlib.import_module(module_name)
            log.info("Module loaded: %s", module_name)
        except Exception as exc:
            failures.append(f"{module_name}: {type(exc).__name__}: {exc}")
            log.exception("Module import failed: %s", module_name)
    if failures:
        raise StartupError("Core module import validation failed:\n" + "\n".join(failures))
    return imported

def validate_environment(log: logging.Logger) -> None:
    telegram_enabled = os.getenv("TELEGRAM_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
    if not telegram_enabled:
        log.info("Telegram delivery is disabled via ENV.")
        return
    missing = [name for name in REQUIRED_ENVIRONMENT if not os.getenv(name)]
    if missing:
        raise StartupError("Missing required Telegram environment variables: " + ", ".join(missing))
    log.info("Telegram environment validation completed.")

# ============================================================
# ENGINE CONTAINER
# ============================================================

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
            ("btc_regime", "btc_regime", ("BTCRegimeEngine", "BTCRegimeAnalyzer", "BTCRegime")),
            ("technical_engine", "technical_engine", ("TechnicalEngine", "TechnicalAnalyzer")),
            ("structure_engine", "structure_engine", ("StructureEngine", "StructureAnalyzer")),
            ("volume_engine", "volume_engine", ("VolumeEngine", "VolumeAnalyzer")),
            ("liquidity_engine", "liquidity_engine", ("LiquidityEngine", "LiquidityAnalyzer")),
            ("fundamental_engine", "fundamental_engine", ("FundamentalEngine", "FundamentalAnalyzer")),
            ("entry_engine", "entry_engine", ("EntryEngine",)),
            ("risk_manager", "risk_manager", ("RiskManager",)),
            ("scoring_engine", "scoring_engine", ("ScoringEngine",)),
            ("signal_validator", "signal_validator", ("SignalValidator",)),
            ("signal_ranker", "signal_ranker", ("SignalRanker", "SignalRankingEngine")),
        )
        for attr, module, classes in specs:
            setattr(self, attr, instantiate(module, classes, attr))
            logger.info("Engine ready: %s", attr)

        try:
            self.fundamental_provider = instantiate("fundamental_data_provider", ("FundamentalDataProvider",), "FundamentalDataProvider")
        except StartupError as exc:
            logger.warning("Fundamental provider unavailable: %s", exc)

        tracker_cls = load_class("signal_tracker", ("SignalTracker",))
        adapter_cls = load_class("signal_tracker_adapter", ("SignalTrackerAdapter",))
        try:
            self.signal_tracker = tracker_cls()
            self.signal_tracker_adapter = adapter_cls(self.signal_tracker)
        except Exception as exc:
            raise StartupError(f"Cannot initialize tracker integration: {exc}") from exc
        logger.info("Engine initialization completed")

# ============================================================
# PIPELINE HANDLERS
# ============================================================

class PipelineHandlers:
    BASE_LAYERS = ("btc_regime", "technical_structure", "volume_momentum", "liquidity_orderflow", "entry_quality", "risk_reward")
    FULL_LAYERS = BASE_LAYERS + ("fundamental",)

    def __init__(self, engines: EngineContainer, config: dict):
        self.e = engines
        self.config = config
        self.ranked_candidate_map = {}
        self.required_layers = self.FULL_LAYERS if self.config.get("fundamental_required") else self.BASE_LAYERS
        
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
        rows = require_result(self.e.market_data.get_all_market_tickers(), "fetch_market")
        snapshots = [x for x in as_list(rows) if is_spot_usdt_symbol(symbol_of(x))]
        if not snapshots: raise PipelineError("No eligible Binance Spot USDT market snapshots")
        return {"market_data": snapshots, "market_snapshot_count": len(snapshots)}

    def select_coins(self, context: dict) -> dict:
        result = require_result(self.e.coin_selector.select_from_snapshots(context["market_data"], max_candidates=self.config.get("max_candidates", 30)), "select_coins")
        candidates = as_list(get_value(result, "candidates", default=[]))
        return {"selection_result": result, "selected_candidates": [x for x in candidates if is_spot_usdt_symbol(symbol_of(x))]}

    def filter_market(self, context: dict) -> dict:
        by_symbol = {symbol_of(x): x for x in context["market_data"] if symbol_of(x)}
        result = require_result(self.e.market_filter.filter_candidates(context.get("selected_candidates", []), snapshots_by_symbol=by_symbol), "filter_market")
        accepted = as_list(get_value(result, "accepted", default=[]))
        return {"market_filter_result": result, "filtered_candidates": [x for x in accepted if is_spot_usdt_symbol(symbol_of(x))], "snapshots_by_symbol": by_symbol}

    def analyze_btc(self, context: dict) -> dict:
        candles = {}
        for tf in self.config.get("btc_timeframes", ["15m", "1h", "4h"]):
            data = self.e.market_data.get_klines("BTCUSDT", tf, limit=300, closed_only=True)
            if not data: raise PipelineError(f"BTC {tf} closed candles unavailable")
            candles[tf] = data

        result = call_engine(self.e.btc_regime, ("analyze", "analyze_market", "detect_regime", "evaluate", "get_regime"), "BTC Regime Engine", candles=candles, candles_by_timeframe=candles, symbol="BTCUSDT")
        result = require_result(result, "analyze_btc")
        permission = explicit_bool(get_value(result, "allow_new_longs", "buy_allowed", "allow_long", "long_allowed"))
        if permission is None: raise PipelineError("BTC regime BUY permission missing or non-boolean")
        return {"btc_regime": result, "btc_candles": candles, "btc_permission": permission}

    def _get_order_book(self, symbol: str):
        method = resolve_method(self.e.market_data, ("get_order_book", "get_orderbook", "get_depth", "get_order_book_snapshot"), "MarketData order book")
        return invoke_by_signature(method, {"symbol": symbol, "limit": 100, "depth": 100})

    def _analyze_timeframe(self, engine, component, symbol, candles_by_tf, timeframe, **extra):
        candles = candles_by_tf.get(timeframe)
        if not candles: raise PipelineError(f"{symbol} {timeframe} candles unavailable for {component}")
        return call_engine(engine, ("analyze", "evaluate", "analyze_symbol", "analyze_structure", "analyze_volume"), component, candles=candles, symbol=symbol, timeframe=timeframe, **extra)

    def _get_fundamental_data(self, symbol: str):
        provider = self.e.fundamental_provider
        if provider is None: return None
        for name in ("get_fundamental_data", "fetch_fundamentals", "get_data", "fetch", "analyze"):
            candidate = getattr(provider, name, None)
            if callable(candidate):
                try: return invoke_by_signature(candidate, {"symbol": symbol, "now": datetime.now(timezone.utc)})
                except Exception: return None
        return None

    def _fundamental_score(self, symbol: str, raw_data: Any):
        if not isinstance(raw_data, dict): return None
        categories = ("tokenomics", "security", "adoption", "development", "decentralization", "valuation")
        if not all(isinstance(raw_data.get(k), dict) for k in categories): return None
        for category in categories:
            for metric in raw_data[category].values():
                if not isinstance(metric, dict): return None
                score = finite_float(metric.get("score"))
                if score is None or not metric.get("source") or not metric.get("timestamp"): return None
        try: return self.e.fundamental_engine.analyze(raw_data, now=datetime.now(timezone.utc))
        except Exception: return None

    def analyze_candidates(self, context: dict) -> dict:
        results = []
        snapshots = context.get("snapshots_by_symbol", {})
        for candidate in context.get("filtered_candidates", []):
            symbol = symbol_of(candidate)
            if not is_spot_usdt_symbol(symbol): continue
            market = snapshots.get(symbol)
            if market is None: continue
            
            candles = {}
            try:
                for tf in self.config.get("scan_timeframes", ["5m", "15m", "30m", "1h"]):
                    candles[tf] = self.e.market_data.get_klines(symbol, tf, limit=300, closed_only=True)
                if not candles.get("15m"): continue

                technical = self._analyze_timeframe(self.e.technical_engine, "Technical Engine", symbol, candles, "15m")
                structure = self._analyze_timeframe(self.e.structure_engine, "Structure Engine", symbol, candles, "15m")
                volume = self._analyze_timeframe(self.e.volume_engine, "Volume Engine", symbol, candles, "15m")
                price = finite_float(get_value(market, "last_price", "price"))
                if price is None or price <= 0: continue

                order_book = self._get_order_book(symbol)
                liquidity = call_engine(self.e.liquidity_engine, ("analyze", "evaluate", "analyze_liquidity"), "Liquidity Engine", order_book=order_book, reference_price=price, symbol=symbol)

                fundamental_raw = self._get_fundamental_data(symbol)
                fundamental = self._fundamental_score(symbol, fundamental_raw)
                if self.config.get("fundamental_required") and fundamental is None: continue

                results.append({
                    "symbol": symbol, "candidate": candidate, "market": market, "candles": candles,
                    "technical": require_result(technical, f"{symbol} technical"),
                    "structure": require_result(structure, f"{symbol} structure"),
                    "volume": require_result(volume, f"{symbol} volume"),
                    "liquidity": require_result(liquidity, f"{symbol} liquidity"),
                    "fundamental": fundamental,
                })
            except Exception as exc:
                logger.warning("%s skipped during analysis: %s", symbol, exc)
        return {"analysis_results": results}

    def build_entries(self, context: dict) -> dict:
        built = []
        for item in context.get("analysis_results", []):
            symbol = item["symbol"]
            candles_15m = item["candles"].get("15m", [])
            market = normalize_market_snapshot(item["market"])
            price = finite_float(market.get("last_price"))
            if not candles_15m or price is None or price <= 0: continue

            entry = call_engine(self.e.entry_engine, ("analyze", "evaluate"), "Entry Engine", candles=candles_15m, symbol=symbol, current_price=price, timeframe="15m", technical=item["technical"], structure=item["structure"])
            if get_value(entry, "valid", default=False) is not True: continue

            layer_scores = {
                "btc_regime": get_value(context.get("btc_regime"), "score", "btc_regime_score"),
                "technical_structure": get_value(item["technical"], "score", "technical_score"),
                "volume_momentum": get_value(item["volume"], "score", "volume_score"),
                "liquidity_orderflow": get_value(item["liquidity"], "score", "liquidity_score"),
                "entry_quality": get_value(entry, "entry_quality_score", "score"),
                "risk_reward": None,
                "fundamental": get_value(item["fundamental"], "score", "fundamental_score"),
            }
            built.append({**item, "btc_regime": context.get("btc_regime"), "market_normalized": market, "entry_plan": entry, "layer_scores": layer_scores})
        return {"entry_plans": built, "scored_candidates": built}

    def calculate_risk(self, context: dict) -> dict:
        output = []
        for item in context.get("scored_candidates", []):
            symbol = item["symbol"]
            risk = self.e.risk_manager.calculate(item["candidate"], item["entry_plan"], self.config.get("capital_usdt", 100.0), self.config.get("risk_percent", 1.0), self.config.get("allocation_percent", 50.0))
            if (get_value(risk, "valid", default=False) is not True or get_value(risk, "approved", default=False) is not True): continue

            layers = dict(item["layer_scores"])
            rr = finite_float(get_value(risk, "net_rr_t2", "net_rr"))
            if rr is None: rr = finite_float(get_value(item["entry_plan"], "net_rr_t2", "net_rr"))
            if rr is None or rr <= 0: continue
            
            layers["risk_reward"] = min(100.0, max(0.0, rr / 3.0 * 100.0))
            normalized = {k: finite_float(v) for k, v in layers.items()}
            
            if any(normalized.get(k) is None or not 0 <= normalized[k] <= 100 for k in self.required_layers): continue

            gates = {
                "data_valid": True, "spot_pair_valid": is_spot_usdt_symbol(symbol), "entry_valid": True, "risk_valid": True,
                "liquidity_valid": get_value(item["liquidity"], "valid", "approved", default=False) is True,
                "btc_permission": context.get("btc_permission") is True,
            }
            scoring = self.e.scoring_engine.analyze(normalized, gates=gates)
            output.append({**item, "risk_result": risk, "layer_scores": normalized, "scoring": require_result(scoring, f"{symbol} scoring")})
        return {"risk_results": output, "risk_scored_candidates": output}

    def validate_signals(self, context: dict) -> dict:
        validated = []
        tracker = self.e.signal_tracker
        duplicate_method = resolve_method(tracker, ("is_duplicate", "check_duplicate", "has_active_signal"), "SignalTracker duplicate check")
        for item in context.get("risk_scored_candidates", []):
            symbol = item["symbol"]
            if invoke_by_signature(duplicate_method, {"symbol": symbol}) is not False: continue

            validation = self.e.signal_validator.validate(
                item["candidate"], market=item["market_normalized"], btc_regime=context["btc_regime"],
                scoring=item["scoring"], entry_plan=item["entry_plan"], risk_result=item["risk_result"],
                liquidity=normalize_liquidity(item["liquidity"]), technical=item["technical"],
                structure=item["structure"], volume=item["volume"], duplicate_check=False,
            )
            if get_value(validation, "valid", "approved", default=False) is True:
                validated.append({**item, "validation": validation})
        return {"validated_signals": validated}

    def rank_signals(self, context: dict) -> dict:
        validated = context.get("validated_signals", [])
        self.ranked_candidate_map = {}
        if not validated: return {"ranked_signals": [], "signal_count": 0}

        result = self.e.signal_ranker.rank(validated, max_signals=self.config.get("max_signals", 3))
        ranked = as_list(get_value(result, "ranked_signals", "signals", "results", default=result))
        
        safe = [x for x in ranked if is_approved_buy_signal(x)][:self.config.get("max_signals", 3)]
        by_symbol = {x["symbol"]: x for x in validated}
        for signal in safe:
            original = by_symbol.get(symbol_of(signal))
            if original is not None:
                self.ranked_candidate_map[symbol_of(signal)] = original
        return {"ranked_signals": safe, "signal_count": len(safe)}

# ============================================================
# APPLICATION EXECUTION
# ============================================================

def create_scanner(handlers: PipelineHandlers):
    cls = load_class("scanner", ("Scanner",))
    try:
        scanner = cls(stage_handlers=handlers.handlers, max_signals=handlers.config.get("max_signals", 3))
    except Exception as exc:
        raise IntegrationError(f"Scanner initialization failed: {exc}") from exc
    if not callable(getattr(scanner, "scan_once", None)): raise IntegrationError("Scanner must expose scan_once()")
    return scanner

class V4Application:
    def __init__(self):
        self.config = self._load_runtime_config()
        self.engines = EngineContainer()
        self.handlers = None

    def _load_runtime_config(self) -> dict:
        try:
            cfg = importlib.import_module("config")
        except Exception:
            cfg = None
            
        def val(names, default):
            for name in names:
                env = os.getenv(name)
                if env is not None: return env
                if cfg:
                    found = getattr(cfg, name, None)
                    if found is not None: return found
            return default

        return {
            "max_candidates": int(val(("MAX_CANDIDATES",), 30)),
            "max_signals": int(val(("MAX_SIGNALS_PER_RUN", "MAX_SIGNALS"), 3)),
            "capital_usdt": float(val(("SCANNER_CAPITAL_USDT", "CAPITAL_USDT"), 100.0)),
            "risk_percent": float(val(("RISK_PERCENT", "MAX_RISK_PERCENT"), 1.0)),
            "allocation_percent": float(val(("ALLOCATION_PERCENT", "MAX_ALLOCATION_PERCENT"), 50.0)),
            "scan_timeframes": tuple(val(("SCAN_TIMEFRAMES",), ("5m", "15m", "30m", "1h"))),
            "btc_timeframes": tuple(val(("BTC_TIMEFRAMES",), ("15m", "1h", "4h"))),
            "fundamental_required": env_bool(val(("FUNDAMENTAL_REQUIRED",), False), False),
        }

    def initialize(self):
        logger.info("%s starting | version %s", PROJECT_NAME, PROJECT_VERSION)
        self.engines.initialize()
        self.handlers = PipelineHandlers(self.engines, self.config)
        self.engines.scanner = create_scanner(self.handlers)
        logger.info("Scanner initialized | max signals %d", self.config["max_signals"])

    def run(self):
        if self.engines.scanner is None: raise StartupError("Scanner is not initialized")
        
        # Execute Scan
        result = self.engines.scanner.scan_once()
        
        if result is None:
            logger.error("Scanner returned no result object")
            return None

        if get_value(result, "success", default=False) is not True:
            logger.error("Scanner unsuccessful | status=%s", get_value(result, "status", default="UNKNOWN"))
            return result

        signals = as_list(get_value(result, "final_signals", default=[]))
        safe = [x for x in signals if is_approved_buy_signal(x)][:self.config["max_signals"]]

        logger.info("Scan completed | approved Spot BUY signals=%d", len(safe))
        
        # Send to Telegram (using our new wrapper in telegram_bot.py)
        if safe and env_bool(os.getenv("TELEGRAM_ENABLED", "true"), True):
            try:
                tg_module = import_module("telegram_bot")
                sender = getattr(tg_module, "send_signals", None)
                if callable(sender):
                    sent = sender(safe)
                    logger.info("Telegram notifications sent: %d", sent)
                else:
                    logger.error("telegram_bot.send_signals() unavailable")
            except Exception:
                logger.exception("Telegram notification failed.")
                
        return result

    def close(self):
        if self.engines.market_data and callable(getattr(self.engines.market_data, "close", None)):
            try: self.engines.market_data.close()
            except Exception: pass

# ============================================================
# ENTRY POINT
# ============================================================

def main() -> int:
    logger.info("=" * 60)
    logger.info("%s", PROJECT_NAME)
    logger.info("Version: %s", PROJECT_VERSION)
    logger.info("Mode: Binance Spot only")
    logger.info("=" * 60)

    try:
        # 1. Environment & Core Validation
        validate_environment(logger)
        import_core_modules(logger)
        
        # 2. Live Initialization & Execution
        app = V4Application()
        app.initialize()
        app.run()
        return 0

    except StartupError as exc:
        logger.error("APPLICATION STARTUP BLOCKED: %s", exc)
        return 1
    except Exception:
        logger.exception("Unexpected application startup failure.")
        return 1
    finally:
        pass # App close handled inside run if needed, or via garbage collector

if __name__ == "__main__":
    sys.exit(main())
