
from scanner import Scanner


def build_handlers(final_signals=None):

    if final_signals is None:
        final_signals = []

    def fetch_market(context):
        return {"market_data": {"ETHUSDT": {}}}

    def select_coins(context):
        return {"selected_candidates": []}

    def filter_market(context):
        return {"filtered_candidates": []}

    def analyze_btc(context):
        return {
            "btc_regime": {
                "regime": "BULLISH",
                "allow_new_longs": True,
            }
        }

    def analyze_candidates(context):
        return {"analysis_results": []}

    def build_entries(context):
        return {"entry_plans": []}

    def calculate_risk(context):
        return {"risk_results": []}

    def validate_signals(context):
        return {"validated_signals": []}

    def rank_signals(context):
        return {"ranked_signals": final_signals}

    return {
        "fetch_market": fetch_market,
        "select_coins": select_coins,
        "filter_market": filter_market,
        "analyze_btc": analyze_btc,
        "analyze_candidates": analyze_candidates,
        "build_entries": build_entries,
        "calculate_risk": calculate_risk,
        "validate_signals": validate_signals,
        "rank_signals": rank_signals,
    }


def run(signals):
    scanner = Scanner(build_handlers(signals))
    return scanner.scan_once()


def test_missing_signal_type_is_rejected():
    result = run([
        {
            "symbol": "ETHUSDT",
            "direction": "BUY",
        }
    ])

    assert result.final_signals == []
    assert any(
        "signal_type" in warning
        for warning in result.warnings
    )


def test_unapproved_signal_type_is_rejected():
    result = run([
        {
            "symbol": "ETHUSDT",
            "direction": "BUY",
            "signal_type": "WEAK BUY",
        }
    ])

    assert result.final_signals == []


def test_approved_buy_signal_is_accepted():
    result = run([
        {
            "symbol": "ETHUSDT",
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        }
    ])

    assert len(result.final_signals) == 1


def test_non_buy_signal_is_rejected():
    result = run([
        {
            "symbol": "ETHUSDT",
            "direction": "SELL",
            "signal_type": "STRONG BUY",
        }
    ])

    assert result.final_signals == []
    assert any(
        "non-BUY" in warning
        for warning in result.warnings
    )


def test_direction_can_be_inferred_from_approved_type():
    result = run([
        {
            "symbol": "ETHUSDT",
            "signal_type": "STRONG BUY",
        }
    ])

    assert len(result.final_signals) == 1


def test_non_usdt_symbol_is_rejected():
    result = run([
        {
            "symbol": "ETHBTC",
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        }
    ])

    assert result.final_signals == []


def test_duplicate_symbols_are_rejected():
    result = run([
        {
            "symbol": "ETHUSDT",
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        },
        {
            "symbol": "ETHUSDT",
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        },
    ])

    assert len(result.final_signals) == 1
    assert any(
        "Duplicate signal" in warning
        for warning in result.warnings
    )


def test_maximum_three_final_signals():
    signals = [
        {
            "symbol": f"COIN{i}USDT",
            "direction": "BUY",
            "signal_type": "STRONG BUY",
        }
        for i in range(5)
    ]

    result = run(signals)

    assert len(result.final_signals) == 3


def test_health_check_reports_complete_pipeline():
    scanner = Scanner(build_handlers())

    health = scanner.health_check()

    assert health["healthy"] is True
    assert health["version"] == "4.0.4"
    assert health["trading_mode"] == "SPOT"
    assert health["quote_asset"] == "USDT"
    assert health["allowed_direction"] == "BUY"


def test_failed_stage_stops_downstream_execution():

    calls = []

    handlers = build_handlers()

    def failing_stage(context):
        calls.append("fetch_market")
        return {}

    def downstream_stage(context):
        calls.append("select_coins")
        return {"selected_candidates": []}

    handlers["fetch_market"] = failing_stage
    handlers["select_coins"] = downstream_stage

    scanner = Scanner(handlers)
    result = scanner.scan_once()

    assert result.status == "FAILED"
    assert calls == ["fetch_market"]


def test_scanner_rejects_invalid_initial_context():
    scanner = Scanner(build_handlers())

    result = scanner.scan_once({
        "trading_mode": "FUTURES"
    })

    assert result.success is False
    assert result.status == "FAILED"
