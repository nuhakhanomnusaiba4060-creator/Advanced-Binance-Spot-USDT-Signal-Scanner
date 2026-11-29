
# Binance Spot Smart Signal Scanner V4

**Version:** 4.0.0  
**Market:** Binance Spot USDT  
**Python:** 3.11+  
**Branch:** main

A multi-layer cryptocurrency market analysis and trading signal research system designed exclusively for Binance Spot USDT trading.

---

## 1. Project Overview

Binance Spot Smart Signal Scanner V4 is designed to identify potentially high-quality Spot trading opportunities using technical analysis, market structure, volume momentum, order-book liquidity, BTC market conditions, fundamental metrics, and risk management.

The system aims to prioritize signal quality over signal quantity.

It does not promise profits or guarantee that any signal will be successful.

## 2. Trading Restrictions

This project is strictly Spot-only.

Supported:
- Binance Spot USDT trading pairs
- BUY opportunities
- Long-only Spot positions
- Scalp analysis
- Short-term Swing analysis

Not supported:
- Futures trading
- Margin trading
- Short selling
- Leveraged trading
- Automatic live order execution

The scanner is designed for market analysis and signal research.

## 3. Seven-Layer Analysis System

The V4 scoring architecture uses seven analysis layers.

| Analysis Layer | Weight |
|---|---:|
| BTC Market Regime | 15 |
| Technical Structure | 20 |
| Volume Momentum | 15 |
| Liquidity & Order Flow | 15 |
| Entry Quality | 15 |
| Risk & Reward | 10 |
| Fundamental & On-chain | 10 |
| **Total** | **100** |

### Signal Classification

| Score | Classification |
|---|---|
| 85–100 | EXCELLENT BUY |
| 75–84 | STRONG BUY |
| Below 75 | No approved signal |

A high score alone is not sufficient for signal approval.

Risk, liquidity, entry quality, BTC conditions, and data validation must also pass.

## 4. Risk Management

The initial risk-management design includes:

- Maximum planned account risk: 1% per trade
- Minimum net Risk/Reward: 1.50
- Trading fees included in estimated results
- Slippage allowance
- Stop Loss calculation
- Three profit targets
- Position sizing
- Spot capital constraints

Actual risk and execution costs may differ from estimates.

Multiple simultaneous positions must also be evaluated for combined portfolio risk.

## 5. Trading Timeframes

### Scalp
- 5m
- 15m
- 30m

### Short-term Swing
- 15m
- 30m
- 1h
- 4h

### BTC Market Context
- 15m
- 1h
- 4h

## 6. Technology Stack

- Python 3.11+
- Binance Public Spot API
- Requests
- Pandas
- NumPy
- Pytest
- GitHub Actions
- Telegram Bot API

No private Binance API key is required for public market-data analysis.

## 7. Project Structure

```text
.
├── config.py
├── requirements.txt
├── logger.py
├── models.py
├── utils.py
├── binance_client.py
├── market_data.py
├── orderbook_engine.py
├── data_validator.py
├── coin_selector.py
├── market_filter.py
├── btc_regime.py
├── technical_engine.py
├── structure_engine.py
├── volume_engine.py
├── liquidity_engine.py
├── fundamental_engine.py
├── scoring_engine.py
├── entry_engine.py
├── risk_manager.py
├── signal_validator.py
├── signal_ranker.py
├── scanner.py
├── telegram_bot.py
├── message_formatter.py
├── signal_tracker.py
├── signal_analytics.py
├── backtest_engine.py
├── performance_metrics.py
├── test_system.py
├── main.py
└── .github/
    └── workflows/
        ├── scanner.yml
        ├── analytics.yml
        └── tests.yml
```

## 8. Installation

Clone the repository:

```bash
git clone YOUR_REPOSITORY_URL
cd YOUR_REPOSITORY_NAME
```

Install dependencies:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install pytest
```

## 9. Configuration

Review `config.py` before running the system.

Important configuration areas:

- Binance Spot API endpoint
- Market-data limits
- Supported trading pairs
- Timeframes
- Signal score thresholds
- Trading fees
- Slippage
- Risk limits
- Minimum net Risk/Reward
- BTC market regime
- Telegram settings

Never commit private credentials or API tokens.

## 10. Telegram Configuration

If Telegram notifications are enabled, configure these GitHub Actions secrets:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

Optional GitHub variable:

- `TELEGRAM_ENABLED`

Never publish bot tokens or private credentials.

## 11. GitHub Actions

The project contains three planned workflows:

| Workflow | Purpose |
|---|---|
| scanner.yml | Scanner preflight |
| analytics.yml | Analytics preflight and data archive |
| tests.yml | Automated system tests |

Automatic signal generation remains disabled until the complete pipeline integration and regression testing are verified.

## 12. Testing

Run syntax validation:

```bash
python -m compileall -q .
```

Collect tests:

```bash
python -m pytest --collect-only -q
```

Run tests:

```bash
python -m pytest -q
```

A successful test result must be obtained from an actual execution.

## 13. Backtesting and Performance Evaluation

Signal quality must be evaluated using historical and forward-testing data.

Important performance metrics:

- Net Profit/Loss
- Win Rate
- Profit Factor
- Expectancy
- Maximum Drawdown
- Average Win
- Average Loss
- Risk/Reward
- Scalp vs Swing performance

Trading fees and slippage must be included.

Backtest results do not guarantee future performance.

## 14. Development Status

The initial 35-file project structure has been created.

The following work remains subject to verification:

- Full module integration
- Scanner pipeline adapters
- Configuration consistency
- Position-sizing validation
- Backtest accuracy
- Telegram integration
- Analytics validation
- Unit and integration tests
- Forward testing

The scanner must not be considered production-ready until these checks are completed.

## 15. Security and Disclaimer

This project is intended for cryptocurrency market research and Spot signal analysis.

Cryptocurrency markets are highly volatile.

Signals can fail. Stop Loss execution may differ from estimated prices because of liquidity, slippage, and market gaps.

No profit is guaranteed.

Users are responsible for their own trading decisions and risk management.

---

**Project:** Binance Spot Smart Signal Scanner V4  
**Version:** 4.0.0  
**Branch:** main  
**Trading Mode:** Spot Only
