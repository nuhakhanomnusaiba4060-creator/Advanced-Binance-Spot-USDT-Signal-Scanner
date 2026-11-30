
"""
File: test_pipeline_adapters.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0
Python: 3.11+

Purpose:
    Unit tests for pipeline_adapters.py.

Test policy:
    - Fake services only.
    - No Binance network requests.
    - No Telegram messages.
    - No order execution.
    - No real trading.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from pipeline_adapters import (
    ADAPTER_VERSION,
    APPROVED_SIGNAL_TYPES,
    REQUIRED_STAGES,
    PipelineAdapter,
    PipelineAdapterError,
    PipelineServices,
    build_stage_handlers,
    require_symbol,
)


# ---------------------------------------------------------------------
# Fake project services
# ---------------------------------------------------------------------

def make_candles(count: int = 5) -> list[dict]:
    return [
        {
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": 101.0 + index,
            "volume": 1000.0,
        }
        for index in range(count)
    ]


class FakeMarketData:
    def __init__(self):
        self.tickers = [
            {"symbol": "BTCUSDT", "last_price": 60000.0},
            {"symbol": "ETHUSDT", "last_price": 3000.0},
            {"symbol": "ABC BTC", "last_price": 1.0},
        ]

        self.snapshots = {
            "BTCUSDT": {"symbol": "BTCUSDT", "last_price": 60000.0},
            "ETHUSDT": {"symbol": "ETHUSDT", "last_price": 3000.0},
        }

    def get_all_market_tickers(self):
        return self.tickers

    def get_market_snapshot(self, symbol):
        return self.snapshots.get(symbol)

    def get_klines(
        self,
        symbol,
        interval,
        limit=300,
        closed_only=True,
        current_time_ms=None,
    ):
        assert closed_only is True
        return make_candles()


class FakeCoinSelector:
    def __init__(self, result=None):
        self.result = result or [
            {"symbol": "ETHUSDT"},
            {"symbol": "BTCUSDT"},
            {"symbol": "INVALIDBTC"},
        ]

    def select_market_candidates(self, max_candidates=None):
        if max_candidates is None:
            return self.result
        return self.result[:max_candidates]


class FakeMarketFilter:
    def filter_candidates(self, candidates, snapshots_by_symbol=None):
        return [
            candidate
            for candidate in candidates
            if candidate["symbol"] in snapshots_by_symbol
        ]


class FakeBTCRegimeEngine:
    def analyze(self, candles_by_timeframe):
        return {
            "regime": "BULLISH",
            "allow_new_longs": True,
            "confidence": 80,
        }


class FakeTechnicalEngine:
    def analyze(self, candles, symbol="UNKNOWN", timeframe="UNKNOWN"):
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "available": True,
            "rsi14": 55,
        }


class FakeStructureEngine:
    def analyze(self, candles, symbol="UNKNOWN", timeframe="UNKNOWN"):
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "available": True,
        }


class FakeVolumeEngine:
    def analyze(
        self,
        candles,
        symbol="UNKNOWN",
        timeframe="UNKNOWN",
        price_change_percent=None,
    ):
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "available": True,
            "rvol": 1.5,
        }


class FakeOrderBookEngine:
    def get_order_book(self, symbol, limit=None):
        return {
            "symbol": symbol,
            "bids": [[100.0, 10.0]],
            "asks": [[101.0, 10.0]],
        }

    def analyze(self, snapshot):
        return {"valid": True}


class FakeLiquidityEngine:
    def analyze(
        self,
        orderbook,
        symbol="UNKNOWN",
        reference_price=None,
        trade_notional_usdt=None,
        now_seconds=None,
    ):
        return {
            "symbol": symbol,
            "valid": True,
            "liquidity_score": 80,
        }


class FakeFundamentalEngine:
    def analyze(self, data, now=None):
        return {
            "symbol": data.get("symbol"),
            "valid": True,
            "fundamental_score": 80,
        }


class FakeScoringEngine:
    def analyze(self, layer_scores, gates=None):
        return {
            "approved": True,
            "total_score": sum(layer_scores.values()) / 7,
        }


class FakeEntryEngine:
    def __init__(self, valid=True):
        self.valid = valid

    def analyze(
        self,
        symbol,
        candles,
        current_price,
        technical=None,
        structure=None,
        timeframe="15m",
    ):
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "valid": self.valid,
            "entry_price": 100.0 if self.valid else None,
            "stop_loss": 98.0,
            "target_1": 103.0,
            "target_2": 105.0,
            "target_3": 108.0,
        }


class FakeRiskManager:
    def analyze(self, signal, capital_usdt, minimum_net_rr=None):
        return {
            "approved": True,
            "net_rr_t2": 2.0,
            "risk_percent": 1.0,
        }


class FakeSignalValidator:
    def validate(self, **kwargs):
        return {
            "valid": True,
            "approved": True,
        }


class FakeSignalRanker:
    def __init__(self, result=None):
        self.result = result

    def rank(self, candidates, max_signals=None):
        result = self.result if self.result is not None else candidates
        return result[:max_signals]


# ---------------------------------------------------------------------
# Callback fixtures
# ---------------------------------------------------------------------

REQUIRED_LAYER_KEYS = {
    "btc_regime",
    "technical_structure",
    "volume_momentum",
    "liquidity_orderflow",
    "entry_quality",
    "risk_reward",
    "fundamental",
}


def fundamental_data_builder(**kwargs):
    return {
        "symbol": kwargs["symbol"],
        "project_name": kwargs["symbol"],
        "data_timestamp": "2026-01-01T00:00:00Z",
        "metrics": {},
    }


def risk_input_builder(**kwargs):
    return {
        "symbol": kwargs["analysis"]["symbol"],
        "direction": "BUY",
        "entry_price": 100.0,
        "stop_loss": 98.0,
        "target_2": 105.0,
    }


def layer_score_builder(**kwargs):
    return {
        name: 80
        for name in REQUIRED_LAYER_KEYS
    }


def validation_candidate_builder(**kwargs):
    item = kwargs["item"]

    return {
        "symbol": item["symbol"],
        "direction": "BUY",
        "signal_type": "STRONG BUY",
    }


def validation_result_checker(result):
    return result.get("valid") is True and result.get("approved") is True


def ranking_candidate_builder(**kwargs):
    item = kwargs["item"]

    return {
        "symbol": item["symbol"],
        "direction": "BUY",
        "signal_type": "STRONG BUY",
        "score": 80,
        "entry_price": 100.0,
        "stop_loss": 98.0,
    }


def make_services(**overrides) -> PipelineServices:
    values = {
        "market_data": FakeMarketData(),
        "coin_selector": FakeCoinSelector(),
        "market_filter": FakeMarketFilter(),
        "btc_regime_engine": FakeBTCRegimeEngine(),
        "technical_engine": FakeTechnicalEngine(),
        "structure_engine": FakeStructureEngine(),
        "volume_engine": FakeVolumeEngine(),
        "orderbook_engine": FakeOrderBookEngine(),
        "liquidity_engine": FakeLiquidityEngine(),
        "fundamental_engine": FakeFundamentalEngine(),
        "scoring_engine": FakeScoringEngine(),
        "entry_engine": FakeEntryEngine(),
        "risk_manager": FakeRiskManager(),
        "signal_validator": FakeSignalValidator(),
        "signal_ranker": FakeSignalRanker(),

        "candidate_extractor": None,
        "filtered_candidate_extractor": None,
        "ranked_signal_extractor": None,

        "fundamental_data_builder": fundamental_data_builder,
        "risk_input_builder": risk_input_builder,
        "layer_score_builder": layer_score_builder,
        "validation_candidate_builder": validation_candidate_builder,
        "validation_result_checker": validation_result_checker,
        "ranking_candidate_builder": ranking_candidate_builder,

        "snapshots_builder": None,

        "btc_timeframes": ("15m", "1h", "4h"),
        "analysis_timeframes": ("15m", "1h"),
        "max_candidates": None,
        "max_signals": 3,
        "minimum_net_rr": 1.5,
    }

    values.update(overrides)
    return PipelineServices(**values)


def make_adapter(**overrides) -> PipelineAdapter:
    return PipelineAdapter(services=make_services(**overrides))


def make_analysis_item(symbol="ETHUSDT", timeframe="15m"):
    candles = make_candles()

    analysis = {
        "symbol": symbol,
        "timeframe": timeframe,
        "candidate": {"symbol": symbol},
        "snapshot": {"symbol": symbol, "last_price": 105.0},
        "candles": candles,
        "current_price": 105.0,
        "technical": {"available": True},
        "structure": {"available": True},
        "volume": {"available": True},
        "orderbook_snapshot": {"symbol": symbol},
        "orderbook_analysis": {"valid": True},
        "liquidity": {"valid": True},
        "fundamental": {"valid": True},
    }

    return {
        "symbol": symbol,
        "candidate": {"symbol": symbol},
        "timeframes": {timeframe: analysis},
    }


def make_risk_item(symbol="ETHUSDT"):
    analysis = make_analysis_item(symbol)["timeframes"]["15m"]

    return {
        "symbol": symbol,
        "timeframe": "15m",
        "candidate": {"symbol": symbol},
        "analysis": analysis,
        "entry_plan": {
            "symbol": symbol,
            "valid": True,
            "entry_price": 100.0,
            "stop_loss": 98.0,
        },
        "risk_input": {"symbol": symbol},
        "risk_result": {
            "approved": True,
            "net_rr_t2": 2.0,
            "risk_percent": 1.0,
        },
    }


# ---------------------------------------------------------------------
# General and configuration tests
# ---------------------------------------------------------------------

def test_adapter_version_is_defined():
    assert ADAPTER_VERSION == "1.0.0"


def test_all_nine_required_stages_are_registered():
    adapter = make_adapter()
    handlers = adapter.build_stage_handlers()

    assert tuple(handlers.keys()) == REQUIRED_STAGES
    assert len(handlers) == 9
    assert all(callable(handler) for handler in handlers.values())


def test_public_factory_returns_all_handlers():
    handlers = build_stage_handlers(make_services())

    assert set(handlers) == set(REQUIRED_STAGES)


def test_max_signals_cannot_exceed_three():
    with pytest.raises(ValueError):
        make_adapter(max_signals=4)


def test_max_signals_cannot_be_zero():
    with pytest.raises(ValueError):
        make_adapter(max_signals=0)


# ---------------------------------------------------------------------
# Symbol and market-data safety tests
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "symbol",
    [
        "ETHUSDT",
        "BTCUSDT",
        "SOLUSDT",
    ],
)
def test_valid_usdt_symbols_are_accepted(symbol):
    assert require_symbol({"symbol": symbol}) == symbol


@pytest.mark.parametrize(
    "symbol",
    [
        "ETHBTC",
        "BTCUSD",
        "BTCUSDC",
        "ABC",
        "",
    ],
)
def test_non_usdt_or_invalid_symbols_are_rejected(symbol):
    with pytest.raises(PipelineAdapterError):
        require_symbol({"symbol": symbol})


def test_boolean_is_not_valid_candle_close():
    with pytest.raises(PipelineAdapterError):
        from pipeline_adapters import candle_close
        candle_close({"close": True})


def test_zero_candle_close_is_rejected():
    with pytest.raises(PipelineAdapterError):
        from pipeline_adapters import candle_close
        candle_close({"close": 0})


def test_market_fetch_uses_closed_candles():
    adapter = make_adapter()
    result = adapter.fetch_market({})

    assert "market_data" in result

    market = result["market_data"]

    assert "BTCUSDT" in market["snapshots_by_symbol"]
    assert "ETHUSDT" in market["snapshots_by_symbol"]

    assert set(market["btc_candles_by_timeframe"]) == {
        "15m",
        "1h",
        "4h",
    }


def test_market_fetch_fails_when_tickers_are_empty():
    services = make_services()
    services.market_data.tickers = []

    adapter = PipelineAdapter(services)

    with pytest.raises(PipelineAdapterError):
        adapter.fetch_market({})


# ---------------------------------------------------------------------
# Stage 2 and 3 tests
# ---------------------------------------------------------------------

def test_coin_selection_rejects_non_usdt_pairs():
    adapter = make_adapter()

    result = adapter.select_coins({
        "market_data": {
            "snapshots_by_symbol": {},
        }
    })

    symbols = [
        item["symbol"]
        for item in result["selected_candidates"]
    ]

    assert "ETHUSDT" in symbols
    assert "BTCUSDT" in symbols
    assert "INVALIDBTC" not in symbols


def test_coin_selection_requires_market_data_context():
    adapter = make_adapter()

    with pytest.raises(PipelineAdapterError):
        adapter.select_coins({})


def test_market_filter_uses_snapshot_mapping():
    adapter = make_adapter()

    result = adapter.filter_market({
        "selected_candidates": [
            {"symbol": "ETHUSDT"},
            {"symbol": "UNKNOWNUSDT"},
        ],
        "market_data": {
            "snapshots_by_symbol": {
                "ETHUSDT": {"symbol": "ETHUSDT"},
            }
        },
    })

    assert result["filtered_candidates"] == [
        {"symbol": "ETHUSDT"}
    ]


# ---------------------------------------------------------------------
# Stage 4 and 5 tests
# ---------------------------------------------------------------------

def test_btc_regime_analysis_returns_result():
    adapter = make_adapter()

    result = adapter.analyze_btc({
        "market_data": {
            "btc_candles_by_timeframe": {
                "15m": make_candles(),
                "1h": make_candles(),
                "4h": make_candles(),
            }
        }
    })

    assert result["btc_regime"]["regime"] == "BULLISH"


def test_btc_analysis_fails_when_timeframe_is_missing():
    adapter = make_adapter()

    with pytest.raises(PipelineAdapterError):
        adapter.analyze_btc({
            "market_data": {
                "btc_candles_by_timeframe": {
                    "15m": make_candles(),
                }
            }
        })


def test_candidate_analysis_runs_all_required_engines():
    adapter = make_adapter()

    result = adapter.analyze_candidates({
        "filtered_candidates": [
            {"symbol": "ETHUSDT"},
        ],
        "market_data": {
            "snapshots_by_symbol": {
                "ETHUSDT": {
                    "symbol": "ETHUSDT",
                    "last_price": 3000.0,
                }
            }
        },
    })

    assert len(result["analysis_results"]) == 1

    timeframes = result["analysis_results"][0]["timeframes"]

    assert "15m" in timeframes
    assert "1h" in timeframes

    for analysis in timeframes.values():
        assert analysis["technical"]["available"] is True
        assert analysis["structure"]["available"] is True
        assert analysis["volume"]["available"] is True
        assert analysis["liquidity"]["valid"] is True
        assert analysis["fundamental"]["valid"] is True


def test_candidate_analysis_fails_without_fundamental_builder():
    adapter = make_adapter(fundamental_data_builder=None)

    with pytest.raises(PipelineAdapterError):
        adapter.analyze_candidates({
            "filtered_candidates": [
                {"symbol": "ETHUSDT"},
            ],
            "market_data": {
                "snapshots_by_symbol": {
                    "ETHUSDT": {
                        "symbol": "ETHUSDT",
                        "last_price": 3000.0,
                    }
                }
            },
        })


# ---------------------------------------------------------------------
# Stage 6 and 7 tests
# ---------------------------------------------------------------------

def test_entry_stage_rejects_invalid_entry_plan():
    adapter = make_adapter(
        entry_engine=FakeEntryEngine(valid=False)
    )

    result = adapter.build_entries({
        "analysis_results": [
            make_analysis_item(),
        ]
    })

    assert result["entry_plans"] == []


def test_entry_stage_accepts_valid_entry_plan():
    adapter = make_adapter()

    result = adapter.build_entries({
        "analysis_results": [
            make_analysis_item(),
        ]
    })

    assert len(result["entry_plans"]) == 1
    assert result["entry_plans"][0]["entry_plan"]["entry_price"] == 100.0


def test_risk_stage_requires_positive_capital():
    adapter = make_adapter()

    with pytest.raises(PipelineAdapterError):
        adapter.calculate_risk({
            "entry_plans": [
                {
                    "symbol": "ETHUSDT",
                    "entry_plan": {"valid": True},
                    "analysis": make_analysis_item()["timeframes"]["15m"],
                    "candidate": {"symbol": "ETHUSDT"},
                }
            ],
            "capital_usdt": 0,
        })


def test_risk_stage_requires_risk_input_builder():
    adapter = make_adapter(risk_input_builder=None)

    with pytest.raises(PipelineAdapterError):
        adapter.calculate_risk({
            "entry_plans": [
                {
                    "symbol": "ETHUSDT",
                    "entry_plan": {"valid": True},
                    "analysis": make_analysis_item()["timeframes"]["15m"],
                    "candidate": {"symbol": "ETHUSDT"},
                }
            ],
            "capital_usdt": 100,
        })


def test_risk_stage_returns_risk_result():
    adapter = make_adapter()

    result = adapter.calculate_risk({
        "entry_plans": [
            {
                "symbol": "ETHUSDT",
                "timeframe": "15m",
                "candidate": {"symbol": "ETHUSDT"},
                "entry_plan": {"valid": True},
                "analysis": make_analysis_item()["timeframes"]["15m"],
            }
        ],
        "capital_usdt": 100,
    })

    assert len(result["risk_results"]) == 1
    assert result["risk_results"][0]["risk_result"]["net_rr_t2"] == 2.0


# ---------------------------------------------------------------------
# Stage 8 scoring and validation tests
# ---------------------------------------------------------------------

def test_validation_requires_all_seven_scoring_layers():
    def incomplete_score_builder(**kwargs):
        return {
            "btc_regime": 80,
            "technical_structure": 80,
        }

    adapter = make_adapter(
        layer_score_builder=incomplete_score_builder
    )

    with pytest.raises(PipelineAdapterError):
        adapter.validate_signals({
            "btc_regime": {"allow_new_longs": True},
            "risk_results": [
                make_risk_item(),
            ],
        })


def test_validation_rejects_score_above_100():
    def invalid_score_builder(**kwargs):
        scores = {
            name: 80
            for name in REQUIRED_LAYER_KEYS
        }
        scores["fundamental"] = 101
        return scores

    adapter = make_adapter(
        layer_score_builder=invalid_score_builder
    )

    with pytest.raises(PipelineAdapterError):
        adapter.validate_signals({
            "btc_regime": {"allow_new_longs": True},
            "risk_results": [
                make_risk_item(),
            ],
        })


def test_validation_rejects_boolean_score():
    def invalid_score_builder(**kwargs):
        scores = {
            name: 80
            for name in REQUIRED_LAYER_KEYS
        }
        scores["fundamental"] = True
        return scores

    adapter = make_adapter(
        layer_score_builder=invalid_score_builder
    )

    with pytest.raises(PipelineAdapterError):
        adapter.validate_signals({
            "btc_regime": {"allow_new_longs": True},
            "risk_results": [
                make_risk_item(),
            ],
        })


def test_validation_accepts_valid_candidate():
    adapter = make_adapter()

    result = adapter.validate_signals({
        "btc_regime": {"allow_new_longs": True},
        "risk_results": [
            make_risk_item(),
        ],
    })

    assert len(result["validated_signals"]) == 1


def test_validation_rejects_failed_validator_result():
    class RejectingValidator:
        def validate(self, **kwargs):
            return {
                "valid": False,
                "approved": False,
            }

    adapter = make_adapter(
        signal_validator=RejectingValidator()
    )

    result = adapter.validate_signals({
        "btc_regime": {"allow_new_longs": True},
        "risk_results": [
            make_risk_item(),
        ],
    })

    assert result["validated_signals"] == []


# ---------------------------------------------------------------------
# Stage 9 ranking and final safety tests
# ---------------------------------------------------------------------

def test_rank_stage_accepts_only_approved_buy_signals():
    adapter = make_adapter()

    result = adapter.rank_signals({
        "validated_signals": [
            make_risk_item("ETHUSDT"),
        ]
    })

    assert len(result["ranked_signals"]) == 1

    signal = result["ranked_signals"][0]

    assert signal["direction"] == "BUY"
    assert signal["signal_type"] in APPROVED_SIGNAL_TYPES


def test_rank_stage_rejects_long_direction():
    def long_candidate_builder(**kwargs):
        return {
            "symbol": "ETHUSDT",
            "direction": "LONG",
            "signal_type": "STRONG BUY",
        }

    adapter = make_adapter(
        ranking_candidate_builder=long_candidate_builder
    )

    result = adapter.rank_signals({
        "validated_signals": [
            make_risk_item(),
        ]
    })

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_unapproved_signal_type():
    def weak_candidate_builder(**kwargs):
        return {
            "symbol": "ETHUSDT",
            "direction": "BUY",
            "signal_type": "BUY",
        }

    adapter = make_adapter(
        ranking_candidate_builder=weak_candidate_builder
    )

    result = adapter.rank_signals({
        "validated_signals": [
            make_risk_item(),
        ]
    })

    assert result["ranked_signals"] == []


def test_rank_stage_removes_duplicate_symbols():
    duplicate = {
        "symbol": "ETHUSDT",
        "direction": "BUY",
        "signal_type": "STRONG BUY",
    }

    adapter = make_adapter(
        signal_ranker=FakeSignalRanker(
            result=[duplicate, duplicate]
        )
    )

    result = adapter.rank_signals({
        "validated_signals": [
            make_risk_item(),
            make_risk_item(),
        ]
    })

    symbols = [
        item["symbol"]
        for item in result["ranked_signals"]
    ]

    assert symbols == ["ETHUSDT"]


def test_rank_stage_respects_maximum_three_signals():
    services = make_services(
        max_signals=3,
        signal_ranker=FakeSignalRanker(),
    )

    adapter = PipelineAdapter(services)

    validated = [
        make_risk_item("AAAUSDT"),
        make_risk_item("BBBUSDT"),
        make_risk_item("CCCUSDT"),
        make_risk_item("DDDUSDT"),
    ]

    result = adapter.rank_signals({
        "validated_signals": validated,
    })

    assert len(result["ranked_signals"]) <= 3


def test_empty_validated_signals_produce_empty_ranking():
    adapter = make_adapter()

    result = adapter.rank_signals({
        "validated_signals": [],
    })

    assert result["ranked_signals"] == []
