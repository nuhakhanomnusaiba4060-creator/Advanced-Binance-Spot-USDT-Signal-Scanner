
"""
File: execution_config.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0

Purpose:
- Secure execution configuration.
- Binance Spot Testnet by default.
- Production trading disabled by default.
- Spot BUY/SELL only.
"""

import os
from dataclasses import dataclass


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in {
        "1", "true", "yes", "on"
    }


@dataclass(frozen=True)
class ExecutionConfig:

    # Environment
    TESTNET: bool = _env_bool(
        "BINANCE_TESTNET", True
    )

    # Production safety lock
    ENABLE_ORDER_EXECUTION: bool = _env_bool(
        "ENABLE_ORDER_EXECUTION", False
    )

    ENABLE_PRODUCTION: bool = _env_bool(
        "ENABLE_PRODUCTION", False
    )

    # Credentials
    API_KEY: str = os.getenv(
        "BINANCE_API_KEY", ""
    )

    API_SECRET: str = os.getenv(
        "BINANCE_API_SECRET", ""
    )

    # API endpoints
    TESTNET_BASE_URL: str = (
        "https://testnet.binance.vision"
    )

    PRODUCTION_BASE_URL: str = (
        "https://api.binance.com"
    )

    # Risk limits
    CAPITAL_USDT: str = os.getenv(
        "EXECUTION_CAPITAL_USDT", "100"
    )

    RISK_PERCENT: str = os.getenv(
        "EXECUTION_RISK_PERCENT", "1"
    )

    MAX_POSITION_USDT: str = os.getenv(
        "MAX_POSITION_USDT", "50"
    )

    MAX_OPEN_POSITIONS: int = int(
        os.getenv("MAX_OPEN_POSITIONS", "3")
    )

    MAX_DAILY_LOSS_USDT: str = os.getenv(
        "MAX_DAILY_LOSS_USDT", "3"
    )

    # Execution protection
    RECV_WINDOW: int = 5000

    REQUEST_TIMEOUT: int = 10

    MAX_RETRIES: int = 3

    KILL_SWITCH: bool = _env_bool(
        "EXECUTION_KILL_SWITCH", True
    )

    # Spot-only restrictions
    ALLOW_FUTURES: bool = False
    ALLOW_MARGIN: bool = False
    ALLOW_SHORT_SELLING: bool = False

    @property
    def base_url(self) -> str:
        if self.TESTNET:
            return self.TESTNET_BASE_URL

        return self.PRODUCTION_BASE_URL

    def validate(self) -> None:

        if self.ALLOW_FUTURES:
            raise ValueError(
                "Futures trading is prohibited."
            )

        if self.ALLOW_MARGIN:
            raise ValueError(
                "Margin trading is prohibited."
            )

        if self.ALLOW_SHORT_SELLING:
            raise ValueError(
                "Short selling is prohibited."
            )

        if self.MAX_OPEN_POSITIONS < 1:
            raise ValueError(
                "MAX_OPEN_POSITIONS must be >= 1."
            )

        if self.RECV_WINDOW > 60000:
            raise ValueError(
                "Invalid Binance recvWindow."
            )

        if not self.TESTNET:

            if not self.ENABLE_PRODUCTION:
                raise ValueError(
                    "Production execution is locked."
                )

            raise ValueError(
                "Production execution requires "
                "a separate verified safety approval."
            )

        if self.ENABLE_ORDER_EXECUTION:

            if self.KILL_SWITCH:
                raise ValueError(
                    "Execution blocked: Kill Switch ON."
                )

            if not self.API_KEY or not self.API_SECRET:
                raise ValueError(
                    "Testnet API credentials missing."
                )


EXECUTION_CONFIG = ExecutionConfig()
