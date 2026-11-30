
"""
File: telegram_bot.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Python: 3.11+

Purpose:
- Send Binance Spot BUY signals to Telegram.
- Format signal details in Bengali.
- Support plain messages and reports.
- Split long messages safely.
- Never execute trades or place orders.

Security:
- Telegram credentials come from environment/config.py.
- No credentials are printed in logs.
"""

from __future__ import annotations

import html
import json
import logging
import time

from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import config


logger = logging.getLogger("spot_scanner_v4.telegram")


# =========================================================
# HELPERS
# =========================================================

def value_of(
    obj: Any,
    *names: str,
    default: Any = None,
) -> Any:
    if obj is None:
        return default

    for name in names:
        if isinstance(obj, dict):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)

        if value is not None:
            return value

    return default


def safe_text(value: Any, default: str = "তথ্য নেই") -> str:
    if value is None:
        return default

    text = str(value).strip()

    if not text:
        return default

    return html.escape(text, quote=True)


def number_text(
    value: Any,
    decimals: int = 8,
    suffix: str = "",
) -> str:
    if value is None:
        return "তথ্য নেই"

    try:
        number = float(value)
    except (TypeError, ValueError):
        return safe_text(value)

    if number != number or number in (float("inf"), float("-inf")):
        return "তথ্য নেই"

    return f"{number:,.{decimals}f}{suffix}"


def get_symbol(signal: Any) -> str:
    return str(
        value_of(signal, "symbol", default="")
        or ""
    ).upper()


def is_valid_spot_symbol(symbol: str) -> bool:
    symbol = str(symbol or "").upper()

    if not symbol.endswith("USDT") or len(symbol) <= 4:
        return False

    blocked = (
        "UPUSDT",
        "DOWNUSDT",
        "BULLUSDT",
        "BEARUSDT",
    )

    return not symbol.endswith(blocked)


# =========================================================
# TELEGRAM BOT
# =========================================================

class TelegramBot:

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        enabled: Optional[bool] = None,
        timeout: Optional[float] = None,
    ):
        self.token = (
            token if token is not None
            else config.TELEGRAM_BOT_TOKEN
        )

        self.chat_id = (
            chat_id if chat_id is not None
            else config.TELEGRAM_CHAT_ID
        )

        self.enabled = (
            enabled if enabled is not None
            else config.TELEGRAM_ENABLED
        )

        self.timeout = float(
            timeout if timeout is not None
            else config.TELEGRAM_TIMEOUT_SECONDS
        )

        self.base_url = (
            f"https://api.telegram.org/bot{self.token}"
            if self.token
            else ""
        )

        self.max_message_length = int(
            config.TELEGRAM_MAX_MESSAGE_LENGTH
        )

        if self.timeout <= 0:
            raise ValueError("Telegram timeout must be positive.")

    # -----------------------------------------------------
    # Configuration status
    # -----------------------------------------------------

    @property
    def is_configured(self) -> bool:
        return bool(
            self.enabled
            and self.token
            and self.chat_id
        )

    def status(self) -> dict:
        return {
            "enabled": bool(self.enabled),
            "configured": self.is_configured,
            "chat_id_configured": bool(self.chat_id),
            "token_configured": bool(self.token),
        }

    # -----------------------------------------------------
    # HTTP request
    # -----------------------------------------------------

    def _post(self, method: str, payload: dict) -> dict:
        if not self.is_configured:
            raise RuntimeError(
                "Telegram is not configured or is disabled."
            )

        url = f"{self.base_url}/{method}"

        body = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")

        request = Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "Binance-Spot-Scanner-V4",
            },
            method="POST",
        )

        try:
            with urlopen(
                request,
                timeout=self.timeout,
            ) as response:
                raw = response.read().decode("utf-8")
                result = json.loads(raw)

        except HTTPError as exc:
            # Do not log the URL: it contains the bot token.
            raise RuntimeError(
                f"Telegram HTTP error: {exc.code}"
            ) from exc

        except URLError as exc:
            raise RuntimeError(
                f"Telegram network error: {exc.reason}"
            ) from exc

        except TimeoutError as exc:
            raise RuntimeError(
                "Telegram request timed out."
            ) from exc

        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                "Telegram returned an invalid response."
            ) from exc

        if not isinstance(result, dict) or result.get("ok") is not True:
            description = (
                result.get("description", "Unknown Telegram API error")
                if isinstance(result, dict)
                else "Invalid Telegram API response"
            )

            raise RuntimeError(
                f"Telegram API rejected the request: {description}"
            )

        return result

    # -----------------------------------------------------
    # Message splitting
    # -----------------------------------------------------

    def _split_message(self, message: str) -> list[str]:
        message = str(message or "").strip()

        if not message:
            return []

        limit = self.max_message_length

        if limit < 100:
            raise ValueError(
                "Telegram message length limit is too small."
            )

        chunks = []

        while len(message) > limit:
            split_at = message.rfind("\n", 0, limit)

            if split_at < limit // 2:
                split_at = limit

            chunks.append(message[:split_at].strip())
            message = message[split_at:].strip()

        if message:
            chunks.append(message)

        return chunks

    # -----------------------------------------------------
    # Send message
    # -----------------------------------------------------

    def send_message(
        self,
        message: str,
        parse_mode: Optional[str] = None,
        disable_notification: bool = False,
    ) -> bool:

        if not self.enabled:
            logger.info("Telegram delivery disabled.")
            return False

        if not self.is_configured:
            logger.warning(
                "Telegram message skipped: credentials are not configured."
            )
            return False

        chunks = self._split_message(message)

        if not chunks:
            logger.warning("Telegram message skipped: empty content.")
            return False

        selected_parse_mode = (
            parse_mode
            if parse_mode is not None
            else config.TELEGRAM_PARSE_MODE
        )

        try:
            for index, chunk in enumerate(chunks):
                payload = {
                    "chat_id": self.chat_id,
                    "text": chunk,
                    "disable_notification": bool(
                        disable_notification
                    ),
                    "disable_web_page_preview": bool(
                        config.TELEGRAM_DISABLE_WEB_PAGE_PREVIEW
                    ),
                }

                if selected_parse_mode:
                    payload["parse_mode"] = selected_parse_mode

                self._post("sendMessage", payload)

                if index < len(chunks) - 1:
                    time.sleep(0.15)

            logger.info(
                "Telegram message delivered. Parts: %d",
                len(chunks),
            )

            return True

        except Exception:
            logger.exception("Telegram message delivery failed.")
            return False

    # -----------------------------------------------------
    # Signal formatter
    # -----------------------------------------------------

    def format_signal(self, signal: Any) -> str:
        symbol = get_symbol(signal)

        if not is_valid_spot_symbol(symbol):
            raise ValueError(
                "Only Binance Spot USDT symbols can be sent."
            )

        side = str(
            value_of(signal, "side", "direction", default="BUY")
        ).upper()

        if side not in ("BUY", "LONG"):
            raise ValueError(
                "Only BUY signals are allowed."
            )

        classification = str(
            value_of(
                signal,
                "classification",
                "signal_type",
                default="",
            )
        ).upper()

        if classification not in (
            "STRONG BUY",
            "EXCELLENT BUY",
        ):
            raise ValueError(
                "Unsupported signal classification."
            )

        entry = value_of(
            signal,
            "entry",
            "entry_price",
            default=None,
        )

        stop_loss = value_of(
            signal,
            "stop_loss",
            "stop_loss_price",
            "sl",
            default=None,
        )

        targets = value_of(
            signal,
            "targets",
            default=None,
        )

        t1 = value_of(
            signal,
            "target_1",
            "t1",
            default=None,
        )

        t2 = value_of(
            signal,
            "target_2",
            "t2",
            default=None,
        )

        t3 = value_of(
            signal,
            "target_3",
            "t3",
            default=None,
        )

        if isinstance(targets, (list, tuple)):
            if len(targets) > 0 and t1 is None:
                t1 = targets[0]
            if len(targets) > 1 and t2 is None:
                t2 = targets[1]
            if len(targets) > 2 and t3 is None:
                t3 = targets[2]

        score = value_of(
            signal,
            "score",
            "total_score",
            default=None,
        )

        timeframe = value_of(
            signal,
            "timeframe",
            "trade_timeframe",
            default=None,
        )

        risk_percent = value_of(
            signal,
            "actual_risk_percent",
            "risk_percent",
            default=None,
        )

        quantity = value_of(
            signal,
            "quantity",
            "position_quantity",
            default=None,
        )

        capital = value_of(
            signal,
            "position_usdt",
            "allocation_usdt",
            "investment_usdt",
            default=None,
        )

        net_rr = value_of(
            signal,
            "net_rr_t2",
            "net_rr",
            default=None,
        )

        profit_t1 = value_of(
            signal,
            "estimated_net_profit_t1_usdt",
            default=None,
        )

        profit_t2 = value_of(
            signal,
            "estimated_net_profit_t2_usdt",
            default=None,
        )

        profit_t3 = value_of(
            signal,
            "estimated_net_profit_t3_usdt",
            default=None,
        )

        reasons = value_of(
            signal,
            "reasons",
            "confirmation_reasons",
            default=[],
        )

        if not isinstance(reasons, (list, tuple)):
            reasons = [reasons] if reasons else []

        lines = [
            "🟢 <b>BINANCE SPOT BUY SIGNAL</b>",
            "",
            f"কয়েন: <b>{safe_text(symbol)}</b>",
            f"সিগন্যাল: <b>{safe_text(classification)}</b>",
            f"Side: <b>{side}</b>",
            f"Timeframe: <b>{safe_text(timeframe)}</b>",
            f"Score: <b>{number_text(score, 2)}</b>",
            "",
            "<b>Entry ও Risk Management</b>",
            f"Entry: <code>{number_text(entry)}</code>",
            f"Stop Loss: <code>{number_text(stop_loss)}</code>",
            f"Risk: <b>{number_text(risk_percent, 3, '%')}</b>",
            f"Quantity: <code>{number_text(quantity)}</code>",
            f"Position Size: <b>{number_text(capital, 2, ' USDT')}</b>",
            f"T2 Net R:R: <b>{number_text(net_rr, 2)}</b>",
            "",
            "<b>Target Price</b>",
            f"T1: <code>{number_text(t1)}</code>",
            f"T2: <code>{number_text(t2)}</code>",
            f"T3: <code>{number_text(t3)}</code>",
            "",
            "<b>সম্ভাব্য Net Profit</b>",
            f"T1: <b>{number_text(profit_t1, 4, ' USDT')}</b>",
            f"T2: <b>{number_text(profit_t2, 4, ' USDT')}</b>",
            f"T3: <b>{number_text(profit_t3, 4, ' USDT')}</b>",
        ]

        if reasons:
            lines.extend([
                "",
                "<b>Confirmation</b>",
            ])

            for reason in reasons[:5]:
                lines.append(f"• {safe_text(reason)}")

        lines.extend([
            "",
            "বাজার: Binance Spot",
            "Trade Type: BUY only",
            "অর্ডার স্বয়ংক্রিয়ভাবে execute হয় না।",
            "<i>এটি একটি scanner signal; লাভ নিশ্চিত নয়।</i>",
        ])

        return "\n".join(lines)

    # -----------------------------------------------------
    # Send one signal
    # -----------------------------------------------------

    def send_signal(self, signal: Any) -> bool:
        try:
            message = self.format_signal(signal)
        except Exception:
            logger.exception("Signal formatting rejected.")
            return False

        return self.send_message(message)

    # -----------------------------------------------------
    # Send multiple signals
    # -----------------------------------------------------

    def send_signals(self, signals: list[Any]) -> int:
        sent = 0

        for signal in signals:
            if self.send_signal(signal):
                sent += 1

        return sent

    # -----------------------------------------------------
    # Report / alert aliases
    # -----------------------------------------------------

    def send_report(self, report: str) -> bool:
        return self.send_message(report)

    def send_alert(self, message: str) -> bool:
        return self.send_message(message)

    # -----------------------------------------------------
    # Telegram connectivity check
    # -----------------------------------------------------

    def test_connection(self) -> bool:
        if not self.is_configured:
            logger.warning(
                "Telegram connection test skipped: not configured."
            )
            return False

        try:
            result = self._post("getMe", {})
            bot = result.get("result", {})

            username = bot.get("username", "unknown")

            logger.info(
                "Telegram connection successful. Bot username: @%s",
                username,
            )

            return True

        except Exception:
            logger.exception(
                "Telegram connection test failed."
            )
            return False


# =========================================================
# MODULE-LEVEL COMPATIBILITY HELPERS
# =========================================================

_default_bot: Optional[TelegramBot] = None


def get_bot() -> TelegramBot:
    global _default_bot

    if _default_bot is None:
        _default_bot = TelegramBot()

    return _default_bot


def send_message(message: str) -> bool:
    return get_bot().send_message(message)


def send_signal(signal: Any) -> bool:
    return get_bot().send_signal(signal)


def send_signals(signals: list[Any]) -> int:
    return get_bot().send_signals(signals)


def send_report(report: str) -> bool:
    return get_bot().send_report(report)


def test_connection() -> bool:
    return get_bot().test_connection()
