
"""
Fundamental Data Provider V1.0.1
Python 3.11+
Read-only public data collection. No score fabrication.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import requests


COINGECKO_API = "https://api.coingecko.com/api/v3"
DEFILLAMA_API = "https://api.llama.fi"
GITHUB_API = "https://api.github.com"


class FundamentalProviderError(RuntimeError):
    pass


class FundamentalDataProvider:
    def __init__(
        self,
        asset_registry: Optional[dict[str, dict[str, str]]] = None,
        timeout: int = 15,
        session: Optional[requests.Session] = None,
    ):
        if timeout <= 0:
            raise ValueError("timeout must be positive")

        self.registry = asset_registry or {}
        self.timeout = timeout
        self.session = session or requests.Session()
        self._owns_session = session is None

        self.session.headers.update({
            "Accept": "application/json",
            "User-Agent": "Advanced-Binance-Spot-Scanner/4.0",
        })

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _validate_symbol(symbol: str) -> str:
        if not isinstance(symbol, str):
            raise ValueError("Symbol must be a string")

        value = symbol.strip().upper()

        if not value.endswith("USDT") or len(value) <= 4:
            raise ValueError("Only Binance Spot USDT symbols are supported")

        if not value[:-4].isalnum():
            raise ValueError("Invalid trading symbol")

        return value

    def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = self.session.get(
                url,
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise FundamentalProviderError(
                f"Source request failed: {url}"
            ) from exc
        except ValueError as exc:
            raise FundamentalProviderError(
                f"Source returned invalid JSON: {url}"
            ) from exc

        if not isinstance(data, dict):
            raise FundamentalProviderError(
                "Source response must be a JSON object"
            )

        return data

    def _fetch_coingecko(self, coin_id: str) -> dict[str, Any]:
        url = (
            f"{COINGECKO_API}/coins/{coin_id}"
            "?localization=false"
            "&tickers=false"
            "&market_data=true"
            "&community_data=true"
            "&developer_data=true"
            "&sparkline=false"
        )

        data = self._get_json(url)

        market = data.get("market_data") or {}
        community = data.get("community_data") or {}
        developer = data.get("developer_data") or {}

        return {
            "source": "CoinGecko",
            "source_url": url,
            "retrieved_at": self._utc_now(),
            "coin_id": data.get("id"),
            "name": data.get("name"),
            "symbol": str(data.get("symbol", "")).upper(),
            "market_data": {
                "market_cap_usd": (
                    market.get("market_cap") or {}
                ).get("usd"),
                "fully_diluted_valuation_usd": (
                    market.get("fully_diluted_valuation") or {}
                ).get("usd"),
                "circulating_supply": market.get(
                    "circulating_supply"
                ),
                "total_supply": market.get("total_supply"),
                "max_supply": market.get("max_supply"),
                "total_volume_24h_usd": (
                    market.get("total_volume") or {}
                ).get("usd"),
                "price_usd": (
                    market.get("current_price") or {}
                ).get("usd"),
                "market_cap_rank": market.get(
                    "market_cap_rank"
                ),
            },
            "community_data": {
                "twitter_followers": community.get(
                    "twitter_followers"
                ),
                "reddit_subscribers": community.get(
                    "reddit_subscribers"
                ),
                "telegram_users": community.get(
                    "telegram_channel_user_count"
                ),
            },
            "developer_data": {
                "github_stars": developer.get("stars"),
                "github_forks": developer.get("forks"),
                "github_subscribers": developer.get("subscribers"),
                "github_total_issues": developer.get("total_issues"),
                "github_closed_issues": developer.get("closed_issues"),
                "github_pull_requests_merged": developer.get(
                    "pull_requests_merged"
                ),
                "github_commits_4w": developer.get(
                    "commit_count_4_weeks"
                ),
            },
        }

    def _fetch_defillama(self, slug: str) -> dict[str, Any]:
        url = f"{DEFILLAMA_API}/protocol/{slug}"
        data = self._get_json(url)

        return {
            "source": "DefiLlama",
            "source_url": url,
            "retrieved_at": self._utc_now(),
            "name": data.get("name"),
            "symbol": data.get("symbol"),
            "category": data.get("category"),
            "chains": data.get("chains"),
            "tvl": data.get("tvl"),
            "chain_tvls": data.get("chainTvls"),
            "audits": data.get("audits"),
            "audit_links": data.get("audit_links"),
            "github": data.get("github"),
            "url": data.get("url"),
        }

    def _fetch_github(self, repository: str) -> dict[str, Any]:
        if repository.count("/") != 1:
            raise ValueError(
                "GitHub repository must be owner/repository"
            )

        owner, name = repository.split("/", 1)

        if not owner or not name:
            raise ValueError("Invalid GitHub repository mapping")

        url = f"{GITHUB_API}/repos/{owner}/{name}"
        data = self._get_json(url)

        return {
            "source": "GitHub",
            "source_url": url,
            "retrieved_at": self._utc_now(),
            "full_name": data.get("full_name"),
            "stars": data.get("stargazers_count"),
            "forks": data.get("forks_count"),
            "open_issues": data.get("open_issues_count"),
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
            "pushed_at": data.get("pushed_at"),
            "archived": data.get("archived"),
            "disabled": data.get("disabled"),
            "license": (
                data.get("license") or {}
            ).get("spdx_id"),
        }

    def collect(self, symbol: str) -> dict[str, Any]:
        normalized = self._validate_symbol(symbol)

        mapping = self.registry.get(normalized)

        if not isinstance(mapping, dict):
            return {
                "symbol": normalized,
                "status": "UNMAPPED",
                "retrieved_at": self._utc_now(),
                "sources": {},
                "errors": [
                    "No verified project mapping exists for this symbol."
                ],
                "score": None,
                "score_note": (
                    "No verified project mapping exists. "
                    "No fundamental score is generated."
                ),
            }

        sources: dict[str, Any] = {}
        errors: list[str] = []

        coin_id = mapping.get("coingecko_id")
        if coin_id:
            try:
                sources["coingecko"] = self._fetch_coingecko(
                    coin_id
                )
            except Exception as exc:
                errors.append(f"CoinGecko: {exc}")

        protocol_slug = mapping.get("defillama_slug")
        if protocol_slug:
            try:
                sources["defillama"] = self._fetch_defillama(
                    protocol_slug
                )
            except Exception as exc:
                errors.append(f"DefiLlama: {exc}")

        github_repo = mapping.get("github_repo")
        if github_repo:
            try:
                sources["github"] = self._fetch_github(
                    github_repo
                )
            except Exception as exc:
                errors.append(f"GitHub: {exc}")

        if not mapping:
            status = "UNMAPPED"
        elif sources and errors:
            status = "PARTIAL"
        elif sources:
            status = "COLLECTED"
        else:
            status = "FAILED"

        return {
            "symbol": normalized,
            "project_name": mapping.get(
                "project_name", "Unknown Project"
            ),
            "mapping": dict(mapping),
            "status": status,
            "retrieved_at": self._utc_now(),
            "sources": sources,
            "errors": errors,
            "score": None,
            "score_note": (
                "Raw source facts only. No automatic fundamental "
                "score is generated."
            ),
        }

    def close(self) -> None:
        if self._owns_session:
            self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
