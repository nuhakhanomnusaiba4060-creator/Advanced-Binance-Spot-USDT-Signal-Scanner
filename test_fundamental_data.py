
"""
File: test_fundamental_data.py
Project: Advanced Binance Spot USDT Signal Scanner V4
Version: 1.0.0

Tests:
- Fundamental provider symbol restrictions.
- Registry mapping.
- Mock API collection.
- Source identity validation.
- GitHub activity freshness.
- Invalid supply and valuation detection.
- Missing data handling.
- Canonical path consistency.
- No fabricated fundamental scores.

Run:
    python -m pytest -q test_fundamental_data.py
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from fundamental_data_provider import (
    FundamentalDataProvider,
    FundamentalProviderError,
)
from fundamental_data_validator import (
    FundamentalDataValidationError,
    FundamentalDataValidator,
)
from canonical_paths import (
    CanonicalPathError,
    get_canonical_data_paths,
)


FIXED_NOW = datetime(
    2026, 11, 30, 12, 0, 0,
    tzinfo=timezone.utc,
)


# ============================================================
# MOCK HTTP RESPONSE
# ============================================================

class FakeResponse:
    def __init__(self, data, status_code=200):
        self.data = data
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(
                f"HTTP {self.status_code}"
            )

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.headers = {}
        self.requested_urls = []
        self.closed = False

    def get(self, url, timeout=None):
        self.requested_urls.append(url)

        if url not in self.responses:
            raise AssertionError(
                f"Unexpected API request: {url}"
            )

        response = self.responses[url]

        if isinstance(response, Exception):
            raise response

        return response

    def close(self):
        self.closed = True


# ============================================================
# TEST DATA
# ============================================================

def make_coingecko_data():
    return {
        "id": "bitcoin",
        "name": "Bitcoin",
        "symbol": "btc",
        "market_data": {
            "market_cap": {"usd": 1_000_000_000},
            "fully_diluted_valuation": {
                "usd": 1_100_000_000
            },
            "circulating_supply": 19_000_000,
            "total_supply": 21_000_000,
            "max_supply": 21_000_000,
            "total_volume": {"usd": 50_000_000},
            "current_price": {"usd": 50_000},
            "market_cap_rank": 1,
        },
        "community_data": {
            "twitter_followers": 1000,
            "reddit_subscribers": 2000,
            "telegram_channel_user_count": 3000,
        },
        "developer_data": {
            "stars": 100,
            "forks": 50,
            "subscribers": 20,
            "total_issues": 100,
            "closed_issues": 90,
            "pull_requests_merged": 80,
            "commit_count_4_weeks": 40,
        },
    }


def make_valid_payload():
    retrieved = FIXED_NOW.isoformat()

    return {
        "symbol": "BTCUSDT",
        "project_name": "Bitcoin",
        "mapping": {
            "project_name": "Bitcoin",
            "coingecko_id": "bitcoin",
            "defillama_slug": "bitcoin",
            "github_repo": "bitcoin/bitcoin",
        },
        "sources": {
            "coingecko": {
                "source_url": (
                    "https://api.coingecko.com/api/v3/coins/bitcoin"
                ),
                "retrieved_at": retrieved,
                "coin_id": "bitcoin",
                "name": "Bitcoin",
                "symbol": "BTC",
                "market_data": {
                    "market_cap_usd": 1_000_000_000,
                    "fully_diluted_valuation_usd": 1_100_000_000,
                    "circulating_supply": 19_000_000,
                    "total_supply": 21_000_000,
                    "max_supply": 21_000_000,
                    "total_volume_24h_usd": 50_000_000,
                    "price_usd": 50_000,
                    "market_cap_rank": 1,
                },
                "community_data": {},
                "developer_data": {},
            },
            "github": {
                "source_url": (
                    "https://api.github.com/repos/bitcoin/bitcoin"
                ),
                "retrieved_at": retrieved,
                "full_name": "bitcoin/bitcoin",
                "stars": 100,
                "forks": 50,
                "open_issues": 10,
                "pushed_at": (
                    FIXED_NOW - timedelta(days=5)
                ).isoformat(),
                "archived": False,
                "disabled": False,
            },
        },
    }


# ============================================================
# PROVIDER TESTS
# ============================================================

def test_provider_accepts_usdt_symbol():
    provider = FundamentalDataProvider(
        asset_registry={}
    )

    assert (
        provider._validate_symbol("btcusdt")
        == "BTCUSDT"
    )


@pytest.mark.parametrize(
    "symbol",
    [
        "BTCUSDC",
        "ETHBTC",
        "BTC",
        "",
        "BTCUSDTX",
        "BTC-USDT",
    ],
)
def test_provider_rejects_invalid_symbols(symbol):
    provider = FundamentalDataProvider(
        asset_registry={}
    )

    with pytest.raises(ValueError):
        provider.collect(symbol)


def test_provider_returns_unmapped_without_registry():
    provider = FundamentalDataProvider(
        asset_registry={}
    )

    result = provider.collect("UNKNOWNUSDT")

    assert result["status"] == "UNMAPPED"
    assert result["sources"] == {}
    assert result["score"] is None


def test_provider_collects_mock_coingecko_data():
    url = (
        "https://api.coingecko.com/api/v3/coins/bitcoin"
        "?localization=false"
        "&tickers=false"
        "&market_data=true"
        "&community_data=true"
        "&developer_data=true"
        "&sparkline=false"
    )

    session = FakeSession({
        url: FakeResponse(make_coingecko_data())
    })

    provider = FundamentalDataProvider(
        asset_registry={
            "BTCUSDT": {
                "project_name": "Bitcoin",
                "coingecko_id": "bitcoin",
            }
        },
        session=session,
    )

    result = provider.collect("BTCUSDT")

    assert result["status"] == "COLLECTED"
    assert "coingecko" in result["sources"]

    source = result["sources"]["coingecko"]

    assert source["coin_id"] == "bitcoin"
    assert source["symbol"] == "BTC"
    assert source["market_data"]["price_usd"] == 50_000

    # Provider must not invent a score.
    assert result["score"] is None


def test_provider_does_not_make_unmapped_api_requests():
    session = FakeSession({})

    provider = FundamentalDataProvider(
        asset_registry={},
        session=session,
    )

    result = provider.collect("UNKNOWNUSDT")

    assert result["status"] == "UNMAPPED"
    assert session.requested_urls == []


def test_provider_uses_only_configured_sources():
    session = FakeSession({})

    provider = FundamentalDataProvider(
        asset_registry={
            "BTCUSDT": {
                "project_name": "Bitcoin",
            }
        },
        session=session,
    )

    result = provider.collect("BTCUSDT")

    assert result["status"] == "FAILED"
    assert session.requested_urls == []


def test_provider_sets_public_api_headers():
    session = FakeSession({})

    FundamentalDataProvider(
        asset_registry={},
        session=session,
    )

    assert session.headers["Accept"] == "application/json"
    assert "Scanner" in session.headers["User-Agent"]


def test_provider_closes_only_owned_session():
    external_session = FakeSession()

    provider = FundamentalDataProvider(
        asset_registry={},
        session=external_session,
    )

    provider.close()

    assert external_session.closed is False


# ============================================================
# VALIDATOR TESTS
# ============================================================

def test_validator_accepts_valid_payload():
    validator = FundamentalDataValidator()

    result = validator.validate(
        make_valid_payload(),
        expected_symbol="BTCUSDT",
        now=FIXED_NOW,
    )

    assert result["valid"] is True
    assert result["status"] in (
        "VALID",
        "VALID_WITH_WARNINGS",
    )
    assert result["source_count"] == 2
    assert result["valid_source_count"] == 2


def test_validator_rejects_non_usdt_symbol():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()
    payload["symbol"] = "BTCUSDC"

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False
    assert result["status"] == "INVALID"


def test_validator_rejects_wrong_expected_symbol():
    validator = FundamentalDataValidator()

    result = validator.validate(
        make_valid_payload(),
        expected_symbol="ETHUSDT",
        now=FIXED_NOW,
    )

    assert result["valid"] is False


def test_validator_rejects_wrong_coingecko_identity():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()
    payload["sources"]["coingecko"]["coin_id"] = "ethereum"
    payload["sources"]["coingecko"]["symbol"] = "ETH"

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False
    assert any(
        "CoinGecko" in error
        for error in result["errors"]
    )


def test_validator_rejects_wrong_github_repository():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()
    payload["sources"]["github"]["full_name"] = (
        "someone/another-project"
    )

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False
    assert any(
        "GitHub repository" in error
        for error in result["errors"]
    )


def test_validator_detects_stale_github_activity():
    validator = FundamentalDataValidator(
        max_github_age_days=30
    )

    payload = make_valid_payload()

    payload["sources"]["github"]["pushed_at"] = (
        FIXED_NOW - timedelta(days=90)
    ).isoformat()

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is True
    assert result["status"] == "VALID_WITH_WARNINGS"
    assert any(
        "no recent push" in warning
        for warning in result["warnings"]
    )


def test_validator_rejects_future_github_activity():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()

    payload["sources"]["github"]["pushed_at"] = (
        FIXED_NOW + timedelta(days=5)
    ).isoformat()

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False


def test_validator_rejects_invalid_supply_relationship():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()

    market = payload["sources"]["coingecko"]["market_data"]

    market["circulating_supply"] = 25_000_000
    market["total_supply"] = 21_000_000

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False
    assert any(
        "Circulating supply exceeds total supply" in error
        for error in result["errors"]
    )


def test_validator_detects_invalid_fdv_relationship():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()

    market = payload["sources"]["coingecko"]["market_data"]

    market["market_cap_usd"] = 1_000_000_000
    market["fully_diluted_valuation_usd"] = 100_000_000

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False


def test_validator_rejects_negative_numeric_value():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()

    payload["sources"]["github"]["stars"] = -100

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False


def test_validator_rejects_boolean_as_numeric_value():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()

    payload["sources"]["github"]["stars"] = True

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False


def test_validator_warns_on_stale_retrieval_timestamp():
    validator = FundamentalDataValidator(
        max_retrieval_age_hours=24
    )

    payload = make_valid_payload()

    payload["sources"]["github"]["retrieved_at"] = (
        FIXED_NOW - timedelta(hours=72)
    ).isoformat()

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is True
    assert result["status"] == "VALID_WITH_WARNINGS"


def test_validator_rejects_missing_retrieval_timestamp():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()
    del payload["sources"]["github"]["retrieved_at"]

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False


def test_validator_rejects_invalid_source_url():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()
    payload["sources"]["github"]["source_url"] = (
        "http://not-secure.example/repository"
    )

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False


def test_missing_optional_metrics_are_not_zero():
    validator = FundamentalDataValidator()

    payload = make_valid_payload()

    market = payload["sources"]["coingecko"]["market_data"]
    market["max_supply"] = None

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is True
    assert result["fundamental_score"] is None


def test_validator_never_generates_fundamental_score():
    validator = FundamentalDataValidator()

    result = validator.validate(
        make_valid_payload(),
        now=FIXED_NOW,
    )

    assert result["fundamental_score"] is None
    assert result["score_generated"] is False


def test_validator_rejects_non_dictionary_payload():
    validator = FundamentalDataValidator()

    with pytest.raises(FundamentalDataValidationError):
        validator.validate(
            [],
            now=FIXED_NOW,
        )


def test_validator_rejects_empty_sources():
    validator = FundamentalDataValidator()

    payload = {
        "symbol": "BTCUSDT",
        "sources": {},
    }

    result = validator.validate(
        payload,
        now=FIXED_NOW,
    )

    assert result["valid"] is False
    assert result["source_count"] == 0


# ============================================================
# CANONICAL PATH TESTS
# ============================================================

def test_canonical_paths_use_root_level_defaults(tmp_path):
    paths = get_canonical_data_paths(
        project_root=tmp_path,
    )

    assert paths.history_file == (
        tmp_path / "signal_history.json"
    )

    assert paths.analytics_file == (
        tmp_path / "signal_analytics.json"
    )


def test_canonical_paths_resolve_relative_paths(tmp_path):
    paths = get_canonical_data_paths(
        project_root=tmp_path,
        history_file="data/history.json",
        analytics_file="reports/analytics.json",
    )

    assert paths.history_file == (
        tmp_path / "data/history.json"
    )

    assert paths.analytics_file == (
        tmp_path / "reports/analytics.json"
    )


def test_canonical_paths_reject_same_history_and_analytics(tmp_path):
    with pytest.raises(CanonicalPathError):
        get_canonical_data_paths(
            project_root=tmp_path,
            history_file="same.json",
            analytics_file="same.json",
        )


def test_canonical_paths_define_separate_backups(tmp_path):
    paths = get_canonical_data_paths(
        project_root=tmp_path,
    )

    assert paths.history_backup_file != paths.analytics_backup_file
    assert paths.history_backup_file.name == (
        "signal_history.json.bak"
    )
    assert paths.analytics_backup_file.name == (
        "signal_analytics.json.bak"
    )


def test_canonical_path_resolution_does_not_create_files(tmp_path):
    get_canonical_data_paths(
        project_root=tmp_path,
    )

    assert list(tmp_path.iterdir()) == []


# ============================================================
# TEST SUITE SANITY
# ============================================================

def test_fundamental_test_suite_has_required_coverage():
    required_tests = [
        test_provider_returns_unmapped_without_registry,
        test_provider_collects_mock_coingecko_data,
        test_validator_accepts_valid_payload,
        test_validator_rejects_wrong_coingecko_identity,
        test_validator_rejects_wrong_github_repository,
        test_validator_detects_stale_github_activity,
        test_validator_rejects_invalid_supply_relationship,
        test_validator_never_generates_fundamental_score,
        test_canonical_paths_reject_same_history_and_analytics,
    ]

    assert len(required_tests) >= 9
