
"""
Fundamental Data Validator V1.1.0
Project: Advanced Binance Spot USDT Signal Scanner V4

Purpose:
- Validate raw fundamental source evidence.
- Verify source identity against the asset registry mapping.
- Validate retrieval timestamps and GitHub development activity.
- Detect invalid supply, valuation, TVL and repository data.
- Never generate or fabricate fundamental scores.

Python 3.11+
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse


class FundamentalDataValidationError(ValueError):
    """Raised when fundamental validation input is invalid."""


class FundamentalDataValidator:
    NUMERIC_FIELDS = {
        "market_data": {
            "market_cap_usd",
            "fully_diluted_valuation_usd",
            "circulating_supply",
            "total_supply",
            "max_supply",
            "total_volume_24h_usd",
            "price_usd",
            "market_cap_rank",
        },
        "community_data": {
            "twitter_followers",
            "reddit_subscribers",
            "telegram_users",
        },
        "developer_data": {
            "github_stars",
            "github_forks",
            "github_subscribers",
            "github_total_issues",
            "github_closed_issues",
            "github_pull_requests_merged",
            "github_commits_4w",
        },
    }

    SUPPORTED_SOURCES = {
        "coingecko",
        "defillama",
        "github",
    }

    def __init__(
        self,
        max_retrieval_age_hours: int = 24,
        max_github_age_days: int = 30,
    ):
        if max_retrieval_age_hours <= 0:
            raise ValueError(
                "max_retrieval_age_hours must be positive"
            )

        if max_github_age_days <= 0:
            raise ValueError(
                "max_github_age_days must be positive"
            )

        self.max_retrieval_age_hours = (
            max_retrieval_age_hours
        )
        self.max_github_age_days = max_github_age_days

    @staticmethod
    def _parse_time(value: Any):
        if not isinstance(value, str) or not value.strip():
            return None

        try:
            parsed = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00")
            )
        except (ValueError, TypeError):
            return None

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _valid_number(value: Any) -> bool:
        if isinstance(value, bool):
            return False

        if not isinstance(value, (int, float)):
            return False

        return (
            math.isfinite(float(value))
            and float(value) >= 0
        )

    @staticmethod
    def _normalize_name(value: Any) -> str:
        if not isinstance(value, str):
            return ""

        return "".join(
            character.lower()
            for character in value.strip()
            if character.isalnum()
        )

    @staticmethod
    def _valid_source_url(value: Any) -> bool:
        if not isinstance(value, str):
            return False

        try:
            parsed = urlparse(value)
        except ValueError:
            return False

        return (
            parsed.scheme == "https"
            and bool(parsed.netloc)
        )

    def _validate_source_url(
        self,
        source_name: str,
        source_data: dict[str, Any],
        errors: list[str],
    ) -> None:
        source_url = source_data.get("source_url")

        if not self._valid_source_url(source_url):
            errors.append(
                f"{source_name} source URL is missing or invalid"
            )

    def _validate_retrieval_time(
        self,
        source_name: str,
        source_data: dict[str, Any],
        current_time: datetime,
        errors: list[str],
        warnings: list[str],
    ) -> None:
        retrieved_at = self._parse_time(
            source_data.get("retrieved_at")
        )

        if retrieved_at is None:
            errors.append(
                f"{source_name} retrieval timestamp is missing or invalid"
            )
            return

        age_hours = (
            current_time - retrieved_at
        ).total_seconds() / 3600

        if age_hours < -1:
            errors.append(
                f"{source_name} retrieval timestamp is in the future"
            )
        elif age_hours > self.max_retrieval_age_hours:
            warnings.append(
                f"{source_name} retrieval timestamp is stale"
            )

    def _validate_numeric_group(
        self,
        source_name: str,
        group_name: str,
        group: Any,
        errors: list[str],
    ) -> None:
        if not isinstance(group, dict):
            errors.append(
                f"{source_name}.{group_name} must be an object"
            )
            return

        for field in self.NUMERIC_FIELDS[group_name]:
            value = group.get(field)

            # Missing metrics remain unknown, not zero.
            if value is None:
                continue

            if not self._valid_number(value):
                errors.append(
                    f"Invalid numeric value: "
                    f"{source_name}.{group_name}.{field}"
                )

    def _validate_coingecko(
        self,
        data: dict[str, Any],
        expected_symbol: str,
        mapping: dict[str, Any],
        errors: list[str],
    ) -> None:
        for group_name in self.NUMERIC_FIELDS:
            self._validate_numeric_group(
                "coingecko",
                group_name,
                data.get(group_name),
                errors,
            )

        market = data.get("market_data")

        if not isinstance(market, dict):
            return

        circulating = market.get("circulating_supply")
        total = market.get("total_supply")
        maximum = market.get("max_supply")

        if (
            circulating is not None
            and total is not None
            and circulating > total
        ):
            errors.append(
                "Circulating supply exceeds total supply"
            )

        if (
            total is not None
            and maximum is not None
            and total > maximum
        ):
            errors.append(
                "Total supply exceeds maximum supply"
            )

        market_cap = market.get("market_cap_usd")
        fdv = market.get("fully_diluted_valuation_usd")

        if (
            market_cap is not None
            and fdv is not None
            and market_cap > 0
            and fdv > 0
            and fdv < market_cap * 0.5
        ):
            errors.append(
                "FDV is materially below market cap; verify source data"
            )

        source_symbol = data.get("symbol")

        if not isinstance(source_symbol, str) or not source_symbol:
            errors.append(
                "CoinGecko symbol is missing"
            )
        else:
            expected_base = expected_symbol[:-4].upper()

            if source_symbol.upper() != expected_base:
                errors.append(
                    "CoinGecko symbol does not match requested USDT asset"
                )

        expected_coin_id = mapping.get("coingecko_id")
        actual_coin_id = data.get("coin_id")

        if expected_coin_id and actual_coin_id:
            if str(expected_coin_id).lower() != str(actual_coin_id).lower():
                errors.append(
                    "CoinGecko ID does not match registry mapping"
                )

        elif expected_coin_id and not actual_coin_id:
            errors.append(
                "CoinGecko response is missing mapped coin ID"
            )

    def _validate_defillama(
        self,
        data: dict[str, Any],
        mapping: dict[str, Any],
        errors: list[str],
        warnings: list[str],
    ) -> None:
        tvl = data.get("tvl")

        if tvl is not None and not isinstance(tvl, list):
            errors.append(
                "DefiLlama TVL history must be a list"
            )
            return

        if isinstance(tvl, list):
            for index, item in enumerate(tvl):
                if not isinstance(item, dict):
                    errors.append(
                        f"Invalid DefiLlama TVL record at index {index}"
                    )
                    continue

                value = item.get("totalLiquidityUSD")
                timestamp = item.get("date")

                if value is not None and not self._valid_number(value):
                    errors.append(
                        f"Invalid DefiLlama TVL value at index {index}"
                    )

                if timestamp is not None:
                    if (
                        isinstance(timestamp, bool)
                        or not isinstance(timestamp, (int, float))
                        or not math.isfinite(float(timestamp))
                        or timestamp <= 0
                    ):
                        errors.append(
                            f"Invalid DefiLlama TVL timestamp at index {index}"
                        )

        expected_name = mapping.get("project_name")
        actual_name = data.get("name")

        if expected_name and actual_name:
            if (
                self._normalize_name(expected_name)
                != self._normalize_name(actual_name)
            ):
                warnings.append(
                    "DefiLlama project name differs from registry name; manual identity review required"
                )

        if not actual_name:
            warnings.append(
                "DefiLlama project name is missing"
            )

    def _validate_github(
        self,
        data: dict[str, Any],
        mapping: dict[str, Any],
        current_time: datetime,
        errors: list[str],
        warnings: list[str],
    ) -> None:
        for field in (
            "stars",
            "forks",
            "open_issues",
        ):
            value = data.get(field)

            if value is not None and not self._valid_number(value):
                errors.append(
                    f"Invalid GitHub field: {field}"
                )

        if data.get("archived") is True:
            errors.append(
                "GitHub repository is archived"
            )

        if data.get("disabled") is True:
            errors.append(
                "GitHub repository is disabled"
            )

        expected_repo = mapping.get("github_repo")
        actual_repo = data.get("full_name")

        if expected_repo and actual_repo:
            if str(expected_repo).lower() != str(actual_repo).lower():
                errors.append(
                    "GitHub repository does not match registry mapping"
                )

        elif expected_repo and not actual_repo:
            errors.append(
                "GitHub response is missing repository identity"
            )

        pushed_at = self._parse_time(
            data.get("pushed_at")
        )

        if pushed_at is None:
            warnings.append(
                "GitHub pushed_at timestamp is missing or invalid"
            )
            return

        age_days = (
            current_time - pushed_at
        ).total_seconds() / 86400

        if age_days < -1:
            errors.append(
                "GitHub pushed_at timestamp is in the future"
            )
        elif age_days > self.max_github_age_days:
            warnings.append(
                "GitHub repository has no recent push within the configured activity window"
            )

    def validate(
        self,
        payload: dict[str, Any],
        expected_symbol: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise FundamentalDataValidationError(
                "Payload must be a dictionary"
            )

        errors: list[str] = []
        warnings: list[str] = []

        symbol = payload.get("symbol")

        if (
            not isinstance(symbol, str)
            or not symbol.endswith("USDT")
            or len(symbol) <= 4
        ):
            errors.append(
                "Only valid Binance Spot USDT symbols are accepted"
            )

        normalized_symbol = (
            symbol.upper()
            if isinstance(symbol, str)
            else None
        )

        if expected_symbol:
            if (
                not isinstance(normalized_symbol, str)
                or normalized_symbol != expected_symbol.upper()
            ):
                errors.append(
                    "Payload symbol does not match requested symbol"
                )

        mapping = payload.get("mapping")

        if not isinstance(mapping, dict):
            mapping = {}
            warnings.append(
                "Registry mapping is missing; source identity checks are limited"
            )

        sources = payload.get("sources")

        if not isinstance(sources, dict):
            sources = {}
            errors.append(
                "Sources field must be an object"
            )

        current_time = now or datetime.now(timezone.utc)

        if current_time.tzinfo is None:
            current_time = current_time.replace(
                tzinfo=timezone.utc
            )

        current_time = current_time.astimezone(timezone.utc)

        source_count = 0
        valid_source_count = 0
        source_results: dict[str, str] = {}

        for source_name, source_data in sources.items():
            source_count += 1
            before_errors = len(errors)

            if source_name not in self.SUPPORTED_SOURCES:
                warnings.append(
                    f"Unrecognized source: {source_name}"
                )
                source_results[source_name] = "UNRECOGNIZED"
                continue

            if not isinstance(source_data, dict):
                errors.append(
                    f"{source_name} source data must be an object"
                )
                source_results[source_name] = "INVALID"
                continue

            self._validate_source_url(
                source_name,
                source_data,
                errors,
            )

            self._validate_retrieval_time(
                source_name,
                source_data,
                current_time,
                errors,
                warnings,
            )

            if source_name == "coingecko":
                if normalized_symbol:
                    self._validate_coingecko(
                        source_data,
                        normalized_symbol,
                        mapping,
                        errors,
                    )

            elif source_name == "defillama":
                self._validate_defillama(
                    source_data,
                    mapping,
                    errors,
                    warnings,
                )

            elif source_name == "github":
                self._validate_github(
                    source_data,
                    mapping,
                    current_time,
                    errors,
                    warnings,
                )

            if len(errors) == before_errors:
                valid_source_count += 1
                source_results[source_name] = "VALID"
            else:
                source_results[source_name] = "INVALID"

        if source_count == 0:
            warnings.append(
                "No fundamental sources were collected"
            )

        valid = (
            source_count > 0
            and valid_source_count > 0
            and not errors
        )

        if not valid:
            status = "INVALID"
        elif warnings:
            status = "VALID_WITH_WARNINGS"
        else:
            status = "VALID"

        return {
            "symbol": normalized_symbol,
            "valid": valid,
            "status": status,
            "source_count": source_count,
            "valid_source_count": valid_source_count,
            "source_results": source_results,
            "errors": errors,
            "warnings": warnings,
            "validated_at": current_time.isoformat(),
            "fundamental_score": None,
            "score_generated": False,
        }
