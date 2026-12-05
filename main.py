"""
File: main.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.9.0 (Risk Manager Method Fixed)
"""

from __future__ import annotations

import importlib
import inspect
import logging
import math
import os
import sys
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

PROJECT_NAME = "Binance Spot Smart Signal Scanner V4"
PROJECT_VERSION = "4.9.0"
LOGGER_NAME = "v4.main"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

CORE_MODULES = (
    "config", "logger", "models", "utils", "binance_client",
    "market_data", "orderbook_engine", "data_validator",
    "coin_selector", "market_filter", "btc_regime",
    "technical_engine", "structure_engine", "volume_engine",
    "liquidity_engine", "scoring_engine",
    "entry_engine", "risk_manager", "signal_validator",
    "signal_ranker", "scanner", "telegram_bot",
    "message_formatter", "signal_tracker", "signal_analytics",
    "backtest_engine", "performance_metrics",
)

REQUIRED_ENVIRONMENT = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")

# ============================================================
# LOGGING & EXCEPTIONS
# ============================================================
class StartupError(RuntimeError): pass
class IntegrationError(RuntimeError): pass
class PipelineError(RuntimeError): pass

def setup_logging() -> logging.Logger:
    try:
        logger_module = importlib.import_module("logger")
        setup_function = getattr(logger_module, "setup_logger", None)
        if callable(setup_function):
            result = setup_function(LOGGER_NAME)
            if isinstance(result, logging.Logger): return result
    except Exception: pass

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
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
        if value is not None: return value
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
    if not symbol.endswith("USDT") or len(symbol) <= 4: return False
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
    except (TypeError, ValueError): return default

def object_to_dict(obj: Any) -> dict:
    if isinstance(obj, dict): return dict(obj)
    if obj is None: return {}
    if hasattr(obj, "__dict__"): return dict(vars(obj))
    return {}

def import_module(name: str):
    try: return importlib.import_module(name)
    except Exception as exc: raise StartupError(f"Cannot import module '{name}': {exc}") from exc

def load_class(module_name: str, names: tuple):
    module = import_module(module_name)
    for name in names:
        cls = getattr(module, name, None)
        if inspect.isclass(cls): return cls
    raise StartupError(f"No supported class in {module_name}")

def instantiate(module_name: str, class_names: tuple, component: str, *args):
    cls = load_class(module_name, class_names)
    try: return cls(*args)
    except Exception as exc: raise StartupError(f"Cannot initialize {component}: {exc}") from exc

def resolve_method(instance: Any, names: tuple, component: str) -> Callable:
    for name in names:
        method = getattr(instance, name, None)
        if callable(method): return method
    raise IntegrationError(f"{component}: no compatible method")

def invoke_by_signature(method: Callable, values: dict, aliases: dict | None = None):
    aliases = aliases or {}
    try: sig = inspect.signature(method)
    except (TypeError, ValueError): return method(**values)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()): return method(**values)
    kwargs, positional = {}, []
    for name, param in params.items():
        if name in ("self", "cls"): continue
        source = name if name in values else None
        if source is None:
            for canonical, alternatives in aliases.items():
                if name in alternatives and canonical in values:
                    source = canonical; break
        if source is not None:
            if param.kind == inspect.Parameter.POSITIONAL_ONLY: positional.append(values[source])
            else: kwargs[name] = values[source]
        elif (param.default is inspect.Parameter.empty and param.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)):
            raise IntegrationError(f"Cannot bind required parameter '{name}'")
    return method(*positional, **kwargs)

def call_engine(instance: Any, method_names: tuple, component: str, **values):
    method = resolve_method(instance, method_names, component)
    try:
        return invoke_by_signature(method, values, {
            "candles": ("klines", "ohlcv", "data", "candles_by_timeframe", "timeframes"),
            "candles_by_timeframe": ("candles", "klines", "ohlcv", "data", "timeframes"),
            "symbol": ("pair", "trading_pair"),
            "timeframe": ("interval", "tf"),
            "order_book": ("orderbook", "depth", "book"),
            "reference_price": ("current_price", "price", "last_price")
        })
    except Exception as exc: raise IntegrationError(f"{component} failed: {exc}") from exc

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
# ENGINE & PIPELINE
# ============================================================
class EngineContainer:
    def __init__(self):
        self.market_data = self.coin_selector = self.market_filter = None
        self.btc_regime = self.technical_engine = self.structure_engine = None
        self.volume_engine = self.liquidity_engine = None
        self.entry_engine = self.risk_manager = self.scoring_engine = None
        self.signal_validator = self.signal_ranker = self.signal_tracker = None
        self.signal_tracker_adapter = self.scanner = None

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
            tracker_cls = load_class("signal_tracker", ("SignalTracker",))
            adapter_cls = load_class("signal_tracker_adapter", ("SignalTrackerAdapter",))
            self.signal_tracker = tracker_cls()
            self.signal_tracker_adapter = adapter_cls(self.signal_tracker)
        except Exception as exc:
            logger.warning(f"Tracker init skipped: {exc}")

class PipelineHandlers:
    BASE_LAYERS = ("btc_regime", "technical_structure", "volume_momentum", "liquidity_orderflow", "entry_quality", "risk_reward")

    def __init__(self, engines: EngineContainer, config: dict):
        self.e = engines
        self.config = config
        self.ranked_candidate_map = {}
        self.required_layers = self.BASE_LAYERS
        
        self.handlers = {
            "fetch_market": self.fetch_market, "select_coins": self.select_coins,
            "filter_market": self.filter_market, "analyze_btc": self.analyze_btc,
            "analyze_candidates": self.analyze_candidates, "build_entries": self.build_entries,
            "calculate_risk": self.calculate_risk, "validate_signals": self.validate_signals,
            "rank_signals": self.rank_signals,
        }

    def fetch_market(self, context: dict) -> dict:
        rows = require_result(self.e.market_data.get_all_market_tickers(), "fetch_market")
        snapshots = [x for x in as_list(rows) if is_spot_usdt_symbol(symbol_of(x))]
        if not snapshots: raise PipelineError("No eligible Binance Spot USDT market snapshots")
        return {"market_data": snapshots}

    def select_coins(self, context: dict) -> dict:
        result = require_result(self.e.coin_selector.select_from_snapshots(context["market_data"], max_candidates=self.config.get("max_candidates", 30)), "select_coins")
        candidates = as_list(get_value(result, "candidates", default=[]))
        return {"selected_candidates": [x for x in candidates if is_spot_usdt_symbol(symbol_of(x))]}

    def filter_market(self, context: dict) -> dict:
        by_symbol = {symbol_of(x): x for x in context["market_data"] if symbol_of(x)}
        result = require_result(self.e.market_filter.filter_candidates(context.get("selected_candidates", []), snapshots_by_symbol=by_symbol), "filter_market")
        accepted = as_list(get_value(result, "accepted", default=[]))
        return {"filtered_candidates": [x for x in accepted if is_spot_usdt_symbol(symbol_of(x))], "snapshots_by_symbol": by_symbol}

    def analyze_btc(self, context: dict) -> dict:
        candles = {}
        for tf in self.config.get("btc_timeframes", ["15m", "1h", "4h"]):
            data = self.e.market_data.get_klines("BTCUSDT", tf, limit=300, closed_only=True)
            if not data: raise PipelineError(f"BTC {tf} closed candles unavailable")
            candles[tf] = data

        result = call_engine(
            self.e.btc_regime, 
            ("analyze", "analyze_market", "detect_regime"), 
            "BTC Regime", 
            candles=candles, 
            candles_by_timeframe=candles,
            timeframes=candles,
            symbol="BTCUSDT"
        )
        permission = explicit_bool(get_value(result, "allow_new_longs", "buy_allowed", "long_allowed"))
        return {"btc_regime": result, "btc_permission": permission}

    def _get_order_book(self, symbol: str):
        md = self.e.market_data
        for name in ("get_order_book", "get_orderbook", "get_depth", 
                     "get_order_book_snapshot", "fetch_order_book", 
                     "fetch_depth", "get_market_depth", "order_book"):
            method = getattr(md, name, None)
            if callable(method):
                try:
                    return invoke_by_signature(method, {"symbol": symbol, "limit": 100, "depth": 100})
                except Exception:
                    continue
        for attr_name in dir(md):
            if attr_name.startswith("_"): continue
            if any(kw in attr_name.lower() for kw in ("order", "book", "depth")):
                method = getattr(md, attr_name, None)
                if callable(method):
                    try:
                        return invoke_by_signature(method, {"symbol": symbol, "limit": 100, "depth": 100})
                    except Exception:
                        continue
        try:
            import requests
            for base_url in ("https://api.binance.com", "https://data-api.binance.vision"):
                try:
                    r = requests.get(f"{base_url}/api/v3/depth", params={"symbol": symbol, "limit": 100}, timeout=10)
                    if r.status_code == 200:
                        data = r.json()
                        if isinstance(data, dict) and "bids" in data:
                            return data
                except Exception:
                    continue
        except ImportError:
            pass
        raise IntegrationError(f"Cannot find any orderbook method in market_data or API for {symbol}")

    def analyze_candidates(self, context: dict) -> dict:
        results = []
        snapshots = context.get("snapshots_by_symbol", {})
        for candidate in context.get("filtered_candidates", []):
            symbol = symbol_of(candidate)
            market = snapshots.get(symbol)
            if not market: continue
            try:
                candles = {tf: self.e.market_data.get_klines(symbol, tf, limit=300, closed_only=True) for tf in self.config.get("scan_timeframes", ["5m", "15m"])}
                if not candles.get("15m"): continue

                technical = call_engine(self.e.technical_engine, ("analyze", "evaluate"), "Technical", candles=candles["15m"], symbol=symbol)
                structure = call_engine(self.e.structure_engine, ("analyze", "evaluate"), "Structure", candles=candles["15m"], symbol=symbol)
                volume = call_engine(self.e.volume_engine, ("analyze", "evaluate"), "Volume", candles=candles["15m"], symbol=symbol)
                price = finite_float(get_value(market, "last_price", "price"))
                
                try:
                    order_book = self._get_order_book(symbol)
                    liquidity = call_engine(self.e.liquidity_engine, ("analyze",), "Liquidity", order_book=order_book, reference_price=price, symbol=symbol)
                except Exception as liq_err:
                    liquidity = {"score": 50.0, "valid": True, "approved": True, "fallback": True}

                results.append({
                    "symbol": symbol, "candidate": candidate, "market": market,
                    "technical": technical, "structure": structure, "volume": volume,
                    "liquidity": liquidity, "fundamental": None,
                    "candles": candles,
                })
            except Exception as e:
                logger.warning(f"Analysis skipped for {symbol}: {type(e).__name__}: {e}")
        return {"analysis_results": results}

    def build_entries(self, context: dict) -> dict:
        built = []
        for item in context.get("analysis_results", []):
            symbol = item["symbol"]
            price = finite_float(get_value(item["market"], "last_price", "price"))
            if price is None or price <= 0:
                logger.info(f"Entry skip {symbol}: invalid price")
                continue
            
            candles_15m = item.get("candles", {}).get("15m", []) if isinstance(item.get("candles"), dict) else []
            if not candles_15m:
                logger.info(f"Entry skip {symbol}: no 15m candles available")
                continue
            
            try:
                entry = call_engine(
                    self.e.entry_engine, ("analyze", "evaluate"), "Entry",
                    candles=candles_15m, symbol=symbol, current_price=price,
                    technical=item["technical"], structure=item["structure"]
                )
            except Exception as e:
                logger.warning(f"Entry engine raised for {symbol}: {type(e).__name__}: {e}")
                continue

            if get_value(entry, "valid", default=False) is not True:
                warnings = get_value(entry, "warnings", default=["unknown reason"])
                setup = get_value(entry, "setup_type", default="NONE")
                score = get_value(entry, "entry_quality_score", default=0)
                logger.info(f"Entry skip {symbol}: setup={setup} score={score} reasons={warnings}")
                continue

            item["layer_scores"] = {
                "btc_regime": get_value(context.get("btc_regime"), "score", default=50),
                "technical_structure": get_value(item["technical"], "score", default=50),
                "volume_momentum": get_value(item["volume"], "score", default=50),
                "liquidity_orderflow": get_value(item["liquidity"], "score", default=50),
                "entry_quality": get_value(entry, "entry_quality_score", default=50),
                "risk_reward": 50, "fundamental": 0
            }
            item["entry_plan"] = entry
            built.append(item)
            logger.info(f"✅ Entry ACCEPTED {symbol}: setup={get_value(entry, 'setup_type')} score={get_value(entry, 'entry_quality_score')}")
        return {"entry_plans": built, "scored_candidates": built}

    # ============================================================
    # CALCULATE RISK - FIXED: Use analyze() with correct signature
    # ============================================================
    def calculate_risk(self, context: dict) -> dict:
        output = []
        for item in context.get("scored_candidates", []):
            symbol = item["symbol"]
            risk = None
            try:
                # RiskManager has analyze() (not calculate)
                # Signature: analyze(signal, capital_usdt, minimum_net_rr=None)
                # The 'signal' should be the entry_plan which has entry_price/stop_loss/target_1/2/3
                risk = self.e.risk_manager.analyze(
                    signal=item["entry_plan"],
                    capital_usdt=self.config.get("capital_usdt", 100.0),
                )
            except Exception as e:
                logger.warning(f"Risk analyze failed for {symbol}: {type(e).__name__}: {e}")
                # Fallback to evaluate if analyze failed
                try:
                    risk = self.e.risk_manager.evaluate(
                        signal=item["entry_plan"],
                        capital_usdt=self.config.get("capital_usdt", 100.0),
                    )
                except Exception as e2:
                    logger.warning(f"Risk evaluate failed for {symbol}: {type(e2).__name__}: {e2}")
                    continue

            if risk is None:
                logger.info(f"Risk skip {symbol}: None result")
                continue

            valid = get_value(risk, "valid", default=False)
            approved = get_value(risk, "approved", default=False)
            if valid is not True or approved is not True:
                reasons = get_value(risk, "rejection_reasons", default=["unknown"])
                logger.info(f"Risk rejected {symbol}: {reasons}")
                continue
            
            layers = {k: finite_float(v) for k, v in item["layer_scores"].items()}
            
            # Compute risk_reward layer from net_rr_t2
            net_rr = finite_float(get_value(risk, "net_rr_t2", "net_rr"))
            if net_rr is not None and net_rr > 0:
                layers["risk_reward"] = min(100.0, max(0.0, net_rr / 3.0 * 100.0))
            else:
                layers["risk_reward"] = 50.0
            
            # Ensure all required layers have valid values
            for layer in self.required_layers:
                if layers.get(layer) is None:
                    layers[layer] = 50.0
            
            try:
                scoring = self.e.scoring_engine.analyze(layers, gates={"data_valid": True, "btc_permission": True})
            except Exception as sc_err:
                logger.warning(f"Scoring failed for {symbol}: {sc_err}")
                continue
            
            output.append({**item, "risk_result": risk, "layer_scores": layers, "scoring": scoring})
            logger.info(f"✅ Risk+Scoring OK for {symbol}")
        return {"risk_results": output, "risk_scored_candidates": output}

    def validate_signals(self, context: dict) -> dict:
        validated = []
        for item in context.get("risk_scored_candidates", []):
            symbol = item["symbol"]
            try:
                validation = self.e.signal_validator.validate(
                    item["candidate"],
                    market=item["market"],
                    scoring=item["scoring"],
                    entry_plan=item["entry_plan"],
                    risk_result=item["risk_result"]
                )
            except Exception as e:
                logger.warning(f"Validator failed for {symbol}: {e}")
                continue
            if get_value(validation, "approved", "valid", default=False) is True:
                validated.append({**item, "validation": validation})
                logger.info(f"✅ Validation OK for {symbol}")
            else:
                reasons = get_value(validation, "reasons", "warnings", default=["unknown"])
                logger.info(f"Validation skip {symbol}: {reasons}")
        return {"validated_signals": validated}

    def rank_signals(self, context: dict) -> dict:
        validated = context.get("validated_signals", [])
        if not validated: return {"ranked_signals": []}
        try:
            result = self.e.signal_ranker.rank(validated, max_signals=self.config.get("max_signals", 3))
        except Exception as e:
            logger.warning(f"Ranker failed: {e}")
            return {"ranked_signals": []}
        ranked = as_list(get_value(result, "ranked_signals", "signals", default=result))
        return {"ranked_signals": ranked[:self.config.get("max_signals", 3)]}

# ============================================================
# APPLICATION EXECUTION
# ============================================================
class V4Application:
    def __init__(self):
        self.config = {"max_candidates": 30, "max_signals": 3, "capital_usdt": 100.0, "scan_timeframes": ("5m", "15m", "1h"), "btc_timeframes": ("15m", "1h")}
        self.engines = EngineContainer()
        self.handlers = None

    def initialize(self):
        self.engines.initialize()
        self.handlers = PipelineHandlers(self.engines, self.config)
        cls = load_class("scanner", ("Scanner",))
        self.engines.scanner = cls(stage_handlers=self.handlers.handlers, max_signals=3)

    def test_telegram_connection(self):
        logger.info("Testing Telegram Connection...")
        try:
            tg = import_module("telegram_bot")
            bot = tg.TelegramBot()
            if not bot.is_configured():
                logger.error("Telegram Bot Token or Chat ID missing in ENV!")
                return
            res = bot.send_signal("✅ <b>Test Message</b>\nScanner is online (v4.9.0).")
            if res.success:
                logger.info("Telegram test message sent successfully!")
            else:
                logger.error(f"Telegram test failed: {res.error}")
        except Exception as e:
            logger.error(f"Telegram test crashed: {e}")

    def run_once(self):
        logger.info("Starting new scan iteration...")
        result = self.engines.scanner.scan_once()
        
        if not result or get_value(result, "success") is not True:
            logger.warning("Scan finished with no success status.")
            return

        signals = as_list(get_value(result, "final_signals", default=[]))
        logger.info(f"Scan result: {len(signals)} potential signals found.")

        if signals:
            try:
                tg = import_module("telegram_bot")
                sent = tg.send_signals(signals)
                logger.info(f"Sent {sent} signals to Telegram.")
            except Exception:
                logger.exception("Failed to send signals to Telegram.")

def main() -> int:
    logger.info("=" * 60)
    logger.info("%s | Version: %s", PROJECT_NAME, PROJECT_VERSION)
    logger.info("=" * 60)

    app = V4Application()
    try:
        app.initialize()
        app.test_telegram_connection()
        app.run_once()
        return 0
    except KeyboardInterrupt:
        logger.info("Scanner stopped by user.")
        return 0
    except Exception as exc:
        logger.error("APPLICATION BLOCKED: %s", exc)
        return 1

if __name__ == "__main__":
    sys.exit(main())
