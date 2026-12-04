
"""
File: telegram_bot.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.0
Python: 3.11+

Purpose:
Reliable Telegram notification service.

Features:
- Telegram Bot API integration.
- Signal and report delivery.
- Long-message splitting.
- Retry handling for temporary API failures.
- Environment-variable based credentials.
- No credential leakage in logs.
- Spot-only notification wording.

This module does not generate or execute trades.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional
import logging
import os
import time

import requests


@dataclass
class TelegramResult:
    success: bool
    message: str
    message_id: Optional[int] = None
    error: Optional[str] = None
    chunks_sent: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "message": self.message,
            "message_id": self.message_id,
            "error": self.error,
            "chunks_sent": self.chunks_sent,
        }


class TelegramError(Exception):
    """Telegram API communication error."""


class TelegramBot:
    """
    Telegram notification client.

    Environment variables:
        TELEGRAM_BOT_TOKEN
        TELEGRAM_CHAT_ID

    Optional:
        TELEGRAM_ENABLED
        TELEGRAM_TIMEOUT
        TELEGRAM_MAX_RETRIES

    No Binance API credentials are required.
    """

    VERSION = "4.0.0"

    API_BASE = "https://api.telegram.org"

    MAX_MESSAGE_LENGTH = 4000

    DEFAULT_TIMEOUT = 15
    DEFAULT_MAX_RETRIES = 3

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        *,
        enabled: Optional[bool] = None,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        logger: Optional[logging.Logger] = None,
        session: Optional[requests.Session] = None,
    ) -> None:

        self.token = (
            token or os.getenv("TELEGRAM_BOT_TOKEN", "")
        ).strip()

        self.chat_id = (
            chat_id or os.getenv("TELEGRAM_CHAT_ID", "")
        ).strip()

        if enabled is None:
            enabled = (
                os.getenv(
                    "TELEGRAM_ENABLED",
                    "true",
                ).strip().lower()
                in ("true", "1", "yes", "on")
            )

        self.enabled = bool(enabled)

        self.timeout = max(3, int(timeout))

        self.max_retries = max(
            0,
            min(5, int(max_retries)),
        )

        self.logger = logger or logging.getLogger(
            "binance_spot_v4.telegram"
        )

        self.session = session or requests.Session()

        self._last_message_id: Optional[int] = None

        if self.enabled and not self.is_configured():
            self.logger.warning(
                "Telegram notifications enabled but credentials are missing."
            )

    # --------------------------------------------------
    # Configuration
    # --------------------------------------------------

    def is_configured(self) -> bool:

        return bool(
            self.token
            and self.chat_id
        )

    def is_enabled(self) -> bool:

        return self.enabled and self.is_configured()

    def health_check(self) -> dict[str, Any]:

        return {
            "version": self.VERSION,
            "enabled": self.enabled,
            "configured": self.is_configured(),
            "ready": self.is_enabled(),
            "credentials_exposed": False,
        }

    # --------------------------------------------------
    # API communication
    # --------------------------------------------------

    def _api_url(self, method: str) -> str:

        if not self.token:
            raise TelegramError(
                "Telegram bot token is not configured."
            )

        return (
            f"{self.API_BASE}/bot{self.token}/{method}"
        )

    def _request(
        self,
        method: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:

        url = self._api_url(method)

        last_error = "Unknown Telegram error."

        for attempt in range(self.max_retries + 1):

            try:

                response = self.session.post(
                    url,
                    json=payload or {},
                    timeout=self.timeout,
                )

                try:
                    data = response.json()
                except ValueError:
                    data = {}

                if response.status_code == 200:

                    if data.get("ok") is True:
                        return data

                    description = str(
                        data.get(
                            "description",
                            "Telegram API rejected the request.",
                        )
                    )

                    error_code = data.get("error_code")

                    last_error = (
                        f"Telegram API error {error_code}: "
                        f"{description}"
                    )

                    # Retry only temporary server failures.
                    if (
                        isinstance(error_code, int)
                        and error_code >= 500
                        and attempt < self.max_retries
                    ):
                        time.sleep(
                            min(2 ** attempt, 8)
                        )
                        continue

                    raise TelegramError(last_error)

                if response.status_code == 429:

                    retry_after = 1

                    parameters = data.get(
                        "parameters",
                        {},
                    )

                    if isinstance(parameters, dict):

                        try:
                            retry_after = max(
                                1,
                                int(
                                    parameters.get(
                                        "retry_after",
                                        1,
                                    )
                                ),
                            )
                        except (TypeError, ValueError):
                            retry_after = 1

                    last_error = (
                        "Telegram rate limit exceeded."
                    )

                    if attempt < self.max_retries:
                        time.sleep(
                            min(retry_after, 30)
                        )
                        continue

                    raise TelegramError(last_error)

                if response.status_code >= 500:

                    last_error = (
                        f"Telegram server error: "
                        f"HTTP {response.status_code}"
                    )

                    if attempt < self.max_retries:
                        time.sleep(
                            min(2 ** attempt, 8)
                        )
                        continue

                    raise TelegramError(last_error)

                # HTTP 400, 401, 403 and other client errors
                # are not blindly retried.
                raise TelegramError(
                    f"Telegram HTTP error: "
                    f"{response.status_code}"
                )

            except requests.Timeout:

                last_error = "Telegram request timed out."

            except requests.ConnectionError:

                last_error = (
                    "Unable to connect to Telegram."
                )

            except requests.RequestException:

                last_error = (
                    "Telegram network request failed."
                )

            if attempt < self.max_retries:

                time.sleep(
                    min(2 ** attempt, 8)
                )

        raise TelegramError(last_error)

    # --------------------------------------------------
    # Message preparation
    # --------------------------------------------------

    @staticmethod
    def _split_message(
        message: str,
        max_length: int = MAX_MESSAGE_LENGTH,
    ) -> list[str]:

        if not isinstance(message, str):
            raise TypeError(
                "Telegram message must be a string."
            )

        message = message.strip()

        if not message:
            raise ValueError(
                "Telegram message cannot be empty."
            )

        if max_length < 100:
            raise ValueError(
                "Message chunk length is too small."
            )

        chunks: list[str] = []

        while len(message) > max_length:

            split_at = message.rfind(
                "\n",
                0,
                max_length,
            )

            if split_at < max_length // 2:

                split_at = message.rfind(
                    " ",
                    0,
                    max_length,
                )

            if split_at < max_length // 2:
                split_at = max_length

            chunk = message[:split_at].strip()

            if chunk:
                chunks.append(chunk)

            message = message[split_at:].strip()

        if message:
            chunks.append(message)

        return chunks

    # --------------------------------------------------
    # Public message methods
    # --------------------------------------------------

    def send_message(
        self,
        message: str,
        *,
        disable_notification: bool = False,
    ) -> TelegramResult:

        if not self.enabled:

            return TelegramResult(
                success=False,
                message="Telegram notifications are disabled.",
                error="DISABLED",
            )

        if not self.is_configured():

            return TelegramResult(
                success=False,
                message="Telegram is not configured.",
                error="MISSING_CREDENTIALS",
            )

        try:

            chunks = self._split_message(
                message,
                self.MAX_MESSAGE_LENGTH,
            )

        except (TypeError, ValueError) as exc:

            return TelegramResult(
                success=False,
                message="Invalid Telegram message.",
                error=str(exc),
            )

        sent = 0
        last_message_id = None

        for index, chunk in enumerate(chunks):

            payload = {
                "chat_id": self.chat_id,
                "text": chunk,
                "disable_notification": bool(
                    disable_notification
                ),
                "disable_web_page_preview": True,
            }

            try:

                response = self._request(
                    "sendMessage",
                    payload,
                )

                result = response.get(
                    "result",
                    {},
                )

                message_id = result.get("message_id")

                if isinstance(message_id, int):
                    last_message_id = message_id
                    self._last_message_id = message_id

                sent += 1

            except TelegramError as exc:

                # Do not claim the entire message was delivered
                # if only some chunks were sent.
                self.logger.error(
                    "Telegram delivery failed at chunk %s/%s: %s",
                    index + 1,
                    len(chunks),
                    str(exc),
                )

                return TelegramResult(
                    success=False,
                    message="Telegram message delivery incomplete.",
                    message_id=last_message_id,
                    error=str(exc),
                    chunks_sent=sent,
                )

        self.logger.info(
            "Telegram message delivered. Chunks: %s",
            sent,
        )

        return TelegramResult(
            success=True,
            message="Telegram message delivered.",
            message_id=last_message_id,
            chunks_sent=sent,
        )

    def send_signal(
        self,
        message: str,
    ) -> TelegramResult:
        """
        Send a Spot BUY signal notification.

        The supplied message should already be formatted
        by message_formatter.py.
        """

        if not isinstance(message, str):
            return TelegramResult(
                success=False,
                message="Invalid signal message.",
                error="MESSAGE_MUST_BE_STRING",
            )

        return self.send_message(message)

    def send_report(
        self,
        message: str,
    ) -> TelegramResult:
        """Send analytics or performance report."""

        return self.send_message(
            message,
            disable_notification=True,
        )

    def send_alert(
        self,
        message: str,
    ) -> TelegramResult:
        """Send important operational alert."""

        return self.send_message(
            message,
            disable_notification=False,
        )

    # --------------------------------------------------
    # Telegram bot information
    # --------------------------------------------------

    def get_me(self) -> dict[str, Any]:

        if not self.is_configured():
            raise TelegramError(
                "Telegram is not configured."
            )

        response = self._request(
            "getMe",
            {},
        )

        result = response.get("result", {})

        # Do not return the bot token.
        return {
            "id": result.get("id"),
            "is_bot": result.get("is_bot"),
            "first_name": result.get("first_name"),
            "username": result.get("username"),
        }

    # --------------------------------------------------
    # Resource cleanup
    # --------------------------------------------------

    def close(self) -> None:

        try:
            self.session.close()
        except Exception:
            self.logger.warning(
                "Unable to close Telegram session."
            )

    def __enter__(self):

        return self

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback_object,
    ):

        self.close()
        return False

# ============================================================
# Integration Wrapper for main.py
# ============================================================

def send_signals(signals: list) -> int:
    """
    Wrapper function to match main.py's expected interface.
    Takes a list of ranked signals, formats them, and sends via Telegram.
    """
    if not signals:
        return 0

    # message_formatter মডিউলটি ইম্পোর্ট করার চেষ্টা করি
    try:
        import message_formatter
    except ImportError:
        message_formatter = None

    bot = TelegramBot()
    if not bot.is_enabled():
        return 0

    sent_count = 0

    for signal in signals:
        # যদি message_formatter থাকে, তবে সুন্দর ফরম্যাটে মেসেজ বানাবে
        if message_formatter and hasattr(message_formatter, "format_signal"):
            text = message_formatter.format_signal(signal)
        else:
            # ফলব্যাক (Fallback): যদি ফরম্যাটার না থাকে, সাধারণ টেক্সট
            symbol = getattr(signal, "symbol", "UNKNOWN")
            classification = getattr(signal, "classification", "BUY")
            text = f"🚀 <b>{classification}</b> Signal\nSymbol: {symbol}"

        # মেসেজ পাঠানো
        result = bot.send_signal(text)
        if result.success:
            sent_count += 1

    return sent_count
    
