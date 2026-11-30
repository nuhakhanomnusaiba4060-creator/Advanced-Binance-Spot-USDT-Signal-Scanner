
"""
File: tests/test_pipeline_adapters.py
System: Binance Spot Smart Signal Scanner V4
Test Target: pipeline_adapters.py v1.0.2
Python: 3.11+

Purpose:
Test the actual PipelineAdapter public API and its
nine-stage handler contract.

Safety:
- Binance Spot USDT only.
- BUY only.
- No Futures / Margin.
- No order execution.
"""

from types import SimpleNamespace

import pytest

from pipeline_adapters import (
    ADAPTER_VERSION,
    APPROVED_SIGNAL_TYPES,
    REQUIRED_STAGES,
    PipelineAdapter,
    PipelineAdapterError,
    PipelineServices,
    build_stage_handlers,
    extract_ranked_collection,
    normalize_text,
    require_symbol,
)


# ============================================================
# FAKE SERVICES
# ============================================================

class FakeService:
    """Placeholder for engines not directly used in these tests."""


class FakeSignalRanker:
    """Fake ranker following RankingResult.ranked_signals."""

    def __init__(self, result=None):
        self.result = result
        self.calls = []

    def rank(self, candidates, max_signals=3):
        self.calls.append({
            "candidates": list(candidates),
            "max_signals": max_signals,
        })

        if self.result is not None:
            return self.result

        ranked = []

        for candidate in candidates:
            ranked.append({
                "symbol": candidate["symbol"],
                "direction": "BUY",
                "classification": candidate.get(
                    "signal_type"
                ),
            })

        return SimpleNamespace(
            ranked_signals=ranked[:max_signals]
        )


# ============================================================
# FIXTURES
# ============================================================

def make_services(
    ranker=None,
    max_signals=3,
    candidate_builder=None,
    ranked_signal_extractor=None,
):
    if ranker is None:
        ranker = FakeSignalRanker()

    if candidate_builder is None:
        candidate_builder = (
            lambda item, context: {
                "symbol": item["symbol"],
                "direction": "BUY",
                "signal_type": "STRONG BUY",
            }
        )

    return PipelineServices(
        market_data=FakeService(),
        coin_selector=FakeService(),
        market_filter=FakeService(),
        btc_regime_engine=FakeService(),

        technical_engine=FakeService(),
        structure_engine=FakeService(),
        volume_engine=FakeService(),
        orderbook_engine=FakeService(),
        liquidity_engine=FakeService(),
        fundamental_engine=FakeService(),

        scoring_engine=FakeService(),
        entry_engine=FakeService(),
        risk_manager=FakeService(),
        signal_validator=FakeService(),
        signal_ranker=ranker,

        ranking_candidate_builder=candidate_builder,
        ranked_signal_extractor=ranked_signal_extractor,

        max_signals=max_signals,
        btc_timeframes=("15m", "1h", "4h"),
        analysis_timeframes=("15m", "1h"),
    )


def make_adapter(**kwargs):
    services = make_services(**kwargs)
    return PipelineAdapter(services=services)


def make_validated_item(
    symbol="BTCUSDT",
    validation_approved=True,
    risk_approved=True,
):
    return {
        "symbol": symbol,

        "validation_result": {
            "approved": validation_approved,
            "valid": validation_approved,
        },

        "risk_result": {
            "approved": risk_approved,
            "net_rr_t2": 2.0,
            "risk_percent": 1.0,
        },

        "scoring": {
            "total_score": 80,
        },

        "entry_plan": {
            "entry_price": 100.0,
            "stop_loss": 98.0,
            "target_1": 102.0,
            "target_2": 104.0,
            "target_3": 106.0,
        },

        "analysis": {
            "liquidity": {
                "score": 80,
            },
        },
    }


def run_rank_stage(adapter, items):
    return adapter.rank_signals({
        "validated_signals": items,
    })


# ============================================================
# VERSION AND PUBLIC API TESTS
# ============================================================

def test_adapter_version():
    assert ADAPTER_VERSION == "1.0.2"


def test_required_stages_contains_nine_stages():
    assert len(REQUIRED_STAGES) == 9

    assert REQUIRED_STAGES == (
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


def test_adapter_exposes_all_required_stage_methods():
    adapter = make_adapter()

    for stage in REQUIRED_STAGES:
        assert callable(getattr(adapter, stage, None))


def test_build_stage_handlers_preserves_stage_order():
    adapter = make_adapter()

    handlers = adapter.build_stage_handlers()

    assert tuple(handlers.keys()) == REQUIRED_STAGES

    for stage in REQUIRED_STAGES:
        assert callable(handlers[stage])


def test_public_handler_factory():
    services = make_services()

    handlers = build_stage_handlers(services)

    assert tuple(handlers.keys()) == REQUIRED_STAGES


# ============================================================
# CONFIGURATION SAFETY TESTS
# ============================================================

@pytest.mark.parametrize(
    "max_signals",
    [0, -1, 4, 100, True, 1.5],
)
def test_invalid_max_signals_rejected(max_signals):
    services = make_services(max_signals=max_signals)

    with pytest.raises(ValueError):
        PipelineAdapter(services=services)


def test_max_signals_one_is_allowed():
    adapter = make_adapter(max_signals=1)

    assert adapter.services.max_signals == 1


def test_max_signals_three_is_allowed():
    adapter = make_adapter(max_signals=3)

    assert adapter.services.max_signals == 3


def test_non_pipeline_services_rejected():
    with pytest.raises(TypeError):
        PipelineAdapter(services={})


# ============================================================
# MODEL HELPER TESTS
# ============================================================

def test_normalize_text():
    assert normalize_text(" strong buy ") == "STRONG BUY"


def test_normalize_text_rejects_empty_value():
    assert normalize_text("   ") is None


def test_normalize_text_rejects_non_string_value():
    assert normalize_text(123) is None


@pytest.mark.parametrize(
    "symbol",
    [
        "BTCUSDT",
        "ETHUSDT",
        "LINKUSDT",
    ],
)
def test_valid_usdt_symbols(symbol):
    assert require_symbol({"symbol": symbol}) == symbol


@pytest.mark.parametrize(
    "symbol",
    [
        "BTCBUSD",
        "ETHBTC",
        "BTCUSDC",
        "INVALID",
        "USDT",
        "",
    ],
)
def test_non_usdt_or_invalid_symbols_rejected(symbol):
    with pytest.raises(PipelineAdapterError):
        require_symbol({"symbol": symbol})


def test_symbol_is_normalized():
    assert require_symbol({
        "symbol": " btcusdt "
    }) == "BTCUSDT"


def test_missing_symbol_rejected():
    with pytest.raises(PipelineAdapterError):
        require_symbol({})


# ============================================================
# RANKING RESULT EXTRACTION TESTS
# ============================================================

def test_extract_ranked_collection_from_list():
    result = [
        {"symbol": "BTCUSDT"},
        {"symbol": "ETHUSDT"},
    ]

    assert extract_ranked_collection(
        result,
        None,
    ) == result


def test_extract_ranked_collection_from_ranking_result():
    expected = [
        {"symbol": "BTCUSDT"},
    ]

    result = SimpleNamespace(
        ranked_signals=expected
    )

    assert extract_ranked_collection(
        result,
        None,
    ) == expected


def test_extract_ranked_collection_with_custom_extractor():
    expected = [
        {"symbol": "BTCUSDT"},
    ]

    result = SimpleNamespace(
        custom_results=expected
    )

    extracted = extract_ranked_collection(
        result,
        lambda value: value.custom_results,
    )

    assert extracted == expected


def test_extract_ranked_collection_rejects_missing_results():
    result = SimpleNamespace(
        other_field=[]
    )

    with pytest.raises(PipelineAdapterError):
        extract_ranked_collection(
            result,
            None,
        )


def test_extract_ranked_collection_rejects_invalid_extractor_output():
    result = SimpleNamespace(
        ranked_signals=[]
    )

    with pytest.raises(PipelineAdapterError):
        extract_ranked_collection(
            result,
            lambda value: None,
        )


# ============================================================
# RANKING STAGE TESTS
# ============================================================

def test_rank_stage_accepts_approved_buy_signal():
    adapter = make_adapter()

    result = run_rank_stage(
        adapter,
        [make_validated_item("BTCUSDT")],
    )

    assert len(result["ranked_signals"]) == 1

    signal = result["ranked_signals"][0]

    assert signal["symbol"] == "BTCUSDT"
    assert signal["classification"] == "STRONG BUY"


def test_rank_stage_carries_authoritative_stage_results():
    adapter = make_adapter()

    item = make_validated_item("BTCUSDT")

    result = run_rank_stage(adapter, [item])

    assert len(result["ranked_signals"]) == 1

    ranked_candidate = (
        adapter.services.signal_ranker.calls[0]
        ["candidates"][0]
    )

    assert ranked_candidate["direction"] == "BUY"

    assert ranked_candidate["validation"] == (
        item["validation_result"]
    )

    assert ranked_candidate["scoring"] == (
        item["scoring"]
    )

    assert ranked_candidate["risk_result"] == (
        item["risk_result"]
    )

    assert ranked_candidate["entry_plan"] == (
        item["entry_plan"]
    )

    assert ranked_candidate["liquidity"] == (
        item["analysis"]["liquidity"]
    )


def test_rank_stage_rejects_unapproved_validation():
    ranker = FakeSignalRanker()
    adapter = make_adapter(ranker=ranker)

    item = make_validated_item(
        validation_approved=False
    )

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []
    assert ranker.calls == []


def test_rank_stage_rejects_unapproved_risk():
    ranker = FakeSignalRanker()
    adapter = make_adapter(ranker=ranker)

    item = make_validated_item(
        risk_approved=False
    )

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []
    assert ranker.calls == []


def test_rank_stage_rejects_missing_validation_result():
    adapter = make_adapter()

    item = make_validated_item()
    item.pop("validation_result")

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_missing_risk_result():
    adapter = make_adapter()

    item = make_validated_item()
    item.pop("risk_result")

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_missing_scoring():
    adapter = make_adapter()

    item = make_validated_item()
    item.pop("scoring")

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_missing_entry_plan():
    adapter = make_adapter()

    item = make_validated_item()
    item.pop("entry_plan")

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_missing_analysis():
    adapter = make_adapter()

    item = make_validated_item()
    item.pop("analysis")

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_missing_liquidity():
    adapter = make_adapter()

    item = make_validated_item()
    item["analysis"].pop("liquidity")

    result = run_rank_stage(adapter, [item])

    assert result["ranked_signals"] == []


# ============================================================
# BUY AND USDT SAFETY TESTS
# ============================================================

@pytest.mark.parametrize(
    "direction",
    [
        "SELL",
        "SHORT",
        "LONG",
        "",
        None,
    ],
)
def test_rank_stage_rejects_non_buy_candidates(direction):
    adapter = make_adapter(
        candidate_builder=lambda item, context: {
            "symbol": item["symbol"],
            "direction": direction,
            "signal_type": "STRONG BUY",
        }
    )

    result = run_rank_stage(
        adapter,
        [make_validated_item()],
    )

    assert result["ranked_signals"] == []


@pytest.mark.parametrize(
    "symbol",
    [
        "BTCBUSD",
        "ETHBTC",
        "BTCUSDC",
        "INVALID",
    ],
)
def test_rank_stage_rejects_non_usdt_candidates(symbol):
    adapter = make_adapter(
        candidate_builder=lambda item, context: {
            "symbol": symbol,
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        }
    )

    result = run_rank_stage(
        adapter,
        [make_validated_item()],
    )

    assert result["ranked_signals"] == []


# ============================================================
# APPROVED CLASSIFICATION TESTS
# ============================================================

@pytest.mark.parametrize(
    "classification",
    [
        "STRONG BUY",
        "EXCELLENT BUY",
    ],
)
def test_rank_stage_accepts_approved_classifications(
    classification,
):
    adapter = make_adapter(
        candidate_builder=lambda item, context: {
            "symbol": item["symbol"],
            "direction": "BUY",
            "signal_type": classification,
        }
    )

    result = run_rank_stage(
        adapter,
        [make_validated_item()],
    )

    assert len(result["ranked_signals"]) == 1

    assert (
        result["ranked_signals"][0]["classification"]
        == classification
    )


@pytest.mark.parametrize(
    "classification",
    [
        "BUY",
        "WEAK BUY",
        "NEUTRAL",
        "SELL",
        "STRONG SELL",
        "",
        None,
    ],
)
def test_rank_stage_rejects_unapproved_classifications(
    classification,
):
    adapter = make_adapter(
        candidate_builder=lambda item, context: {
            "symbol": item["symbol"],
            "direction": "BUY",
            "signal_type": classification,
        }
    )

    result = run_rank_stage(
        adapter,
        [make_validated_item()],
    )

    assert result["ranked_signals"] == []


def test_approved_signal_types_are_exact():
    assert APPROVED_SIGNAL_TYPES == {
        "STRONG BUY",
        "EXCELLENT BUY",
    }


# ============================================================
# DUPLICATE PROTECTION TESTS
# ============================================================

def test_rank_stage_removes_duplicate_candidates():
    ranker = FakeSignalRanker()
    adapter = make_adapter(ranker=ranker)

    items = [
        make_validated_item("BTCUSDT"),
        make_validated_item("BTCUSDT"),
    ]

    result = run_rank_stage(adapter, items)

    assert len(ranker.calls) == 1

    assert len(
        ranker.calls[0]["candidates"]
    ) == 1

    assert len(result["ranked_signals"]) == 1


def test_rank_stage_removes_duplicate_ranked_signals():
    duplicate_results = SimpleNamespace(
        ranked_signals=[
            {
                "symbol": "BTCUSDT",
                "classification": "STRONG BUY",
            },
            {
                "symbol": "BTCUSDT",
                "classification": "EXCELLENT BUY",
            },
        ]
    )

    adapter = make_adapter(
        ranker=FakeSignalRanker(
            result=duplicate_results
        )
    )

    result = run_rank_stage(
        adapter,
        [
            make_validated_item("BTCUSDT"),
            make_validated_item("ETHUSDT"),
        ],
    )

    assert len(result["ranked_signals"]) == 1
    assert result["ranked_signals"][0]["symbol"] == "BTCUSDT"


# ============================================================
# MAXIMUM SIGNAL LIMIT TESTS
# ============================================================

def test_rank_stage_respects_maximum_three_signals():
    adapter = make_adapter(max_signals=3)

    items = [
        make_validated_item("BTCUSDT"),
        make_validated_item("ETHUSDT"),
        make_validated_item("LINKUSDT"),
    ]

    result = run_rank_stage(adapter, items)

    assert len(result["ranked_signals"]) <= 3


def test_rank_stage_respects_configured_limit_one():
    adapter = make_adapter(max_signals=1)

    items = [
        make_validated_item("BTCUSDT"),
        make_validated_item("ETHUSDT"),
    ]

    result = run_rank_stage(adapter, items)

    assert len(result["ranked_signals"]) == 1

    assert (
        adapter.services.signal_ranker.calls[0]
        ["max_signals"] == 1
    )


def test_rank_stage_never_exceeds_three_signals():
    adapter = make_adapter(max_signals=3)

    items = [
        make_validated_item("BTCUSDT"),
        make_validated_item("ETHUSDT"),
        make_validated_item("LINKUSDT"),
        make_validated_item("AVAXUSDT"),
        make_validated_item("LTCUSDT"),
    ]

    result = run_rank_stage(adapter, items)

    assert len(result["ranked_signals"]) <= 3


# ============================================================
# RANKING OUTPUT VALIDATION TESTS
# ============================================================

def test_rank_stage_rejects_non_usdt_ranker_output():
    ranker = FakeSignalRanker(
        result=SimpleNamespace(
            ranked_signals=[
                {
                    "symbol": "BTCBUSD",
                    "classification": "STRONG BUY",
                }
            ]
        )
    )

    adapter = make_adapter(ranker=ranker)

    result = run_rank_stage(
        adapter,
        [make_validated_item("BTCUSDT")],
    )

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_missing_classification():
    ranker = FakeSignalRanker(
        result=SimpleNamespace(
            ranked_signals=[
                {
                    "symbol": "BTCUSDT",
                }
            ]
        )
    )

    adapter = make_adapter(ranker=ranker)

    result = run_rank_stage(
        adapter,
        [make_validated_item("BTCUSDT")],
    )

    assert result["ranked_signals"] == []


def test_rank_stage_rejects_unapproved_ranker_classification():
    ranker = FakeSignalRanker(
        result=SimpleNamespace(
            ranked_signals=[
                {
                    "symbol": "BTCUSDT",
                    "classification": "WEAK BUY",
                }
            ]
        )
    )

    adapter = make_adapter(ranker=ranker)

    result = run_rank_stage(
        adapter,
        [make_validated_item("BTCUSDT")],
    )

    assert result["ranked_signals"] == []


def test_rank_stage_accepts_ranked_result_object():
    expected = [
        {
            "symbol": "ETHUSDT",
            "classification": "EXCELLENT BUY",
        }
    ]

    ranker = FakeSignalRanker(
        result=SimpleNamespace(
            ranked_signals=expected
        )
    )

    adapter = make_adapter(ranker=ranker)

    result = run_rank_stage(
        adapter,
        [make_validated_item("ETHUSDT")],
    )

    assert result["ranked_signals"] == expected


# ============================================================
# EMPTY INPUT AND FAIL-CLOSED TESTS
# ============================================================

def test_rank_stage_returns_empty_for_empty_input():
    adapter = make_adapter()

    result = run_rank_stage(adapter, [])

    assert result == {
        "ranked_signals": []
    }


def test_rank_stage_does_not_call_ranker_without_candidates():
    ranker = FakeSignalRanker()
    adapter = make_adapter(ranker=ranker)

    result = run_rank_stage(
        adapter,
        [
            make_validated_item(
                validation_approved=False
            ),
            make_validated_item(
                risk_approved=False
            ),
        ],
    )

    assert result["ranked_signals"] == []
    assert ranker.calls == []


def test_rank_stage_rejects_non_mapping_validated_item():
    adapter = make_adapter()

    result = run_rank_stage(
        adapter,
        [
            None,
            "BTCUSDT",
            123,
            make_validated_item("ETHUSDT"),
        ],
    )

    assert len(result["ranked_signals"]) == 1
    assert result["ranked_signals"][0]["symbol"] == "ETHUSDT"


def test_rank_stage_requires_validated_signals_list():
    adapter = make_adapter()

    with pytest.raises(PipelineAdapterError):
        adapter.rank_signals({
            "validated_signals": None,
        })


# ============================================================
# TEST FILE COMPLETE
# ============================================================
