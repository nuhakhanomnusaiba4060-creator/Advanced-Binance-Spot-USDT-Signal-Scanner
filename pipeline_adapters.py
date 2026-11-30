
"""
File: pipeline_adapters.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.3
Python: 3.11+

Purpose:
Connect the nine Scanner stages to existing project engines.

Safety:
- Binance Spot USDT only.
- BUY only.
- No Futures / Margin.
- No order execution.
- Closed candles only.
- Fail closed on missing or invalid data.
- Maximum three ranked signals.

Version 1.0.3:
- Fixes ranking candidate integration.
- Carries authoritative validation, scoring, risk,
  entry and liquidity results into SignalRanker.
- Requires explicit risk approval.
- Requires explicit validation approval.
- Preserves explicit BUY direction before ranking.
- Requires explicit BUY direction after ranking.
- Rejects ranked symbols not approved for ranking.
- Supports RankingResult.ranked_signals.
- Uses RankedSignal.classification.
- Preserves all nine pipeline stages.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence


ADAPTER_VERSION = "1.0.3"

REQUIRED_STAGES = (
    "fetch_market",
    "select_coins",
    "filter_market",
    "analyze_btc",
    "analyze_candidates",
    "build_entries",
    "calculate_risk",
    "validate_signals",
    "rank_signals",
)

APPROVED_SIGNAL_TYPES = {
    "STRONG BUY",
    "EXCELLENT BUY",
}

DEFAULT_BTC_TIMEFRAMES = ("15m", "1h", "4h")
DEFAULT_ANALYSIS_TIMEFRAMES = ("15m", "1h")


class PipelineAdapterError(RuntimeError):
    """Raised when an adapter cannot safely complete its stage."""


# ---------------------------------------------------------------------
# SAFE MODEL HELPERS
# ---------------------------------------------------------------------

def read_value(
    obj: Any,
    names: Sequence[str],
    default: Any = None,
) -> Any:

    if obj is None:
        return default

    for name in names:
        if isinstance(obj, Mapping):
            if name in obj and obj[name] is not None:
                return obj[name]

        else:
            value = getattr(obj, name, None)

            if value is not None:
                return value

    return default


def require_value(
    obj: Any,
    names: Sequence[str],
    description: str,
) -> Any:

    value = read_value(obj, names)

    if value is None:
        raise PipelineAdapterError(
            f"Missing required value: {description}. "
            f"Expected one of: {', '.join(names)}"
        )

    return value


def require_list(value: Any, description: str) -> list:

    if not isinstance(value, (list, tuple)):
        raise PipelineAdapterError(
            f"{description} must be a list or tuple; "
            f"received {type(value).__name__}"
        )

    return list(value)


def require_symbol(candidate: Any) -> str:

    symbol = read_value(candidate, ("symbol",))

    if not isinstance(symbol, str):
        raise PipelineAdapterError(
            "Candidate has no valid symbol."
        )

    symbol = symbol.strip().upper()

    if not symbol.endswith("USDT"):
        raise PipelineAdapterError(
            f"Non-USDT candidate rejected: {symbol}"
        )

    if not symbol[:-4]:
        raise PipelineAdapterError(
            "Empty base asset in symbol."
        )

    return symbol


def normalize_text(value: Any) -> Optional[str]:

    if value is None:
        return None

    if not isinstance(value, str):
        value = getattr(value, "value", None)

    if not isinstance(value, str):
        return None

    normalized = value.strip().upper()

    return normalized if normalized else None


def candle_close(candle: Any) -> float:

    value = read_value(
        candle,
        ("close", "close_price", "c"),
    )

    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
    ):
        raise PipelineAdapterError(
            "Candle close price is missing or invalid."
        )

    if value <= 0:
        raise PipelineAdapterError(
            "Candle close price must be positive."
        )

    return float(value)


def latest_close(candles: Sequence[Any]) -> float:

    if not candles:
        raise PipelineAdapterError(
            "No candles available."
        )

    return candle_close(candles[-1])


def extract_collection(
    result: Any,
    extractor: Optional[Callable[[Any], Any]],
    description: str,
) -> list:

    if isinstance(result, (list, tuple)):
        return list(result)

    if extractor is None:
        raise PipelineAdapterError(
            f"{description} returned {type(result).__name__}, "
            "not a list. Configure its explicit extractor callback."
        )

    return require_list(
        extractor(result),
        description,
    )


def extract_ranked_collection(
    result: Any,
    extractor: Optional[Callable[[Any], Any]],
) -> list:

    if extractor is not None:
        return require_list(
            extractor(result),
            "RankingResult ranked signals",
        )

    if isinstance(result, (list, tuple)):
        return list(result)

    ranked = read_value(
        result,
        ("ranked_signals",),
    )

    if ranked is None:
        raise PipelineAdapterError(
            "Ranking result does not expose ranked_signals. "
            "Configure ranked_signal_extractor if using a custom model."
        )

    return require_list(
        ranked,
        "RankingResult ranked signals",
    )


def require_callable_result(
    callback: Optional[Callable],
    description: str,
) -> Callable:

    if callback is None or not callable(callback):
        raise PipelineAdapterError(
            "Required PipelineServices callback is not configured: "
            f"{description}"
        )

    return callback


# ---------------------------------------------------------------------
# RANKING SAFETY HELPERS
# ---------------------------------------------------------------------

def candidate_is_buy(candidate: Any) -> bool:

    direction = read_value(
        candidate,
        ("direction", "side"),
    )

    return normalize_text(direction) == "BUY"


def candidate_is_validated(candidate: Any) -> bool:

    validation = read_value(
        candidate,
        (
            "validation",
            "validation_result",
            "validator_result",
        ),
    )

    return (
        read_value(validation, ("approved",)) is True
    )


def candidate_is_risk_approved(candidate: Any) -> bool:

    risk = read_value(
        candidate,
        ("risk_result", "risk"),
    )

    approved = read_value(
        risk,
        ("approved",),
    )

    return approved is True


def ranked_classification(signal: Any) -> Optional[str]:

    value = read_value(
        signal,
        ("classification",),
    )

    return normalize_text(value)


# ---------------------------------------------------------------------
# DEPENDENCY CONTAINER
# ---------------------------------------------------------------------

@dataclass
class PipelineServices:

    market_data: Any
    coin_selector: Any
    market_filter: Any
    btc_regime_engine: Any

    technical_engine: Any
    structure_engine: Any
    volume_engine: Any
    orderbook_engine: Any
    liquidity_engine: Any
    fundamental_engine: Any

    scoring_engine: Any
    entry_engine: Any
    risk_manager: Any
    signal_validator: Any
    signal_ranker: Any

    candidate_extractor: Optional[Callable[[Any], Any]] = None
    filtered_candidate_extractor: Optional[Callable[[Any], Any]] = None
    ranked_signal_extractor: Optional[Callable[[Any], Any]] = None

    fundamental_data_builder: Optional[Callable] = None
    risk_input_builder: Optional[Callable] = None
    layer_score_builder: Optional[Callable] = None
    validation_candidate_builder: Optional[Callable] = None
    validation_result_checker: Optional[Callable] = None
    ranking_candidate_builder: Optional[Callable] = None

    snapshots_builder: Optional[Callable] = None

    btc_timeframes: tuple[str, ...] = DEFAULT_BTC_TIMEFRAMES
    analysis_timeframes: tuple[str, ...] = DEFAULT_ANALYSIS_TIMEFRAMES
    max_candidates: Optional[int] = None
    max_signals: int = 3
    minimum_net_rr: Optional[float] = None


# ---------------------------------------------------------------------
# ADAPTER IMPLEMENTATION
# ---------------------------------------------------------------------

@dataclass
class PipelineAdapter:

    services: PipelineServices
    logger: Any = None

    def __post_init__(self) -> None:

        if not isinstance(self.services, PipelineServices):
            raise TypeError(
                "services must be a PipelineServices instance."
            )

        max_signals = self.services.max_signals

        if (
            isinstance(max_signals, bool)
            or not isinstance(max_signals, int)
            or not 1 <= max_signals <= 3
        ):
            raise ValueError(
                "max_signals must be an integer between 1 and 3."
            )

        if (
            not isinstance(self.services.btc_timeframes, tuple)
            or not self.services.btc_timeframes
        ):
            raise ValueError(
                "BTC timeframes must be a non-empty tuple."
            )

        if (
            not isinstance(self.services.analysis_timeframes, tuple)
            or not self.services.analysis_timeframes
        ):
            raise ValueError(
                "Analysis timeframes must be a non-empty tuple."
            )

        for name in REQUIRED_STAGES:
            if not callable(getattr(self, name, None)):
                raise ValueError(
                    f"Missing adapter stage: {name}"
                )

    def _log(self, level: str, message: str) -> None:

        if self.logger is None:
            return

        method = getattr(self.logger, level, None)

        if callable(method):
            method(message)

    def _get_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
    ) -> list:

        result = self.services.market_data.get_klines(
            symbol,
            timeframe,
            limit=limit,
            closed_only=True,
        )

        candles = require_list(
            result,
            f"{symbol} {timeframe} candles",
        )

        if len(candles) < 2:
            raise PipelineAdapterError(
                f"Insufficient closed candles: {symbol} {timeframe}"
            )

        return candles

    def _get_snapshot(
        self,
        symbol: str,
        snapshots: Mapping,
    ) -> Any:

        snapshot = snapshots.get(symbol)

        if snapshot is None:
            snapshot = (
                self.services.market_data.get_market_snapshot(
                    symbol
                )
            )

        if snapshot is None:
            raise PipelineAdapterError(
                f"Market snapshot missing: {symbol}"
            )

        return snapshot

    def _current_price(
        self,
        snapshot: Any,
        candles: Sequence,
    ) -> float:

        value = read_value(
            snapshot,
            ("last_price", "lastPrice", "price"),
        )

        if value is None:
            value = latest_close(candles)

        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            raise PipelineAdapterError(
                "Invalid current market price."
            )

        if value <= 0:
            raise PipelineAdapterError(
                "Current market price is not positive."
            )

        return float(value)

    # ---------------------------------------------------------------
    # STAGE 1: FETCH MARKET
    # ---------------------------------------------------------------

    def fetch_market(self, context: dict) -> dict:

        tickers = (
            self.services.market_data.get_all_market_tickers()
        )

        if not isinstance(tickers, (list, tuple)) or not tickers:
            raise PipelineAdapterError(
                "Market ticker data is empty."
            )

        btc_candles = {
            timeframe: self._get_candles(
                "BTCUSDT",
                timeframe,
            )
            for timeframe in self.services.btc_timeframes
        }

        snapshots = {}

        for ticker in tickers:
            symbol = read_value(ticker, ("symbol",))

            if not isinstance(symbol, str):
                continue

            symbol = symbol.strip().upper()

            if symbol.endswith("USDT") and symbol[:-4]:
                snapshots[symbol] = ticker

        if "BTCUSDT" not in snapshots:
            snapshots["BTCUSDT"] = (
                self.services.market_data.get_market_snapshot(
                    "BTCUSDT"
                )
            )

        return {
            "market_data": {
                "tickers": list(tickers),
                "snapshots_by_symbol": snapshots,
                "btc_candles_by_timeframe": btc_candles,
            }
        }

    # ---------------------------------------------------------------
    # STAGE 2: SELECT COINS
    # ---------------------------------------------------------------

    def select_coins(self, context: dict) -> dict:

        market = context.get("market_data")

        if not isinstance(market, dict):
            raise PipelineAdapterError(
                "market_data is unavailable."
            )

        result = (
            self.services.coin_selector.select_market_candidates(
                max_candidates=self.services.max_candidates
            )
        )

        candidates = extract_collection(
            result,
            self.services.candidate_extractor,
            "CoinSelectionResult candidates",
        )

        accepted = []

        for candidate in candidates:
            try:
                require_symbol(candidate)
                accepted.append(candidate)
            except PipelineAdapterError:
                continue

        return {
            "selected_candidates": accepted
        }

    # ---------------------------------------------------------------
    # STAGE 3: FILTER MARKET
    # ---------------------------------------------------------------

    def filter_market(self, context: dict) -> dict:

        candidates = require_list(
            context.get("selected_candidates"),
            "selected_candidates",
        )

        market = context.get("market_data")

        if not isinstance(market, dict):
            raise PipelineAdapterError(
                "market_data is unavailable."
            )

        snapshots = market.get(
            "snapshots_by_symbol",
            {},
        )

        if not isinstance(snapshots, Mapping):
            raise PipelineAdapterError(
                "Invalid snapshot mapping."
            )

        result = self.services.market_filter.filter_candidates(
            candidates,
            snapshots_by_symbol=snapshots,
        )

        filtered = extract_collection(
            result,
            self.services.filtered_candidate_extractor,
            "MarketFilterBatch accepted candidates",
        )

        safe_candidates = []

        for candidate in filtered:
            try:
                require_symbol(candidate)
                safe_candidates.append(candidate)
            except PipelineAdapterError:
                continue

        return {
            "filtered_candidates": safe_candidates
        }

    # ---------------------------------------------------------------
    # STAGE 4: ANALYZE BTC
    # ---------------------------------------------------------------

    def analyze_btc(self, context: dict) -> dict:

        market = context.get("market_data")

        if not isinstance(market, dict):
            raise PipelineAdapterError(
                "market_data is unavailable."
            )

        candles = market.get(
            "btc_candles_by_timeframe"
        )

        if not isinstance(candles, Mapping):
            raise PipelineAdapterError(
                "BTC timeframe data is invalid."
            )

        for timeframe in self.services.btc_timeframes:
            if timeframe not in candles or not candles[timeframe]:
                raise PipelineAdapterError(
                    f"BTC candles missing for {timeframe}"
                )

        result = self.services.btc_regime_engine.analyze(
            candles
        )

        if result is None:
            raise PipelineAdapterError(
                "BTC regime analysis returned None."
            )

        allow_longs = read_value(
            result,
            (
                "allow_new_longs",
                "allow_long",
                "long_allowed",
                "buy_allowed",
            ),
        )

        if allow_longs is False:
            self._log(
                "warning",
                "BTC regime does not allow new longs.",
            )

        return {
            "btc_regime": result
        }

    # ---------------------------------------------------------------
    # STAGE 5: ANALYZE CANDIDATES
    # ---------------------------------------------------------------

    def analyze_candidates(self, context: dict) -> dict:

        candidates = require_list(
            context.get("filtered_candidates"),
            "filtered_candidates",
        )

        market = context.get("market_data")

        if not isinstance(market, dict):
            raise PipelineAdapterError(
                "market_data is unavailable."
            )

        snapshots = market.get(
            "snapshots_by_symbol",
            {},
        )

        if not isinstance(snapshots, Mapping):
            raise PipelineAdapterError(
                "Invalid snapshots mapping."
            )

        results = []

        fundamental_builder = require_callable_result(
            self.services.fundamental_data_builder,
            "fundamental_data_builder",
        )

        for candidate in candidates:

            symbol = require_symbol(candidate)

            snapshot = self._get_snapshot(
                symbol,
                snapshots,
            )

            timeframe_results = {}

            for timeframe in self.services.analysis_timeframes:

                candles = self._get_candles(
                    symbol,
                    timeframe,
                )

                price = self._current_price(
                    snapshot,
                    candles,
                )

                technical = self.services.technical_engine.analyze(
                    candles,
                    symbol=symbol,
                    timeframe=timeframe,
                )

                structure = self.services.structure_engine.analyze(
                    candles,
                    symbol=symbol,
                    timeframe=timeframe,
                )

                volume = self.services.volume_engine.analyze(
                    candles,
                    symbol=symbol,
                    timeframe=timeframe,
                )

                orderbook_snapshot = (
                    self.services.orderbook_engine.get_order_book(
                        symbol
                    )
                )

                if orderbook_snapshot is None:
                    raise PipelineAdapterError(
                        f"Order book missing: {symbol}"
                    )

                orderbook_analysis = (
                    self.services.orderbook_engine.analyze(
                        orderbook_snapshot
                    )
                )

                liquidity = self.services.liquidity_engine.analyze(
                    orderbook_snapshot,
                    symbol=symbol,
                    reference_price=price,
                )

                fundamental_data = fundamental_builder(
                    candidate=candidate,
                    symbol=symbol,
                    snapshot=snapshot,
                    context=context,
                )

                if not isinstance(fundamental_data, dict):
                    raise PipelineAdapterError(
                        "fundamental_data_builder must return a dict."
                    )

                fundamental = self.services.fundamental_engine.analyze(
                    fundamental_data
                )

                timeframe_results[timeframe] = {
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "candidate": candidate,
                    "snapshot": snapshot,
                    "candles": candles,
                    "current_price": price,
                    "technical": technical,
                    "structure": structure,
                    "volume": volume,
                    "orderbook_snapshot": orderbook_snapshot,
                    "orderbook_analysis": orderbook_analysis,
                    "liquidity": liquidity,
                    "fundamental": fundamental,
                }

            results.append({
                "symbol": symbol,
                "candidate": candidate,
                "timeframes": timeframe_results,
            })

        return {
            "analysis_results": results
        }

    # ---------------------------------------------------------------
    # STAGE 6: BUILD ENTRIES
    # ---------------------------------------------------------------

    def build_entries(self, context: dict) -> dict:

        analyses = require_list(
            context.get("analysis_results"),
            "analysis_results",
        )

        entry_plans = []

        for item in analyses:

            timeframes = item.get("timeframes")

            if not isinstance(timeframes, Mapping):
                raise PipelineAdapterError(
                    "Candidate timeframe analysis is invalid."
                )

            for timeframe, analysis in timeframes.items():

                plan = self.services.entry_engine.analyze(
                    symbol=analysis["symbol"],
                    candles=analysis["candles"],
                    current_price=analysis["current_price"],
                    technical=analysis["technical"],
                    structure=analysis["structure"],
                    timeframe=timeframe,
                )

                if plan is None:
                    continue

                valid = read_value(
                    plan,
                    ("valid",),
                    False,
                )

                entry_price = read_value(
                    plan,
                    ("entry_price",),
                )

                if valid is not True:
                    continue

                if (
                    isinstance(entry_price, bool)
                    or not isinstance(entry_price, (int, float))
                    or entry_price <= 0
                ):
                    continue

                entry_plans.append({
                    "symbol": analysis["symbol"],
                    "timeframe": timeframe,
                    "candidate": item["candidate"],
                    "analysis": analysis,
                    "entry_plan": plan,
                })

        return {
            "entry_plans": entry_plans
        }

    # ---------------------------------------------------------------
    # STAGE 7: CALCULATE RISK
    # ---------------------------------------------------------------

    def calculate_risk(self, context: dict) -> dict:

        entries = require_list(
            context.get("entry_plans"),
            "entry_plans",
        )

        capital = context.get("capital_usdt")

        if (
            isinstance(capital, bool)
            or not isinstance(capital, (int, float))
            or capital <= 0
        ):
            raise PipelineAdapterError(
                "A positive capital_usdt value is required in context."
            )

        risk_builder = require_callable_result(
            self.services.risk_input_builder,
            "risk_input_builder",
        )

        risk_results = []

        for item in entries:

            signal_input = risk_builder(
                entry_plan=item["entry_plan"],
                analysis=item["analysis"],
                candidate=item["candidate"],
                context=context,
            )

            if signal_input is None:
                raise PipelineAdapterError(
                    "risk_input_builder returned None."
                )

            risk_result = self.services.risk_manager.analyze(
                signal_input,
                capital_usdt=float(capital),
                minimum_net_rr=self.services.minimum_net_rr,
            )

            if risk_result is None:
                continue

            # Explicit risk rejection must never reach validation.
            if read_value(
                risk_result,
                ("approved",),
            ) is not True:
                continue

            risk_results.append({
                **item,
                "risk_input": signal_input,
                "risk_result": risk_result,
            })

        return {
            "risk_results": risk_results
        }

    # ---------------------------------------------------------------
    # STAGE 8: SCORE AND VALIDATE
    # ---------------------------------------------------------------

    def validate_signals(self, context: dict) -> dict:

        risk_items = require_list(
            context.get("risk_results"),
            "risk_results",
        )

        btc_regime = context.get("btc_regime")

        if btc_regime is None:
            raise PipelineAdapterError(
                "BTC regime is unavailable."
            )

        score_builder = require_callable_result(
            self.services.layer_score_builder,
            "layer_score_builder",
        )

        candidate_builder = require_callable_result(
            self.services.validation_candidate_builder,
            "validation_candidate_builder",
        )

        validation_checker = require_callable_result(
            self.services.validation_result_checker,
            "validation_result_checker",
        )

        validated = []

        required_layers = {
            "btc_regime",
            "technical_structure",
            "volume_momentum",
            "liquidity_orderflow",
            "entry_quality",
            "risk_reward",
            "fundamental",
        }

        for item in risk_items:

            risk_result = item["risk_result"]

            if read_value(
                risk_result,
                ("approved",),
            ) is not True:
                continue

            analysis = item["analysis"]
            entry_plan = item["entry_plan"]

            layer_scores = score_builder(
                item=item,
                btc_regime=btc_regime,
                context=context,
            )

            if not isinstance(layer_scores, dict):
                raise PipelineAdapterError(
                    "layer_score_builder must return a dict."
                )

            if set(layer_scores) != required_layers:
                raise PipelineAdapterError(
                    "Scoring layers must contain exactly the seven "
                    "configured layer keys."
                )

            for name, value in layer_scores.items():

                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not 0 <= value <= 100
                ):
                    raise PipelineAdapterError(
                        f"Invalid 0-100 score for layer: {name}"
                    )

            scoring = self.services.scoring_engine.analyze(
                layer_scores
            )

            if scoring is None:
                continue

            validation_candidate = candidate_builder(
                item=item,
                scoring=scoring,
                context=context,
            )

            if validation_candidate is None:
                raise PipelineAdapterError(
                    "validation_candidate_builder returned None."
                )

            validation_result = (
                self.services.signal_validator.validate(
                    candidate=validation_candidate,
                    market=analysis["snapshot"],
                    btc_regime=btc_regime,
                    scoring=scoring,
                    entry_plan=entry_plan,
                    risk_result=risk_result,
                    liquidity=analysis["liquidity"],
                    technical=analysis["technical"],
                    structure=analysis["structure"],
                    volume=analysis["volume"],
                )
            )

            if validation_result is None:
                continue

            # Approval is mandatory independently of callback.
            if read_value(
                validation_result,
                ("approved",),
            ) is not True:
                continue

            if validation_checker(validation_result) is not True:
                continue

            validated.append({
                **item,
                "layer_scores": layer_scores,
                "scoring": scoring,
                "validation_candidate": validation_candidate,
                "validation_result": validation_result,
            })

        return {
            "validated_signals": validated
        }

    # ---------------------------------------------------------------
    # STAGE 9: RANK SIGNALS
    # ---------------------------------------------------------------

    def rank_signals(self, context: dict) -> dict:

        validated = require_list(
            context.get("validated_signals"),
            "validated_signals",
        )

        candidate_builder = require_callable_result(
            self.services.ranking_candidate_builder,
            "ranking_candidate_builder",
        )

        ranking_candidates = []
        seen_candidates = set()

        for item in validated:

            if not isinstance(item, Mapping):
                continue

            validation_result = item.get(
                "validation_result"
            )

            if read_value(
                validation_result,
                ("approved",),
            ) is not True:
                continue

            risk_result = item.get("risk_result")
            scoring = item.get("scoring")
            entry_plan = item.get("entry_plan")
            analysis = item.get("analysis")

            if not isinstance(analysis, Mapping):
                continue

            liquidity = analysis.get("liquidity")

            if any(
                value is None
                for value in (
                    risk_result,
                    scoring,
                    entry_plan,
                    liquidity,
                )
            ):
                continue

            candidate = candidate_builder(
                item=item,
                context=context,
            )

            if not isinstance(candidate, Mapping):
                raise PipelineAdapterError(
                    "ranking_candidate_builder must return a mapping."
                )

            try:
                symbol = require_symbol(candidate)
            except PipelineAdapterError:
                continue

            if not candidate_is_buy(candidate):
                continue

            if symbol in seen_candidates:
                continue

            # Carry authoritative outputs from previous stages.
            # Builder-specific fields are preserved.
            ranking_candidate = dict(candidate)

            ranking_candidate.update({
                "symbol": symbol,
                "direction": "BUY",
                "validation": validation_result,
                "scoring": scoring,
                "risk_result": risk_result,
                "entry_plan": entry_plan,
                "liquidity": liquidity,
            })

            if not candidate_is_validated(
                ranking_candidate
            ):
                continue

            if not candidate_is_risk_approved(
                ranking_candidate
            ):
                continue

            seen_candidates.add(symbol)
            ranking_candidates.append(
                ranking_candidate
            )

        if not ranking_candidates:
            return {
                "ranked_signals": []
            }

        result = self.services.signal_ranker.rank(
            ranking_candidates,
            max_signals=self.services.max_signals,
        )

        ranked = extract_ranked_collection(
            result,
            self.services.ranked_signal_extractor,
        )

        # Only symbols approved before ranking may be returned.
        approved_symbols = {
            require_symbol(candidate)
            for candidate in ranking_candidates
        }

        safe_ranked = []
        seen_ranked = set()

        for signal in ranked:

            try:
                symbol = require_symbol(signal)
            except PipelineAdapterError:
                continue

            # Reject symbols that were not approved for ranking.
            if symbol not in approved_symbols:
                continue

            # Enforce BUY direction again after ranking.
            if not candidate_is_buy(signal):
                continue

            classification = ranked_classification(
                signal
            )

            if classification not in APPROVED_SIGNAL_TYPES:
                continue

            if symbol in seen_ranked:
                continue

            seen_ranked.add(symbol)
            safe_ranked.append(signal)

            if len(safe_ranked) >= self.services.max_signals:
                break

        return {
            "ranked_signals": safe_ranked
        }

    # ---------------------------------------------------------------
    # PUBLIC HANDLER FACTORY
    # ---------------------------------------------------------------

    def build_stage_handlers(self) -> dict[str, Callable]:

        handlers = {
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

        if tuple(handlers.keys()) != REQUIRED_STAGES:
            raise PipelineAdapterError(
                "Stage handler order or membership is invalid."
            )

        return handlers


def build_stage_handlers(
    services: PipelineServices,
    logger: Any = None,
) -> dict[str, Callable]:

    adapter = PipelineAdapter(
        services=services,
        logger=logger,
    )

    return adapter.build_stage_handlers()


# ---------------------------------------------------------------------
# CHANGE LOG
# ---------------------------------------------------------------------

# Version 1.0.3
# 1. Preserves all nine pipeline stages.
# 2. Carries validation_result as validation.
# 3. Carries scoring, risk_result, entry_plan and liquidity.
# 4. Requires risk_result.approved is True.
# 5. Requires validation_result.approved is True.
# 6. Preserves explicit BUY direction before ranking.
# 7. Requires explicit BUY direction after ranking.
# 8. Rejects symbols not approved before ranking.
# 9. Extracts RankingResult.ranked_signals.
# 10. Uses RankedSignal.classification.
# 11. Preserves duplicate protection and maximum three signals.
#
# Test Status:
# - Static review: completed.
# - Automated tests: NOT RUN.
# - Full integration: NOT VERIFIED.
