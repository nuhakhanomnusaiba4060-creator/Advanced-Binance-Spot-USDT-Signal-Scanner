
from types import SimpleNamespace

from scanner import Scanner


class FakeMarketData:

    def get_market_snapshot(self):
        return {
            "ETHUSDT": {"symbol": "ETHUSDT"},
            "BTCUSDT": {"symbol": "BTCUSDT"},
        }

    def get_klines(
        self,
        symbol,
        timeframe,
        limit=300,
        closed_only=True,
    ):
        return [
            {
                "open": 100,
                "high": 103,
                "low": 99,
                "close": 102,
                "volume": 1000,
            }
            for _ in range(20)
        ]


class FakeCoinSelector:

    def select(self, market_data):
        return ["ETHUSDT"]


class FakeMarketFilter:

    def filter(self, candidates, market_data):
        return candidates


class FakeBTCRegime:

    def analyze(self, candles):
        return SimpleNamespace(
            regime="BULLISH",
            allow_new_longs=True,
        )


class FakeAnalysisEngine:

    def analyze(self, **kwargs):
        return SimpleNamespace(score=80)


class FakeEntryEngine:

    def analyze(self, **kwargs):
        return SimpleNamespace(
            valid=True,
            entry_price=101.0,
            stop_loss=99.0,
            target_1=104.0,
            target_2=106.0,
            target_3=109.0,
        )


class FakeRiskManager:

    def evaluate(self, **kwargs):
        return SimpleNamespace(
            approved=True,
            valid=True,
            net_rr_t2=2.0,
            risk_percent=1.0,
        )


class FakeScoringEngine:

    def score(self, **kwargs):
        return SimpleNamespace(
            approved=True,
            total_score=80,
        )


class FakeSignalValidator:

    def validate(self, **kwargs):
        return SimpleNamespace(
            valid=True,
            approved=True,
        )


class FakeSignalRanker:

    def rank(self, candidates, max_signals=3):
        ranked = []

        for candidate in candidates:
            ranked.append({
                "symbol": candidate["symbol"],
                "direction": "BUY",
                "signal_type": "STRONG BUY",
                "classification": "STRONG BUY",
            })

        return SimpleNamespace(
            ranked_signals=ranked[:max_signals]
        )


def make_handlers():

    def fetch_market(context):
        return {
            "market_data": {
                "ETHUSDT": {"symbol": "ETHUSDT"},
                "BTCUSDT": {"symbol": "BTCUSDT"},
            }
        }

    def select_coins(context):
        return {
            "selected_candidates": [
                {"symbol": "ETHUSDT"}
            ]
        }

    def filter_market(context):
        return {
            "filtered_candidates": [
                {"symbol": "ETHUSDT"}
            ]
        }

    def analyze_btc(context):
        return {
            "btc_regime": {
                "regime": "BULLISH",
                "allow_new_longs": True,
            }
        }

    def analyze_candidates(context):
        return {
            "analysis_results": [
                {
                    "symbol": "ETHUSDT",
                    "score": 80,
                }
            ]
        }

    def build_entries(context):
        return {
            "entry_plans": [
                {
                    "symbol": "ETHUSDT",
                    "valid": True,
                    "entry_price": 101.0,
                    "stop_loss": 99.0,
                    "target_1": 104.0,
                    "target_2": 106.0,
                    "target_3": 109.0,
                }
            ]
        }

    def calculate_risk(context):
        return {
            "risk_results": [
                {
                    "symbol": "ETHUSDT",
                    "approved": True,
                    "risk_percent": 1.0,
                    "net_rr_t2": 2.0,
                }
            ]
        }

    def validate_signals(context):
        return {
            "validated_signals": [
                {
                    "symbol": "ETHUSDT",
                    "direction": "BUY",
                    "signal_type": "STRONG BUY",
                }
            ]
        }

    def rank_signals(context):
        return {
            "ranked_signals": [
                {
                    "symbol": "ETHUSDT",
                    "direction": "BUY",
                    "signal_type": "STRONG BUY",
                    "classification": "STRONG BUY",
                }
            ]
        }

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


def test_pipeline_adapter_and_scanner_complete_end_to_end():

    scanner = Scanner(
        stage_handlers=make_handlers(),
        max_signals=3,
    )

    result = scanner.scan_once()

    assert result.status == "COMPLETED"
    assert result.success is True
    assert len(result.final_signals) == 1
    assert result.final_signals[0]["symbol"] == "ETHUSDT"
    assert result.final_signals[0]["direction"] == "BUY"
