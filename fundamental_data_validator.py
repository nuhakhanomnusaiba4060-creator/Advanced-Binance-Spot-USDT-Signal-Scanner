
"""
Fundamental Data Validator V1.0.0
Validates raw source evidence. Does not generate scores.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any


class FundamentalDataValidationError(ValueError):
    pass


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
        if not isinstance(value, str):
            return None

        try:
            parsed = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except ValueError:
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

        return math.isfinite(float(value)) and value >= 0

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
        errors: list[str],
    ) -> None:
        for group_name in self.NUMERIC_FIELDS:
            self._validate_numeric_group(
                "coingecko",
                group_name,
                data.get(group_name),
                errors,
            )

        market = data.get("market_data", {})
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

    def _validate_defillama(
        self,
        data: dict[str, Any],
        errors: list[str],
    ) -> None:
        tvl = data.get("tvl")

        if tvl is not None and not isinstance(tvl, list):
            errors.append(
                "DefiLlama TVL history must be a list"
            )
            return

        if isinstance(tvl, list):
            for item in tvl:
                if not isinstance(item, dict):
                    errors.append(
                        "Invalid DefiLlama TVL record"
                    )
                    continue

                value = item.get("totalLiquidityUSD")
                timestamp = item.get("date")

                if value is not None and not self._valid_number(value):
                    errors.append(
                        "Invalid DefiLlama TVL value"
                    )

                if timestamp is not None:
                    if (
                        isinstance(timestamp, bool)
                        or not isinstance(timestamp, (int, float))
                        or timestamp <= 0
                    ):
                        errors.append(
                            "Invalid DefiLlama TVL timestamp"
                        )

    def _validate_github(
        self,
        data: dict[str, Any],
        errors: list[str],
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

    def validate(
        self,
        payload: dict[str, Any],
        expected_symbol: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []

        if not isinstance(payload, dict):
            raise FundamentalDataValidationError(
                "Payload must be a dictionary"
            )

        symbol = payload.get("symbol")

        if not isinstance(symbol, str) or not symbol.endswith("USDT"):
            errors.append(
                "Only USDT symbols are accepted"
            )

        if expected_symbol:
            if symbol != expected_symbol.upper():
                errors.append(
                    "Payload symbol does not match requested symbol"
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

        for source_name, source_data in sources.items():
            source_count += 1

            if not isinstance(source_data, dict):
                errors.append(
                    f"{source_name} source data must be an object"
                )
                continue

            retrieved_at = self._parse_time(
                source_data.get("retrieved_at")
            )

            if retrieved_at is None:
                errors.append(
                    f"{source_name} retrieval timestamp is missing or invalid"
                )
            else:
                age_hours = (
                    current_time - retrieved_at
                ).total_seconds() / 3600

                if age_hours < -1:
                    errors.append(
                        f"{source_name} timestamp is in the future"
                    )
                elif age_hours > self.max_retrieval_age_hours:
                    warnings.append(
                        f"{source_name} retrieval timestamp is stale"
                    )

            before = len(errors)

            if source_name == "coingecko":
                self._validate_coingecko(
                    source_data,
                    errors,
                )
            elif source_name == "defillama":
                self._validate_defillama(
                    source_data,
                    errors,
                )
            elif source_name == "github":
                self._validate_github(
                    source_data,
                    errors,
                )
            else:
                warnings.append(
                    f"Unrecognized source: {source_name}"
                )

            if len(errors) == before:
                valid_source_count += 1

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
            "symbol": symbol,
            "valid": valid,
            "status": status,
            "source_count": source_count,
            "valid_source_count": valid_source_count,
            "errors": errors,
            "warnings": warnings,
            "validated_at": current_time.isoformat(),
            "fundamental_score": None,
            "score_generated": False,
        }
