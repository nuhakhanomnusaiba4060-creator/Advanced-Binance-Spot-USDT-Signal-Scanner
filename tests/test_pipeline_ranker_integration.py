
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from pipeline_adapters import (
    PipelineAdapter,
    PipelineServices,
    extract_ranked_collection,
)


# ---------------------------------------------------------
# MOCK RANKER MODELS
# ---------------------------------------------------------

@dataclass
class MockRankedSignal:
    symbol: str
    rank: int
    ranking_score: float
    original_score: float
    net_rr: float
    entry_quality: float
    liquidity_score: float
    risk_efficiency: float
    classification: str
    reasons: list


@dataclass
class MockRankingResult:
    ranked_signals: list
    total_candidates: int
    approved_candidates: int
    rejected_candidates: int
    top_symbol: str | None
    status: str


# ---------------------------------------------------------
# MOCK RANKER
# ---------------------------------------------------------

class MockRanker:

    def __init__(self, signals):
        self.signals = signals
        self.received_candidates = None
        self.received_max_signals = None

    def rank(self, candidates, max_signals=None):
        self.received_candidates = candidates
        self.received_max_signals = max_signals

        return MockRankingResult(
            ranked_signals=self.signals[:max_signals],
            total_candidates=len(candidates),
            approved_candidates=len(candidates),
            rejected_candidates=0,
            top_symbol=(
                self.signals[0].symbol
                if self.signals else None
            ),
            status="SUCCESS",
        )


# ---------------------------------------------------------
# MOCK PIPELINE SERVICES
# ---------------------------------------------------------

def make_services(ranker, max_signals=3):

    placeholders = SimpleNamespace()

    return PipelineServices(
        market_data=placeholders,
        coin_selector=placeholders,
        market_filter=placeholders,
        btc_regime_engine=placeholders,
        technical_engine=placeholders,
        structure_engine=placeholders,
        volume_engine=placeholders,
        orderbook_engine=placeholders,
        liquidity_engine=placeholders,
        fundamental_engine=placeholders,
        scoring_engine=placeholders,
        entry_engine=placeholders,
        risk_manager=placeholders,
        signal_validator=placeholders,
        signal_ranker=ranker,

        ranking_candidate_builder=lambda item, context: item,
        max_signals=max_signals,
    )


# ---------------------------------------------------------
# REALISTIC VALIDATED CANDIDATE FIXTURE
# ---------------------------------------------------------

def make_candidate(
    symbol="BTCUSDT",
    direction="BUY",
    approved=True,
):

    validation = {
        "approved": approved,
    }

    return {
        "symbol": symbol,
        "direction": direction,

        # Adapter requires validation_result.
        "validation_result": validation,

        # Preserve validation alias for candidate checks.
        "validation": validation,

        # Adapter requires approved risk result.
        "risk_result": {
            "approved": True,
            "net_rr_t2": 2.0,
            "risk_percent": 1.0,
        },

        # Scoring output from previous pipeline stage.
        "scoring": {
            "total_score": 85,
        },

        # Entry output from previous pipeline stage.
        "entry_plan": {
            "valid": True,
            "entry_price": 100.0,
            "stop_loss": 98.0,
            "target_1": 104.0,
        },

        # Analysis output must contain liquidity.
        "analysis": {
            "liquidity": {
                "score": 85,
            },
        },
    }


def make_signal(
    symbol="BTCUSDT",
    classification="STRONG BUY",
):
    return MockRankedSignal(
        symbol=symbol,
        rank=1,
        ranking_score=90,
        original_score=85,
        net_rr=2.0,
        entry_quality=90,
        liquidity_score=85,
        risk_efficiency=90,
        classification=classification,
        reasons=[],
    )


def make_adapter(ranker, max_signals=3):
    services = make_services(ranker, max_signals)
    return PipelineAdapter(services=services)


# ---------------------------------------------------------
# TEST 1: RANKING RESULT EXTRACTION
# ---------------------------------------------------------

def test_ranking_result_extraction():

    signal = make_signal()

    result = MockRankingResult(
        ranked_signals=[signal],
        total_candidates=1,
        approved_candidates=1,
        rejected_candidates=0,
        top_symbol="BTCUSDT",
        status="SUCCESS",
    )

    extracted = extract_ranked_collection(
        result,
        extractor=None,
    )

    assert extracted == [signal]


# ---------------------------------------------------------
# TEST 2: STRONG BUY ACCEPTED
# ---------------------------------------------------------

def test_strong_buy_is_accepted():

    signal = make_signal(
        "BTCUSDT",
        "STRONG BUY",
    )

    ranker = MockRanker([signal])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCUSDT")
        ]
    })

    assert len(result["ranked_signals"]) == 1
    assert (
        result["ranked_signals"][0].classification
        == "STRONG BUY"
    )


# ---------------------------------------------------------
# TEST 3: EXCELLENT BUY ACCEPTED
# ---------------------------------------------------------

def test_excellent_buy_is_accepted():

    signal = make_signal(
        "ETHUSDT",
        "EXCELLENT BUY",
    )

    ranker = MockRanker([signal])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("ETHUSDT")
        ]
    })

    assert len(result["ranked_signals"]) == 1
    assert (
        result["ranked_signals"][0].classification
        == "EXCELLENT BUY"
    )


# ---------------------------------------------------------
# TEST 4: SELL CANDIDATE REJECTED BEFORE RANKING
# ---------------------------------------------------------

def test_sell_candidate_rejected():

    ranker = MockRanker([])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate(
                "BTCUSDT",
                direction="SELL",
            )
        ]
    })

    assert result["ranked_signals"] == []
    assert ranker.received_candidates is None


# ---------------------------------------------------------
# TEST 5: MISSING DIRECTION REJECTED
# ---------------------------------------------------------

def test_missing_direction_rejected():

    candidate = make_candidate("BTCUSDT")
    candidate.pop("direction")

    ranker = MockRanker([])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [candidate]
    })

    assert result["ranked_signals"] == []
    assert ranker.received_candidates is None


# ---------------------------------------------------------
# TEST 6: VALIDATION NOT APPROVED
# ---------------------------------------------------------

def test_unapproved_candidate_rejected():

    ranker = MockRanker([])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate(
                "BTCUSDT",
                approved=False,
            )
        ]
    })

    assert result["ranked_signals"] == []
    assert ranker.received_candidates is None


# ---------------------------------------------------------
# TEST 7: NON-USDT CANDIDATE REJECTED
# ---------------------------------------------------------

def test_non_usdt_candidate_rejected():

    ranker = MockRanker([])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCBUSD")
        ]
    })

    assert result["ranked_signals"] == []
    assert ranker.received_candidates is None


# ---------------------------------------------------------
# TEST 8: DUPLICATE CANDIDATES REMOVED
# ---------------------------------------------------------

def test_duplicate_candidates_removed():

    signal = make_signal("BTCUSDT")
    ranker = MockRanker([signal])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCUSDT"),
            make_candidate("BTCUSDT"),
        ]
    })

    assert len(ranker.received_candidates) == 1
    assert len(result["ranked_signals"]) == 1


# ---------------------------------------------------------
# TEST 9: MAXIMUM THREE SIGNALS
# ---------------------------------------------------------

def test_maximum_three_signals():

    signals = [
        make_signal("BTCUSDT"),
        make_signal("ETHUSDT"),
        make_signal("BNBUSDT"),
        make_signal("SOLUSDT"),
    ]

    ranker = MockRanker(signals)
    adapter = make_adapter(ranker, max_signals=3)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCUSDT"),
            make_candidate("ETHUSDT"),
            make_candidate("BNBUSDT"),
            make_candidate("SOLUSDT"),
        ]
    })

    assert ranker.received_max_signals == 3
    assert len(result["ranked_signals"]) == 3


# ---------------------------------------------------------
# TEST 10: NON-APPROVED RANKED CLASSIFICATION REJECTED
# ---------------------------------------------------------

def test_unapproved_ranked_classification_rejected():

    signal = make_signal(
        "BTCUSDT",
        "WATCH",
    )

    ranker = MockRanker([signal])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCUSDT")
        ]
    })

    assert result["ranked_signals"] == []


# ---------------------------------------------------------
# TEST 11: DUPLICATE RANKED SIGNALS REMOVED
# ---------------------------------------------------------

def test_duplicate_ranked_signals_removed():

    signals = [
        make_signal("BTCUSDT"),
        make_signal("BTCUSDT"),
    ]

    ranker = MockRanker(signals)
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCUSDT"),
            make_candidate("ETHUSDT"),
        ]
    })

    assert len(result["ranked_signals"]) == 1


# ---------------------------------------------------------
# TEST 12: INVALID MAX SIGNALS REJECTED
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "value",
    [0, 4, -1, 1.5, True, "3"],
)
def test_invalid_max_signals_rejected(value):

    ranker = MockRanker([])

    with pytest.raises((ValueError, TypeError)):
        make_adapter(ranker, max_signals=value)


# ---------------------------------------------------------
# TEST 13: EMPTY VALIDATED SIGNALS
# ---------------------------------------------------------

def test_empty_validated_signals():

    ranker = MockRanker([])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": []
    })

    assert result["ranked_signals"] == []
    assert ranker.received_candidates is None


# ---------------------------------------------------------
# TEST 14: ENUM-LIKE CLASSIFICATION
# ---------------------------------------------------------

def test_enum_like_classification():

    class Classification:
        value = "STRONG BUY"

    signal = make_signal("BTCUSDT")
    signal.classification = Classification()

    ranker = MockRanker([signal])
    adapter = make_adapter(ranker)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCUSDT")
        ]
    })

    assert len(result["ranked_signals"]) == 1


# ---------------------------------------------------------
# TEST 15: CUSTOM EXTRACTOR OVERRIDE
# ---------------------------------------------------------

def test_custom_ranked_signal_extractor():

    signal = make_signal("BTCUSDT")

    class CustomResult:
        pass

    result_object = CustomResult()

    ranker = SimpleNamespace(
        rank=lambda candidates, max_signals=None: result_object
    )

    services = make_services(ranker)
    services.ranked_signal_extractor = (
        lambda result: [signal]
    )

    adapter = PipelineAdapter(services)

    result = adapter.rank_signals({
        "validated_signals": [
            make_candidate("BTCUSDT")
        ]
    })

    assert result["ranked_signals"] == [signal]
