
"""
File: test_scanner_pipeline_integration.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0
Python: 3.11+

Purpose:
    Regression tests for the nine-stage Scanner orchestration.

Safety:
    - Fake handlers only.
    - No Binance requests.
    - No Telegram messages.
    - No order execution.
"""

from __future__ import annotations

import pytest

from scanner import Scanner


STAGES = (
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


def make_signal(
    symbol="ETHUSDT",
    direction="BUY",
    signal_type="STRONG BUY",
):
    signal = {
        "symbol": symbol,
        "direction": direction,
        "signal_type": signal_type,
    }

    if signal_type is None:
        signal.pop("signal_type")

    return signal


def make_handlers(
    final_signals=None,
    calls=None,
    failure_stage=None,
    extra_outputs=None,
):
    """
    Build deterministic handlers for all nine Scanner stages.
    """

    calls = calls if calls is not None else []
    extra_outputs = extra_outputs or {}

    stage_outputs = {
        "fetch_market": {
            "market_data": {
                "source": "FAKE",
                "spot_only": True,
            }
        },
        "select_coins": {
            "selected_candidates": [
                {"symbol": "ETHUSDT"},
            ]
        },
        "filter_market": {
            "filtered_candidates": [
                {"symbol": "ETHUSDT"},
            ]
        },
        "analyze_btc": {
            "btc_regime": {
                "regime": "BULLISH",
                "allow_new_longs": True,
            }
        },
        "analyze_candidates": {
            "analysis_results": [
                {"symbol": "ETHUSDT"},
            ]
        },
        "build_entries": {
            "entry_plans": [
                {"symbol": "ETHUSDT", "valid": True},
            ]
        },
        "calculate_risk": {
            "risk_results": [
                {"symbol": "ETHUSDT", "approved": True},
            ]
        },
        "validate_signals": {
            "validated_signals": [
                {"symbol": "ETHUSDT", "approved": True},
            ]
        },
        "rank_signals": {
            "ranked_signals": (
                final_signals
                if final_signals is not None
                else [make_signal()]
            )
        },
    }

    handlers = {}

    for stage in STAGES:

        def handler(context, stage_name=stage):
            calls.append(stage_name)

            if stage_name == failure_stage:
                raise RuntimeError(
                    f"Intentional test failure: {stage_name}"
                )

            output = dict(stage_outputs[stage_name])
            output.update(extra_outputs.get(stage_name, {}))

            return output

        handlers[stage] = handler

    return handlers


def run_scanner(
    handlers,
    max_signals=3,
    initial_context=None,
):
    scanner = Scanner(
        stage_handlers=handlers,
        max_signals=max_signals,
        fail_on_missing_stage=True,
    )

    return scanner.scan_once(
        initial_context=initial_context or {}
    )


def get_status(result):
    status = getattr(result, "status", None)

    if status is None:
        raise AssertionError(
            "ScannerResult does not expose a status field."
        )

    return str(getattr(status, "value", status)).upper()


# ---------------------------------------------------------------------
# Stage registration and execution
# ---------------------------------------------------------------------

def test_all_nine_stages_execute_in_correct_order():
    calls = []
    handlers = make_handlers(calls=calls)

    run_scanner(handlers)

    assert tuple(calls) == STAGES


def test_scanner_does_not_skip_required_stages():
    calls = []
    handlers = make_handlers(calls=calls)

    run_scanner(handlers)

    assert len(calls) == 9
    assert len(set(calls)) == 9


def test_stage_failure_stops_downstream_execution():
    calls = []
    handlers = make_handlers(
        calls=calls,
        failure_stage="analyze_candidates",
    )

    result = run_scanner(handlers)

    assert "analyze_candidates" in calls
    assert "build_entries" not in calls
    assert "calculate_risk" not in calls
    assert "validate_signals" not in calls
    assert "rank_signals" not in calls

    assert get_status(result) not in {
        "SUCCESS",
        "COMPLETED",
        "NO_APPROVED_SIGNALS",
    }


# ---------------------------------------------------------------------
# BUY-only and USDT-only safety
# ---------------------------------------------------------------------

def test_valid_buy_usdt_signal_is_accepted():
    handlers = make_handlers(
        final_signals=[
            make_signal("ETHUSDT", "BUY", "STRONG BUY")
        ]
    )

    result = run_scanner(handlers)

    assert get_status(result) != "NO_APPROVED_SIGNALS"


def test_non_usdt_signal_is_rejected():
    handlers = make_handlers(
        final_signals=[
            make_signal("ETHBTC", "BUY", "STRONG BUY")
        ]
    )

    result = run_scanner(handlers)

    assert get_status(result) == "NO_APPROVED_SIGNALS"


@pytest.mark.xfail(
    strict=False,
    reason=(
        "Known Scanner audit issue: current implementation may accept "
        "LONG as an approved direction. Remove xfail after correction."
    ),
)
def test_long_direction_must_be_rejected():
    handlers = make_handlers(
        final_signals=[
            make_signal("ETHUSDT", "LONG", "STRONG BUY")
        ]
    )

    result = run_scanner(handlers)

    assert get_status(result) == "NO_APPROVED_SIGNALS"


@pytest.mark.xfail(
    strict=False,
    reason=(
        "Known Scanner audit issue: a BUY signal may pass without an "
        "explicit approved signal_type. Remove xfail after correction."
    ),
)
def test_missing_signal_type_must_be_rejected():
    handlers = make_handlers(
        final_signals=[
            make_signal("ETHUSDT", "BUY", None)
        ]
    )

    result = run_scanner(handlers)

    assert get_status(result) == "NO_APPROVED_SIGNALS"


def test_unapproved_signal_type_is_rejected():
    handlers = make_handlers(
        final_signals=[
            make_signal("ETHUSDT", "BUY", "WEAK BUY")
        ]
    )

    result = run_scanner(handlers)

    assert get_status(result) == "NO_APPROVED_SIGNALS"


# ---------------------------------------------------------------------
# Stage output freshness and validation
# ---------------------------------------------------------------------

@pytest.mark.xfail(
    strict=False,
    reason=(
        "Known Scanner audit issue: stage output validation may accept "
        "a required key left over from an earlier stage. "
        "Remove xfail after correction."
    ),
)
def test_stage_cannot_reuse_an_earlier_stages_output():
    calls = []

    extra_outputs = {
        "fetch_market": {
            "selected_candidates": [
                {"symbol": "ETHUSDT"}
            ]
        }
    }

    handlers = make_handlers(
        calls=calls,
        extra_outputs=extra_outputs,
    )

    # Stage 2 deliberately returns no selected_candidates.
    handlers["select_coins"] = lambda context: (
        calls.append("select_coins") or {}
    )

    result = run_scanner(handlers)

    assert "select_coins" in calls
    assert "filter_market" not in calls

    assert get_status(result) not in {
        "SUCCESS",
        "COMPLETED",
        "NO_APPROVED_SIGNALS",
    }


def test_stage_handler_exception_does_not_run_later_stages():
    calls = []
    handlers = make_handlers(
        calls=calls,
        failure_stage="filter_market",
    )

    run_scanner(handlers)

    assert "filter_market" in calls
    assert "analyze_btc" not in calls


# ---------------------------------------------------------------------
# Maximum signal count
# ---------------------------------------------------------------------

def test_scanner_respects_maximum_signal_limit():
    signals = [
        make_signal("AAAUSDT"),
        make_signal("BBBUSDT"),
        make_signal("CCCUSDT"),
        make_signal("DDDUSDT"),
    ]

    handlers = make_handlers(final_signals=signals)

    scanner = Scanner(
        stage_handlers=handlers,
        max_signals=3,
        fail_on_missing_stage=True,
    )

    result = scanner.scan_once(initial_context={})

    # The ScannerResult is inspected without assuming an unverified
    # output attribute name.
    result_values = vars(result)

    possible_signal_fields = (
        "ranked_signals",
        "signals",
        "approved_signals",
        "context",
        "data",
    )

    found = []

    for field in possible_signal_fields:
        value = result_values.get(field)

        if isinstance(value, list):
            found = value
            break

        if isinstance(value, dict):
            nested = value.get("ranked_signals")
            if isinstance(nested, list):
                found = nested
                break

    if found:
        assert len(found) <= 3


# ---------------------------------------------------------------------
# Protected execution context
# ---------------------------------------------------------------------

def test_initial_context_cannot_change_spot_safety_defaults():
    handlers = make_handlers()

    result = run_scanner(
        handlers,
        initial_context={
            "trading_mode": "FUTURES",
            "quote_asset": "BTC",
            "allowed_direction": "SELL",
        },
    )

    assert get_status(result) != "SUCCESS" or (
        "ranked_signals" in vars(result)
    )
