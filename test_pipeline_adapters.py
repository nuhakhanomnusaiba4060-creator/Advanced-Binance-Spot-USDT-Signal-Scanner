
from types import SimpleNamespace

import pytest

from pipeline_adapters import (
    ADAPTER_VERSION,
    PipelineAdapters,
    PipelineServices,
)


def make_analysis_item(symbol="ETHUSDT"):
    return {
        "symbol": symbol,
        "timeframes": {
            "15m": {
                "symbol": symbol,
                "timeframe": "15m",
                "liquidity": {
                    "valid": True,
                    "liquidity_score": 80,
                },
            }
        },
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
            "target_1": 103.0,
            "target_2": 105.0,
            "target_3": 108.0,
        },
        "risk_input": {"symbol": symbol},
        "risk_result": {
            "approved": True,
            "net_rr_t2": 2.0,
            "risk_percent": 1.0,
        },
        "validation_result": {
            "valid": True,
            "approved": True,
        },
        "scoring": {
            "approved": True,
            "total_score": 80,
        },
        "layer_scores": {
            "market": 80,
            "technical": 80,
            "momentum": 80,
            "volume": 80,
            "liquidity": 80,
            "risk": 80,
            "validation": 80,
        },
    }


class FakeSignalRanker:

    def __init__(self, result=None):
        self.result = result

    def rank(self, candidates, max_signals=None):
        if self.result is None:
            ranked = [
                {
                    **candidate,
                    "classification": candidate.get(
                        "signal_type", "STRONG BUY"
                    ),
                }
                for candidate in candidates
            ]
        else:
            ranked = list(self.result)

        if max_signals is not None:
            ranked = ranked[:max_signals]

        return SimpleNamespace(ranked_signals=ranked)


def make_adapter(ranker=None):
    services = SimpleNamespace(
        signal_ranker=ranker or FakeSignalRanker(),
        ranking_candidate_builder=lambda item: {
            "symbol": item["symbol"],
            "direction": "BUY",
            "signal_type": "STRONG BUY",
            "score": 80,
            "entry_price": 100.0,
            "stop_loss": 98.0,
        },
    )

    return PipelineAdapters(
        services=services,
    )


def test_adapter_version_is_defined():
    assert ADAPTER_VERSION == "1.0.2"


def test_rank_stage_accepts_only_approved_buy_signals():
    adapter = make_adapter()

    result = adapter.rank_signals(
        [make_risk_item("ETHUSDT")],
        max_signals=3,
    )

    assert len(result) == 1
    assert result[0]["symbol"] == "ETHUSDT"


def test_rank_stage_removes_duplicate_symbols():
    duplicate = {
        "symbol": "ETHUSDT",
        "classification": "STRONG BUY",
    }

    adapter = make_adapter(
        FakeSignalRanker(result=[duplicate, duplicate])
    )

    result = adapter.rank_signals(
        [
            make_risk_item("ETHUSDT"),
            make_risk_item("ETHUSDT"),
        ],
        max_signals=3,
    )

    symbols = [item["symbol"] for item in result]

    assert symbols == ["ETHUSDT"]


def test_rank_stage_rejects_unapproved_risk():
    item = make_risk_item()
    item["risk_result"]["approved"] = False

    adapter = make_adapter()

    result = adapter.rank_signals([item], max_signals=3)

    assert result == []


def test_rank_stage_rejects_unvalidated_candidate():
    item = make_risk_item()
    item["validation_result"]["approved"] = False

    adapter = make_adapter()

    result = adapter.rank_signals([item], max_signals=3)

    assert result == []


def test_rank_stage_rejects_non_buy_candidate():
    adapter = make_adapter()

    item = make_risk_item()
    item["candidate"]["direction"] = "SELL"

    result = adapter.rank_signals([item], max_signals=3)

    assert result == []


def test_rank_stage_rejects_non_usdt_symbol():
    adapter = make_adapter()

    result = adapter.rank_signals(
        [make_risk_item("ETHBTC")],
        max_signals=3,
    )

    assert result == []
