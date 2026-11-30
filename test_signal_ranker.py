
"""
File: test_signal_ranker.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0
Python: 3.11+

Purpose:
Unit tests for SignalRanker V4.0.1.

Tests:
- EntryPlan.entry_quality_score compatibility.
- RiskResult.net_rr_t2 compatibility.
- Legacy field aliases.
- Validation approval gate.
- Missing metric rejection.
- Risk limit enforcement.
- Ranking formula and classification.
- Duplicate symbol handling.
- Maximum signal limit.
"""

from types import SimpleNamespace

import pytest

from signal_ranker import SignalRanker


def make_candidate(
    symbol="BTCUSDT",
    score=90.0,
    net_rr_t2=2.0,
    entry_quality_score=80.0,
    liquidity_score=70.0,
    risk_percent=0.5,
    approved=True,
):
    """Build a candidate using actual V4 result field names."""

    return SimpleNamespace(
        symbol=symbol,
        validation=SimpleNamespace(approved=approved),
        scoring=SimpleNamespace(total_score=score),
        entry_plan=SimpleNamespace(
            entry_quality_score=entry_quality_score
        ),
        risk_result=SimpleNamespace(
            net_rr_t2=net_rr_t2,
            risk_percent=risk_percent,
        ),
        liquidity=SimpleNamespace(
            liquidity_score=liquidity_score
        ),
    )


def test_new_entry_and_risk_fields_are_supported():
    ranker = SignalRanker()

    candidate = make_candidate()

    result = ranker.rank([candidate])

    assert result.status == "RANKED"
    assert len(result.ranked_signals) == 1

    signal = result.ranked_signals[0]

    assert signal.net_rr == pytest.approx(2.0)
    assert signal.entry_quality == pytest.approx(80.0)


def test_legacy_field_aliases_are_supported():
    ranker = SignalRanker()

    candidate = {
        "symbol": "ETHUSDT",
        "validation": {"approved": True},
        "scoring": {"total_score": 80.0},
        "entry_plan": {"quality_score": 75.0},
        "risk_result": {
            "net_rr": 1.8,
            "risk_percent": 0.8,
        },
        "liquidity": {"score": 85.0},
    }

    result = ranker.rank([candidate])

    assert result.status == "RANKED"
    assert len(result.ranked_signals) == 1

    signal = result.ranked_signals[0]

    assert signal.net_rr == pytest.approx(1.8)
    assert signal.entry_quality == pytest.approx(75.0)


def test_unapproved_candidate_is_rejected():
    ranker = SignalRanker()

    candidate = make_candidate(approved=False)

    result = ranker.rank([candidate])

    assert result.status == "NO_APPROVED_CANDIDATES"
    assert result.approved_candidates == 0
    assert result.rejected_candidates == 1


def test_missing_critical_metric_is_rejected():
    ranker = SignalRanker()

    candidate = make_candidate(entry_quality_score=None)

    result = ranker.rank([candidate])

    assert result.status == "NO_APPROVED_CANDIDATES"
    assert result.approved_candidates == 0


def test_net_rr_below_minimum_is_rejected():
    ranker = SignalRanker()

    candidate = make_candidate(net_rr_t2=1.49)

    result = ranker.rank([candidate])

    assert result.approved_candidates == 0


def test_risk_above_one_percent_is_rejected():
    ranker = SignalRanker()

    candidate = make_candidate(risk_percent=1.01)

    result = ranker.rank([candidate])

    assert result.approved_candidates == 0


def test_ranking_formula_is_unchanged():
    ranker = SignalRanker()

    candidate = make_candidate(
        score=90.0,
        net_rr_t2=2.0,
        entry_quality_score=80.0,
        liquidity_score=70.0,
        risk_percent=0.5,
    )

    result = ranker.rank([candidate])

    assert len(result.ranked_signals) == 1

    signal = result.ranked_signals[0]

    expected_score = (
        90.0 * 0.40
        + (2.0 / 3.0 * 100.0) * 0.20
        + 80.0 * 0.15
        + 70.0 * 0.15
        + 100.0 * 0.10
    )

    assert signal.ranking_score == pytest.approx(
        expected_score,
        abs=0.0001,
    )

    assert signal.classification == "EXCELLENT BUY"


def test_score_75_to_84_is_strong_buy():
    ranker = SignalRanker()

    candidate = make_candidate(score=80.0)

    result = ranker.rank([candidate])

    assert result.ranked_signals[0].classification == "STRONG BUY"


def test_duplicate_symbol_is_not_ranked_twice():
    ranker = SignalRanker()

    candidates = [
        make_candidate(symbol="BTCUSDT"),
        make_candidate(symbol="BTCUSDT", score=85.0),
    ]

    result = ranker.rank(candidates)

    assert result.total_candidates == 2
    assert result.approved_candidates == 1
    assert result.rejected_candidates == 1
    assert len(result.ranked_signals) == 1


def test_maximum_signal_limit_is_respected():
    ranker = SignalRanker(max_signals=3)

    candidates = [
        make_candidate(symbol="BTCUSDT", score=90.0),
        make_candidate(symbol="ETHUSDT", score=88.0),
        make_candidate(symbol="BNBUSDT", score=86.0),
        make_candidate(symbol="SOLUSDT", score=84.0),
    ]

    result = ranker.rank(candidates, max_signals=2)

    assert result.total_candidates == 4
    assert result.approved_candidates == 4
    assert result.rejected_candidates == 0
    assert len(result.ranked_signals) == 2


def test_non_usdt_pair_is_rejected():
    ranker = SignalRanker()

    candidate = make_candidate(symbol="BTCBTC")

    result = ranker.rank([candidate])

    assert result.approved_candidates == 0


def test_boolean_metric_is_not_accepted_as_number():
    ranker = SignalRanker()

    candidate = make_candidate(net_rr_t2=True)

    result = ranker.rank([candidate])

    assert result.approved_candidates == 0
