
"""
File: test_pipeline_scanner_contract.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0
Python: 3.11+

End-to-end contract tests:
PipelineServices -> PipelineAdapter -> Scanner

No live API calls and no trade execution.
"""

from types import SimpleNamespace

import pytest

from scanner import Scanner
from pipeline_adapters import (
    PipelineServices,
    PipelineAdapter,
    build_stage_handlers,
)


class FakeMarketData:

    def get_all_market_tickers(self):
        return [
            {"symbol": "BTCUSDT"},
            {"symbol": "ETHUSDT"},
        ]

    def get_klines(
        self,
        symbol,
        timeframe,
        limit=300,
        closed_only=True,
    ):
        assert closed_only is True
        return [
            {"close": 100.0},
            {"close": 101.0},
        ]

    def get_market_snapshot(self, symbol):
        return {
            "symbol": symbol,
            "last_price": 101.0,
        }


class FakeCoinSelector:

    def select_market_candidates(self, max_candidates=None):
        return [
            {"symbol": "ETHUSDT"},
        ]


class FakeMarketFilter:

    def filter_candidates(
        self,
        candidates,
        snapshots_by_symbol=None,
    ):
        return candidates


class FakeBTCRegime:

    def analyze(self, candles):
        return SimpleNamespace(
            regime="NEUTRAL",
            allow_new_longs=True,
        )


class FakeAnalysisEngine:

    def analyze(self, *args, **kwargs):
        return SimpleNamespace(score=80)


class FakeOrderbookEngine:

    def get_order_book(self, symbol):
        return {
            "symbol": symbol,
            "bids": [[100.0, 10.0]],
            "asks": [[101.0, 10.0]],
        }

    def analyze(self, snapshot):
        return SimpleNamespace(score=80)


class FakeLiquidityEngine:

    def analyze(self, *args, **kwargs):
        return SimpleNamespace(score=80)


class FakeFundamentalEngine:

    def analyze(self, data):
        return SimpleNamespace(score=80)


class FakeEntryEngine:

    def analyze(self, **kwargs):
        return SimpleNamespace(
            valid=True,
            entry_price=101.0,
        )


class FakeRiskManager:

    def analyze(
        self,
        signal_input,
        capital_usdt,
        minimum_net_rr=None,
    ):
        assert capital_usdt > 0

        return SimpleNamespace(
            valid=True,
            net_rr_t2=2.0,
        )


class FakeScoringEngine:

    def analyze(self, layer_scores):
        return SimpleNamespace(
            total_score=sum(layer_scores.values()) / 7
        )


class FakeSignalValidator:

    def validate(self, **kwargs):
        return SimpleNamespace(valid=True)


class FakeSignalRanker:

    def rank(self, candidates, max_signals=3):
        return candidates[:max_signals]


def build_services():

    return PipelineServices(
        market_data=FakeMarketData(),
        coin_selector=FakeCoinSelector(),
        market_filter=FakeMarketFilter(),
        btc_regime_engine=FakeBTCRegime(),

        technical_engine=FakeAnalysisEngine(),
        structure_engine=FakeAnalysisEngine(),
        volume_engine=FakeAnalysisEngine(),
        orderbook_engine=FakeOrderbookEngine(),
        liquidity_engine=FakeLiquidityEngine(),
        fundamental_engine=FakeFundamentalEngine(),

        scoring_engine=FakeScoringEngine(),
        entry_engine=FakeEntryEngine(),
        risk_manager=FakeRiskManager(),
        signal_validator=FakeSignalValidator(),
        signal_ranker=FakeSignalRanker(),

        fundamental_data_builder=lambda **kwargs: {
            "symbol": kwargs["symbol"],
        },

        risk_input_builder=lambda **kwargs: {
            "entry_plan": kwargs["entry_plan"],
        },

        layer_score_builder=lambda **kwargs: {
            "btc_regime": 80,
            "technical_structure": 80,
            "volume_momentum": 80,
            "liquidity_orderflow": 80,
            "entry_quality": 80,
            "risk_reward": 80,
            "fundamental": 80,
        },

        validation_candidate_builder=lambda **kwargs: {
            "symbol": kwargs["item"]["symbol"],
        },

        validation_result_checker=lambda result: (
            result.valid is True
        ),

        ranking_candidate_builder=lambda **kwargs: {
            "symbol": kwargs["item"]["symbol"],
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        },

        max_signals=3,
        analysis_timeframes=("15m", "1h"),
        btc_timeframes=("15m", "1h", "4h"),
    )


def build_scanner(services=None):

    services = services or build_services()

    handlers = build_stage_handlers(services)

    return Scanner(
        stage_handlers=handlers,
        max_signals=3,
    )


def test_adapter_builds_all_nine_scanner_handlers():

    handlers = build_stage_handlers(build_services())

    assert len(handlers) == 9

    assert tuple(handlers.keys()) == Scanner.REQUIRED_STAGES


def test_pipeline_adapter_and_scanner_complete_end_to_end():

    scanner = build_scanner()

    result = scanner.scan_once(
        initial_context={
            "capital_usdt": 100.0,
        }
    )

    assert result.success is True
    assert result.status == "COMPLETED"
    assert len(result.stages) == 9
    assert all(stage.success for stage in result.stages)

    assert len(result.final_signals) == 1

    signal = result.final_signals[0]

    assert signal["symbol"] == "ETHUSDT"
    assert signal["direction"] == "BUY"
    assert signal["signal_type"] == "STRONG BUY"


def test_pipeline_fails_closed_without_capital():

    scanner = build_scanner()

    result = scanner.scan_once()

    assert result.success is False
    assert result.status == "FAILED"

    assert any(
        "capital_usdt" in error
        for error in result.errors
    )

    assert len(result.stages) == 7


def test_pipeline_rejects_non_usdt_candidates():

    services = build_services()

    services.coin_selector.select_market_candidates = (
        lambda max_candidates=None: [
            {"symbol": "ETHBTC"},
        ]
    )

    scanner = build_scanner(services)

    result = scanner.scan_once(
        initial_context={
            "capital_usdt": 100.0,
        }
    )

    assert result.success is True
    assert result.final_signals == []
    assert result.status == "NO_APPROVED_SIGNALS"


def test_pipeline_rejects_unapproved_ranking_direction():

    services = build_services()

    services.ranking_candidate_builder = lambda **kwargs: {
        "symbol": "ETHUSDT",
        "direction": "LONG",
        "signal_type": "STRONG BUY",
    }

    scanner = build_scanner(services)

    result = scanner.scan_once(
        initial_context={
            "capital_usdt": 100.0,
        }
    )

    assert result.success is True
    assert result.final_signals == []
    assert result.status == "NO_APPROVED_SIGNALS"


def test_pipeline_rejects_unapproved_signal_type():

    services = build_services()

    services.ranking_candidate_builder = lambda **kwargs: {
        "symbol": "ETHUSDT",
        "direction": "BUY",
        "signal_type": "WEAK BUY",
    }

    scanner = build_scanner(services)

    result = scanner.scan_once(
        initial_context={
            "capital_usdt": 100.0,
        }
    )

    assert result.success is True
    assert result.final_signals == []
    assert result.status == "NO_APPROVED_SIGNALS"


def test_pipeline_never_exceeds_three_signals():

    services = build_services()

    services.coin_selector.select_market_candidates = (
        lambda max_candidates=None: [
            {"symbol": "ETHUSDT"},
            {"symbol": "BTCUSDT"},
        ]
    )

    scanner = build_scanner(services)

    result = scanner.scan_once(
        initial_context={
            "capital_usdt": 100.0,
        }
    )

    assert result.success is True
    assert len(result.final_signals) <= 3


def test_pipeline_uses_closed_candles_only():

    services = build_services()

    original = services.market_data.get_klines
    observed = []

    def checked_get_klines(
        symbol,
        timeframe,
        limit=300,
        closed_only=True,
    ):
        observed.append(closed_only)

        return original(
            symbol,
            timeframe,
            limit=limit,
            closed_only=closed_only,
        )

    services.market_data.get_klines = checked_get_klines

    scanner = build_scanner(services)

    result = scanner.scan_once(
        initial_context={
            "capital_usdt": 100.0,
        }
    )

    assert result.success is True
    assert observed
    assert all(value is True for value in observed)


def test_pipeline_does_not_execute_orders():

    services = build_services()

    assert not hasattr(services, "place_order")
    assert not hasattr(services, "create_order")
    assert not hasattr(services, "execute_trade")
