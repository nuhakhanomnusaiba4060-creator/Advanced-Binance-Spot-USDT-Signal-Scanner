
"""
Binance Spot Smart Signal Scanner V4
Main Application Entry Point

Version: 1.0.0

Responsibilities:
- Application startup
- Environment validation
- Core module preflight
- Safe scanner initialization boundary
- Clear failure reporting

No signal is generated unless the complete pipeline
has been explicitly connected and validated.
"""

from __future__ import annotations

import importlib
import logging
import os
import sys
from typing import Any


PROJECT_NAME = "Binance Spot Smart Signal Scanner V4"
PROJECT_VERSION = "4.0.0"

LOGGER_NAME = "v4.main"

CORE_MODULES = (
    "config",
    "logger",
    "models",
    "utils",
    "binance_client",
    "market_data",
    "orderbook_engine",
    "data_validator",
    "coin_selector",
    "market_filter",
    "btc_regime",
    "technical_engine",
    "structure_engine",
    "volume_engine",
    "liquidity_engine",
    "fundamental_engine",
    "scoring_engine",
    "entry_engine",
    "risk_manager",
    "signal_validator",
    "signal_ranker",
    "scanner",
    "telegram_bot",
    "message_formatter",
    "signal_tracker",
    "signal_analytics",
    "backtest_engine",
    "performance_metrics",
)

REQUIRED_ENVIRONMENT = (
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
)


class StartupError(RuntimeError):
    """Raised when the application cannot start safely."""


def setup_logging() -> logging.Logger:
    """
    Initialize application logging.

    Uses project logger when available.
    Falls back to standard Python logging.
    """
    try:
        logger_module = importlib.import_module("logger")

        setup_function = getattr(
            logger_module,
            "setup_logger",
            None,
        )

        if callable(setup_function):
            result = setup_function(LOGGER_NAME)

            if isinstance(result, logging.Logger):
                return result

        get_function = getattr(
            logger_module,
            "get_logger",
            None,
        )

        if callable(get_function):
            result = get_function(LOGGER_NAME)

            if isinstance(result, logging.Logger):
                return result

    except Exception:
        pass

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s | %(levelname)s | "
            "%(name)s | %(message)s"
        ),
    )

    return logging.getLogger(LOGGER_NAME)


def import_core_modules(
    logger: logging.Logger,
) -> dict[str, Any]:
    """
    Import all required project modules.

    Returns:
        Dictionary containing imported modules.

    Raises:
        StartupError if any required module fails.
    """
    imported = {}
    failures = []

    for module_name in CORE_MODULES:
        try:
            imported[module_name] = importlib.import_module(
                module_name
            )

            logger.info(
                "Module loaded: %s",
                module_name,
            )

        except Exception as exc:
            failures.append(
                f"{module_name}: {type(exc).__name__}: {exc}"
            )

            logger.exception(
                "Module import failed: %s",
                module_name,
            )

    if failures:
        details = "\n".join(failures)

        raise StartupError(
            "Core module import validation failed:\n"
            + details
        )

    return imported


def validate_configuration(
    modules: dict[str, Any],
    logger: logging.Logger,
) -> None:
    """
    Perform basic configuration validation.

    Does not print or expose secret values.
    """
    config = modules.get("config")

    if config is None:
        raise StartupError(
            "Configuration module is unavailable."
        )

    spot_only = None

    for attribute in (
        "SPOT_ONLY",
        "BINANCE_SPOT_ONLY",
        "SPOT_TRADING_ONLY",
    ):
        if hasattr(config, attribute):
            spot_only = getattr(config, attribute)
            break

    if spot_only is False:
        raise StartupError(
            "Spot-only safety configuration is disabled."
        )

    if spot_only is None:
        logger.warning(
            "No recognized explicit Spot-only setting found. "
            "Final configuration audit is required."
        )

    base_url = getattr(
        config,
        "BINANCE_BASE_URL",
        None,
    )

    if base_url is not None:
        if "binance" not in str(base_url).lower():
            raise StartupError(
                "Unexpected Binance API base URL."
            )

        if "fapi" in str(base_url).lower():
            raise StartupError(
                "Futures API endpoint is not permitted."
            )

    logger.info(
        "Basic configuration validation completed."
    )


def validate_environment(
    logger: logging.Logger,
) -> None:
    """
    Check required environment variables.

    Telegram credentials are checked only when Telegram
    delivery is explicitly enabled.
    """
    telegram_enabled = (
        os.getenv("TELEGRAM_ENABLED", "false")
        .strip()
        .lower()
        in ("1", "true", "yes", "on")
    )

    if not telegram_enabled:
        logger.info(
            "Telegram delivery is disabled."
        )
        return

    missing = [
        name
        for name in REQUIRED_ENVIRONMENT
        if not os.getenv(name)
    ]

    if missing:
        raise StartupError(
            "Missing required Telegram environment variables: "
            + ", ".join(missing)
        )

    logger.info(
        "Telegram environment validation completed."
    )


def validate_pipeline_boundary(
    modules: dict[str, Any],
    logger: logging.Logger,
) -> None:
    """
    Prevent accidental execution of an unconnected scanner.

    The scanner module currently exposes the orchestration
    boundary. Its concrete stage handlers must be wired only
    after verifying every engine's actual public API.
    """
    scanner_module = modules.get("scanner")

    if scanner_module is None:
    raise StartupError(
        "Scanner module is unavailable."
    )

scanner_class = getattr(
    scanner_module,
    "Scanner",
    None,
)

if scanner_class is None:
    raise StartupError(
        "Scanner class was not found in scanner.py."
    )

logger.info(
    "Scanner orchestration class found and ready."
)

    if scanner_class is None:
        raise StartupError(
            "Scanner class was not found in scanner.py."
        )

    logger.info(
        "Scanner orchestration class found."
    )

    raise StartupError(
        "Scanner pipeline adapters are not yet connected. "
        "Execution is intentionally blocked to prevent "
        "unverified or incomplete trading signals."
    )


def run_preflight() -> int:
    """
    Run application startup checks.

    Returns:
        0 if preflight succeeds.
        1 if startup is blocked.
    """
    logger = setup_logging()

    logger.info("=" * 60)
    logger.info("%s", PROJECT_NAME)
    logger.info("Version: %s", PROJECT_VERSION)
    logger.info("Mode: Binance Spot only")
    logger.info("=" * 60)

    try:
        validate_environment(logger)

        modules = import_core_modules(logger)

        validate_configuration(
            modules,
            logger,
        )

        validate_pipeline_boundary(
            modules,
            logger,
        )

        return 0

    except StartupError as exc:
        logger.error(
            "APPLICATION STARTUP BLOCKED: %s",
            exc,
        )

        return 1

    except Exception:
        logger.exception(
            "Unexpected application startup failure."
        )

        return 1


def main() -> int:
    return run_preflight()


if __name__ == "__main__":
    sys.exit(main())
