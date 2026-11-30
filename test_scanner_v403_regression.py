
"""
File: test_scanner_v403_regression.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0
Python: 3.11+

Regression tests for scanner.py V4.0.3.

Coverage:
- Stage output must come from the current handler.
- Failed stages stop downstream execution.
- LONG direction is rejected.
- Missing or unapproved signal_type is rejected.
- Nested handler-context mutations do not leak.
- Approved BUY signals remain eligible.
"""

from types import SimpleNamespace

import pytest

from scanner import Scanner


def build_handlers(overrides=None):
    """Build a complete valid nine-stage pipeline."""

    handlers = {
        "fetch_market": lambda context: {
            "market_data": {
                "BTCUSDT": [],
                "ETHUSDT": [],
            }
        },
        "select_coins": lambda context: {
            "selected_candidates": ["BTCUSDT"]
        },
        "filter_market": lambda context: {
            "filtered_candidates": ["BTCUSDT"]
        },
        "analyze_btc": lambda context: {
            "btc_regime": SimpleNamespace(regime="NEUTRAL")
        },
        "analyze_candidates": lambda context: {
            "analysis_results": []
        },
        "build_entries": lambda context: {
            "entry_plans": []
        },
        "calculate_risk": lambda context: {
            "risk_results": []
        },
        "validate_signals": lambda context: {
            "validated_signals": []
        },
        "rank_signals": lambda context: {
            "ranked_signals": [
                {
                    "symbol": "BTCUSDT",
                    "direction": "BUY",
                    "signal_type": "STRONG BUY",
                }
            ]
        },
    }

    if overrides:
        handlers.update(overrides)

    return handlers


def run_scanner(handlers=None, initial_context=None):
    scanner = Scanner(
        stage_handlers=handlers or build_handlers(),
        max_signals=3,
    )
    return scanner.scan_once(initial_context=initial_context)


def test_all_nine_stages_complete_successfully():
    result = run_scanner()

    assert result.success is True
    assert result.status == "COMPLETED"
    assert len(result.stages) == 9
    assert all(stage.success for stage in result.stages)


def test_stage_cannot_use_stale_previous_output():
    downstream_calls = []

    def invalid_select(context):
        # Deliberately does not return selected_candidates.
        return {}

    def filter_handler(context):
        downstream_calls.append("filter_market")
        return {"filtered_candidates": []}

    handlers = build_handlers({
        "select_coins": invalid_select,
        "filter_market": filter_handler,
    })

    result = run_scanner(
        handlers,
        initial_context={
            "selected_candidates": ["STALEUSDT"]
        },
    )

    assert result.success is False
    assert result.status == "FAILED"
    assert "select_coins" in result.errors[0]
    assert downstream_calls == []


def test_long_direction_is_rejected():
    handlers = build_handlers({
        "rank_signals": lambda context: {
            "ranked_signals": [
                {
                    "symbol": "BTCUSDT",
                    "direction": "LONG",
                    "signal_type": "STRONG BUY",
                }
            ]
        }
    })

    result = run_scanner(handlers)

    assert result.success is True
    assert result.status == "NO_APPROVED_SIGNALS"
    assert result.final_signals == []
    assert any(
        "non-BUY" in warning
        for warning in result.warnings
    )


def test_missing_signal_type_is_rejected():
    handlers = build_handlers({
        "rank_signals": lambda context: {
            "ranked_signals": [
                {
                    "symbol": "BTCUSDT",
                    "direction": "BUY",
                }
            ]
        }
    })

    result = run_scanner(handlers)

    assert result.success is True
    assert result.status == "NO_APPROVED_SIGNALS"
    assert result.final_signals == []
    assert any(
        "signal_type" in warning
        for warning in result.warnings
    )


def test_unapproved_signal_type_is_rejected():
    handlers = build_handlers({
        "rank_signals": lambda context: {
            "ranked_signals": [
                {
                    "symbol": "BTCUSDT",
                    "direction": "BUY",
                    "signal_type": "WEAK BUY",
                }
            ]
        }
    })

    result = run_scanner(handlers)

    assert result.success is True
    assert result.final_signals == []
    assert result.status == "NO_APPROVED_SIGNALS"


def test_approved_buy_signal_is_accepted():
    handlers = build_handlers({
        "rank_signals": lambda context: {
            "ranked_signals": [
                {
                    "symbol": "BTCUSDT",
                    "direction": "BUY",
                    "signal_type": "EXCELLENT BUY",
                }
            ]
        }
    })

    result = run_scanner(handlers)

    assert result.success is True
    assert result.status == "COMPLETED"
    assert len(result.final_signals) == 1
    assert result.final_signals[0]["symbol"] == "BTCUSDT"


def test_direction_can_be_inferred_from_approved_signal_type():
    handlers = build_handlers({
        "rank_signals": lambda context: {
            "ranked_signals": [
                {
                    "symbol": "BTCUSDT",
                    "signal_type": "STRONG BUY",
                }
            ]
        }
    })

    result = run_scanner(handlers)

    assert result.success is True
    assert len(result.final_signals) == 1


def test_non_usdt_symbol_is_rejected():
    handlers = build_handlers({
        "rank_signals": lambda context: {
            "ranked_signals": [
                {
                    "symbol": "BTCBTC",
                    "direction": "BUY",
                    "signal_type": "STRONG BUY",
                }
            ]
        }
    })

    result = run_scanner(handlers)

    assert result.success is True
    assert result.final_signals == []
    assert result.status == "NO_APPROVED_SIGNALS"


def test_nested_context_mutation_does_not_leak():
    observed_values = []

    def mutating_fetch(context):
        context["metadata"]["nested"]["value"] = "CHANGED"

        return {
            "market_data": {
                "BTCUSDT": []
            }
        }

    def observe_selection(context):
        observed_values.append(
            context["metadata"]["nested"]["value"]
        )

        return {
            "selected_candidates": []
        }

    handlers = build_handlers({
        "fetch_market": mutating_fetch,
        "select_coins": observe_selection,
    })

    initial_context = {
        "metadata": {
            "nested": {
                "value": "ORIGINAL"
            }
        }
    }

    result = run_scanner(
        handlers,
        initial_context=initial_context,
    )

    assert result.success is True
    assert initial_context["metadata"]["nested"]["value"] == "ORIGINAL"
    assert observed_values == ["ORIGINAL"]


def test_maximum_final_signals_is_three():
    signals = [
        {
            "symbol": f"COIN{i}USDT",
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        }
        for i in range(5)
    ]

    handlers = build_handlers({
        "rank_signals": lambda context: {
            "ranked_signals": signals
        }
    })

    result = run_scanner(handlers)

    assert result.success is True
    assert len(result.final_signals) == 3


def test_failed_stage_stops_all_downstream_stages():
    executed = []

    def failing_filter(context):
        executed.append("filter_market")
        return {}

    def later_stage(context):
        executed.append("analyze_btc")
        return {
            "btc_regime": SimpleNamespace(regime="NEUTRAL")
        }

    handlers = build_handlers({
        "filter_market": failing_filter,
        "analyze_btc": later_stage,
    })

    result = run_scanner(handlers)

    assert result.success is False
    assert result.status == "FAILED"
    assert executed == ["filter_market"]


def test_health_check_reports_complete_pipeline():
    scanner = Scanner(build_handlers())

    health = scanner.health_check()

    assert health["healthy"] is True
    assert health["version"] == "4.0.3"
    assert health["trading_mode"] == "SPOT"
    assert health["quote_asset"] == "USDT"
    assert health["allowed_direction"] == "BUY"
    assert health["missing_stages"] == []
    assert health["invalid_handlers"] == []
