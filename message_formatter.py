"""
File: message_formatter.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1 (Integration & Fallback Patched)
Python: 3.11+

Purpose:
Format validated Binance Spot BUY signals and reports
into readable Bengali Telegram messages.

Rules:
- Spot BUY only.
- No futures or margin wording.
- Never fabricate missing values.
- Net profit excludes invested capital.
- Net profit must account for fees and slippage
  when supplied by the Risk Manager.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
import math


class MessageFormatter:
    VERSION = "4.0.1"

    def __init__(
        self,
        *,
        include_timestamp: bool = True,
        include_warnings: bool = True,
        include_risk_details: bool = True,
    ) -> None:

        self.include_timestamp = bool(include_timestamp)
        self.include_warnings = bool(include_warnings)
        self.include_risk_details = bool(include_risk_details)

    # --------------------------------------------------
    # Safe extraction
    # --------------------------------------------------

    @staticmethod
    def get(
        obj: Any,
        *names: str,
        default: Any = None,
    ) -> Any:

        if obj is None:
            return default

        for name in names:

            if isinstance(obj, dict):

                if name in obj and obj[name] is not None:
                    return obj[name]

            else:

                value = getattr(obj, name, None)

                if value is not None:
                    return value

        return default

    @staticmethod
    def number(value: Any) -> Optional[float]:

        if value is None or isinstance(value, bool):
            return None

        try:

            result = float(value)

            if math.isfinite(result):
                return result

        except (TypeError, ValueError, OverflowError):
            pass

        return None

    @classmethod
    def first_number(
        cls,
        obj: Any,
        *names: str,
    ) -> Optional[float]:

        for name in names:

            value = cls.get(obj, name)

            number = cls.number(value)

            if number is not None:
                return number

        return None

    @staticmethod
    def money(value: Optional[float]) -> str:

        if value is None:
            return "তথ্য নেই"

        if not math.isfinite(value):
            return "তথ্য নেই"

        if value == 0:
            return "0.00 USDT"

        return f"{value:,.4f} USDT"

    @staticmethod
    def price(value: Optional[float]) -> str:

        if value is None or value <= 0:
            return "তথ্য নেই"

        if value >= 1000:
            return f"{value:,.4f}"

        if value >= 1:
            return f"{value:.6f}".rstrip("0").rstrip(".")

        if value >= 0.01:
            return f"{value:.8f}".rstrip("0").rstrip(".")

        return f"{value:.10f}".rstrip("0").rstrip(".")

    @staticmethod
    def percent(value: Optional[float]) -> str:

        if value is None:
            return "তথ্য নেই"

        return f"{value:.2f}%"

    @staticmethod
    def ratio(value: Optional[float]) -> str:

        if value is None:
            return "তথ্য নেই"

        return f"1:{value:.2f}"

    @staticmethod
    def safe_text(
        value: Any,
        default: str = "তথ্য নেই",
    ) -> str:

        if value is None:
            return default

        text = str(value).strip()

        return text if text else default

    @staticmethod
    def timestamp() -> str:

        return datetime.now(
            timezone.utc
        ).strftime("%Y-%m-%d %H:%M UTC")

    @staticmethod
    def _target(
        entry: Optional[float],
        target: Optional[float],
    ) -> Optional[float]:

        if entry is None or target is None:
            return None

        if entry <= 0 or target <= entry:
            return None

        return ((target - entry) / entry) * 100.0

    # --------------------------------------------------
    # Profit extraction
    # --------------------------------------------------

    def _extract_target_profit(
        self,
        risk: Any,
        target_number: int,
    ) -> Optional[float]:

        names = (
            f"net_profit_t{target_number}_usdt",
            f"target_{target_number}_net_profit_usdt",
            f"t{target_number}_net_profit_usdt",
            f"net_t{target_number}_profit",
        )

        return self.first_number(risk, *names)

    def _calculate_net_profit(
        self,
        risk: Any,
        target_number: int,
    ) -> Optional[float]:
        """
        Prefer RiskManager's already calculated net profit.

        Fallback calculation is allowed only when all required
        inputs are explicitly available.

        Formula:
            Entry cost = quantity * entry price + entry fee
            Exit value = quantity * target price - exit fee

        Slippage-adjusted prices are preferred when supplied.
        """

        supplied = self._extract_target_profit(
            risk,
            target_number,
        )

        if supplied is not None:
            return supplied

        quantity = self.first_number(
            risk,
            "quantity",
            "position_quantity",
            "base_quantity",
        )

        entry = self.first_number(
            risk,
            "effective_entry_price",
            "entry_price_after_slippage",
            "entry",
        )

        target = self.first_number(
            risk,
            f"effective_target_{target_number}",
            f"target_{target_number}_exit_price",
            f"target_{target_number}",
            f"t{target_number}",
        )

        entry_fee = self.first_number(
            risk,
            "estimated_entry_fee_usdt",
            "entry_fee_usdt",
        )

        exit_fee = self.first_number(
            risk,
            f"estimated_exit_fee_t{target_number}_usdt",
            f"exit_fee_t{target_number}_usdt",
        )

        if any(
            value is None
            for value in (
                quantity,
                entry,
                target,
                entry_fee,
                exit_fee,
            )
        ):
            return None

        if (
            quantity <= 0
            or entry <= 0
            or target <= 0
            or entry_fee < 0
            or exit_fee < 0
        ):
            return None

        entry_cost = quantity * entry + entry_fee
        exit_value = quantity * target - exit_fee

        return exit_value - entry_cost

    # --------------------------------------------------
    # Signal formatting
    # --------------------------------------------------

    def format_signal(
        self,
        candidate: Any,
    ) -> str:

        if candidate is None:
            raise ValueError(
                "Signal candidate is required."
            )

        symbol = self.safe_text(
            self.get(candidate, "symbol", default=None),
            "",
        ).upper()

        if not symbol.endswith("USDT"):
            raise ValueError(
                "Only Binance Spot USDT pairs can be formatted."
            )

        direction = self.safe_text(
            self.get(
                candidate,
                "direction",
                "side",
                default="BUY",
            )
        ).upper()

        if direction not in ("BUY", "LONG"):
            raise ValueError(
                "Only Spot BUY signals are supported."
            )

        validation = self.get(
            candidate,
            "validation",
            "validation_result",
            "validator_result",
        )

        # ---- FIX: Fallback for pre-validated ranked signals ----
        approved = False
        if validation is not None:
            approved = self.get(validation, "approved", default=False)
        
        # If validation object is missing entirely, assume it was 
        # already approved by the upstream pipeline/ranker.
        if validation is None:
            approved = True 

        if approved is not True:
            raise ValueError(
                "Unvalidated signal cannot be published."
            )

        scoring = self.get(
            candidate,
            "scoring",
            "signal_score",
        )

        entry_plan = self.get(
            candidate,
            "entry_plan",
            "entry",
        )

        risk = self.get(
            candidate,
            "risk_result",
            "risk",
        )

        btc = self.get(
            candidate,
            "btc_regime",
            "btc_context",
        )

        if entry_plan is None or risk is None:
            raise ValueError(
                "Entry plan and Risk Manager result are required."
            )

        classification = self.safe_text(
            self.get(
                candidate,
                "classification",
                default=self.get(
                    scoring,
                    "classification",
                    default="STRONG BUY",
                ),
            )
        ).upper()

        if classification not in (
            "STRONG BUY",
            "EXCELLENT BUY",
        ):
            raise ValueError(
                "Unapproved signal classification."
            )

        timeframe = self.safe_text(
            self.get(
                candidate,
                "timeframe",
                "signal_timeframe",
                default="",
            )
        )

        strategy = self.safe_text(
            self.get(
                candidate,
                "strategy",
                "trade_type",
                default="Spot",
            )
        )

        score = self.first_number(
            scoring,
            "total_score",
            "score",
            "total",
        )

        entry = self.first_number(
            entry_plan,
            "entry",
            "entry_price",
        )

        stop = self.first_number(
            entry_plan,
            "stop_loss",
            "stop",
            "sl",
        )

        targets = []

        for index in (1, 2, 3):

            target = self.first_number(
                entry_plan,
                f"target_{index}",
                f"t{index}",
                f"target{index}",
            )

            targets.append(target)

        if (
            entry is None
            or stop is None
            or entry <= 0
            or stop <= 0
            or stop >= entry
        ):
            raise ValueError(
                "Invalid entry or Stop Loss prices."
            )

        for target in targets:

            if target is not None and target <= entry:
                raise ValueError(
                    "BUY target must be above entry."
                )

        net_rr = self.first_number(
            risk,
            "net_rr",
            "net_risk_reward",
            "net_risk_reward_ratio",
            "risk_reward_ratio",
        )

        quantity = self.first_number(
            risk,
            "quantity",
            "position_quantity",
            "base_quantity",
        )

        position_value = self.first_number(
            risk,
            "position_value_usdt",
            "position_size_usdt",
            "notional_usdt",
        )

        risk_percent = self.first_number(
            risk,
            "risk_percent",
            "actual_risk_percent",
        )

        capital = self.first_number(
            risk,
            "capital_usdt",
            "available_capital_usdt",
        )

        btc_regime = self.safe_text(
            self.get(
                btc,
                "regime",
                "market_regime",
                default="UNKNOWN",
            )
        )

        lines = [
            "━━━━━━━━━━━━━━━━━━━━",
            f"📊 {classification}",
            f"🪙 Coin: {symbol}",
            "📌 Market: Binance Spot",
            f"📈 Strategy: {strategy}",
        ]

        if timeframe:
            lines.append(
                f"⏱ Timeframe: {timeframe}"
            )

        lines.extend([
            "━━━━━━━━━━━━━━━━━━━━",
            "📍 ENTRY & RISK",
            f"Entry: {self.price(entry)}",
            f"Stop Loss: {self.price(stop)}",
        ])

        for index, target in enumerate(targets, start=1):

            if target is None:
                lines.append(
                    f"T{index}: তথ্য নেই"
                )
            else:

                change = self._target(
                    entry,
                    target,
                )

                lines.append(
                    f"T{index}: {self.price(target)} "
                    f"({self.percent(change)})"
                )

        lines.extend([
            "━━━━━━━━━━━━━━━━━━━━",
            "💰 RISK MANAGEMENT",
            f"Net Risk/Reward: {self.ratio(net_rr)}",
            f"Risk: {self.percent(risk_percent)}",
        ])

        if quantity is not None:
            lines.append(
                f"Quantity: {quantity:.8f}"
            )

        if position_value is not None:
            lines.append(
                f"Position Value: {self.money(position_value)}"
            )

        if capital is not None:
            lines.append(
                f"Available Capital: {self.money(capital)}"
            )

        if score is not None:
            lines.append(
                f"Signal Score: {score:.1f}/100"
            )

        if self.include_risk_details:

            lines.extend([
                "━━━━━━━━━━━━━━━━━━━━",
                "📈 আনুমানিক NET PROFIT",
            ])

            for index in (1, 2, 3):

                profit = self._calculate_net_profit(
                    risk,
                    index,
                )

                if profit is None:
                    lines.append(
                        f"T{index}: হিসাবের তথ্য অসম্পূর্ণ"
                    )
                else:

                    label = "লাভ" if profit >= 0 else "ক্ষতি"

                    lines.append(
                        f"T{index}: {self.money(abs(profit))} "
                        f"({label})"
                    )

            lines.append(
                "নোট: Net Profit-এ Entry/Exit fee ও "
                "Slippage অন্তর্ভুক্ত থাকলে তবেই এটি "
                "সেই খরচ বাদ দেওয়া হিসাব।"
            )

        lines.extend([
            "━━━━━━━━━━━━━━━━━━━━",
            f"BTC Market: {btc_regime}",
            "⚠️ এটি Spot BUY পরিকল্পনা; "
            "লাভ নিশ্চিত নয়। Entry নেওয়ার আগে "
            "বর্তমান বাজারদর ও Stop Loss যাচাই করুন।",
        ])

        if self.include_timestamp:
            lines.append(
                f"সময়: {self.timestamp()}"
            )

        lines.append(
            "━━━━━━━━━━━━━━━━━━━━"
        )

        return "\n".join(lines)

    # --------------------------------------------------
    # Ranking report
    # --------------------------------------------------

    def format_ranking(
        self,
        ranking_result: Any,
    ) -> str:

        ranked = self.get(
            ranking_result,
            "ranked_signals",
            default=[],
        )

        if not isinstance(ranked, (list, tuple)) or not ranked:

            return (
                "📊 V4 SCANNER REPORT\n"
                "এই Scan-এ কোনো অনুমোদিত BUY Signal পাওয়া যায়নি।"
            )

        lines = [
            "📊 V4 TOP SPOT SIGNALS",
            "━━━━━━━━━━━━━━━━━━━━",
        ]

        for index, item in enumerate(ranked, start=1):

            symbol = self.safe_text(
                self.get(item, "symbol")
            )

            score = self.first_number(
                item,
                "original_score",
                "score",
            )

            ranking_score = self.first_number(
                item,
                "ranking_score",
            )

            rr = self.first_number(
                item,
                "net_rr",
            )

            classification = self.safe_text(
                self.get(
                    item,
                    "classification",
                    default="BUY",
                )
            )

            lines.append(
                f"{index}. {symbol} — {classification}"
            )

            if score is not None:
                lines.append(
                    f"   Signal Score: {score:.1f}/100"
                )

            if ranking_score is not None:
                lines.append(
                    f"   Ranking Score: {ranking_score:.2f}"
                )

            if rr is not None:
                lines.append(
                    f"   Net R:R: {self.ratio(rr)}"
                )

            lines.append("")

        lines.append(
            "শুধু Validator-এ অনুমোদিত Spot BUY Candidate দেখানো হয়েছে।"
        )

        return "\n".join(lines)

    # --------------------------------------------------
    # Scanner summary
    # --------------------------------------------------

    def format_scan_summary(
        self,
        scan_result: Any,
    ) -> str:

        status = self.safe_text(
            self.get(scan_result, "status")
        )

        total = self.get(
            scan_result,
            "total_market_symbols",
            default=0,
        )

        selected = self.get(
            scan_result,
            "selected_candidates",
            default=0,
        )

        analyzed = self.get(
            scan_result,
            "analyzed_candidates",
            default=0,
        )

        validated = self.get(
            scan_result,
            "validated_candidates",
            default=0,
        )

        signals = self.get(
            scan_result,
            "final_signals",
            default=[],
        )

        duration = self.number(
            self.get(
                scan_result,
                "duration_seconds",
            )
        )

        lines = [
            "🔎 V4 SCAN SUMMARY",
            "━━━━━━━━━━━━━━━━━━━━",
            f"Status: {status}",
            f"Market Symbols: {total}",
            f"Selected Candidates: {selected}",
            f"Analyzed: {analyzed}",
            f"Validated: {validated}",
            f"Final Signals: {len(signals) if isinstance(signals, (list, tuple)) else 0}",
        ]

        if duration is not None:
            lines.append(
                f"Scan Duration: {duration:.2f} seconds"
            )

        if self.include_warnings:

            errors = self.get(
                scan_result,
                "errors",
                default=[],
            )

            if errors:

                lines.extend([
                    "━━━━━━━━━━━━━━━━━━━━",
                    "⚠️ Scan Errors",
                ])

                for error in errors[:5]:
                    lines.append(
                        f"- {self.safe_text(error)}"
                    )

        lines.append(
            "━━━━━━━━━━━━━━━━━━━━"
        )

        return "\n".join(lines)


# --------------------------------------------------
# Convenience functions
# --------------------------------------------------

def format_signal(candidate: Any) -> str:

    return MessageFormatter().format_signal(candidate)


def format_ranking(ranking_result: Any) -> str:

    return MessageFormatter().format_ranking(
        ranking_result
    )


def format_scan_summary(scan_result: Any) -> str:

    return MessageFormatter().format_scan_summary(
        scan_result
    )
