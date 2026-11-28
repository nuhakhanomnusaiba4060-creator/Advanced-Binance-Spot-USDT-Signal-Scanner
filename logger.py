
"""
File: logger.py
Project: Binance Spot Smart Signal Scanner V4
Version: 4.0.0
Python: 3.11+

Central logging system.
Uses Python standard library only.
"""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parent
LOG_DIRECTORY = PROJECT_ROOT / "logs"

LOG_FILE = LOG_DIRECTORY / "scanner.log"
ERROR_LOG_FILE = LOG_DIRECTORY / "errors.log"

MAX_LOG_SIZE = 5 * 1024 * 1024
BACKUP_COUNT = 5

DEFAULT_LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

_lock = Lock()
_initialized = False


def _resolve_level(level: str) -> int:
    resolved = getattr(logging, level.upper(), None)

    if not isinstance(resolved, int):
        return logging.INFO

    return resolved


def _create_handler(
    file_path: Path,
    level: int,
) -> RotatingFileHandler:
    handler = RotatingFileHandler(
        filename=file_path,
        maxBytes=MAX_LOG_SIZE,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
        delay=True,
    )

    handler.setLevel(level)

    handler.setFormatter(
        logging.Formatter(
            fmt=(
                "%(asctime)s | %(levelname)s | "
                "%(name)s | %(message)s"
            ),
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )

    return handler


def setup_logging(
    level: Optional[str] = None,
) -> logging.Logger:
    """
    Initialize the central logging system.

    Safe to call multiple times.
    """

    global _initialized

    with _lock:
        root_logger = logging.getLogger("v4_scanner")

        if _initialized:
            return root_logger

        log_level = _resolve_level(
            level or DEFAULT_LOG_LEVEL
        )

        try:
            LOG_DIRECTORY.mkdir(
                parents=True,
                exist_ok=True,
            )

            root_logger.setLevel(logging.DEBUG)
            root_logger.propagate = False

            console_handler = logging.StreamHandler(
                sys.stdout
            )
            console_handler.setLevel(log_level)
            console_handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s | %(levelname)s | "
                    "%(name)s | %(message)s",
                    datefmt="%H:%M:%S",
                )
            )

            root_logger.addHandler(console_handler)

            root_logger.addHandler(
                _create_handler(
                    LOG_FILE,
                    log_level,
                )
            )

            root_logger.addHandler(
                _create_handler(
                    ERROR_LOG_FILE,
                    logging.ERROR,
                )
            )

            _initialized = True

        except OSError as exc:
            # Logging failure must not crash the scanner.
            fallback = logging.getLogger("v4_scanner_fallback")
            fallback.setLevel(logging.INFO)

            if not fallback.handlers:
                handler = logging.StreamHandler(sys.stderr)
                handler.setFormatter(
                    logging.Formatter(
                        "%(levelname)s | %(message)s"
                    )
                )
                fallback.addHandler(handler)

            fallback.error(
                "File logging initialization failed: %s",
                exc,
            )

            return fallback

        return root_logger


def get_logger(name: str = "main") -> logging.Logger:
    """
    Return a named child logger.
    """

    root_logger = setup_logging()

    if root_logger.name == "v4_scanner_fallback":
        return root_logger

    return root_logger.getChild(name)


def log_exception(
    logger: logging.Logger,
    message: str,
    exc: Optional[BaseException] = None,
) -> None:
    """
    Record an exception with traceback.
    """

    if exc is not None:
        logger.error(
            "%s: %s",
            message,
            exc,
            exc_info=(
                type(exc),
                exc,
                exc.__traceback__,
            ),
        )
    else:
        logger.exception(message)


if __name__ == "__main__":
    logger = get_logger("self_test")

    logger.info("V4 logging system initialized.")
    logger.warning("Logging warning test.")

    try:
        raise ValueError("Example test exception")
    except ValueError as exc:
        log_exception(
            logger,
            "Logging exception test",
            exc,
        )

    print("Logger self-test completed.")
