Binance Spot Smart Signal Scanner V4

Master Development Plan — Balanced Edition

Repository: "nuhakhanomnusaiba4060-creator/Advanced-Binance-Spot-USDT-Signal-Scanner"
Baseline branch: "main"
Claimed baseline commit: "1e6feb08c48af06e9f722c6178ffe785896cbffa"
Baseline verification: Pending
Development branch: "v4-balanced-development"
Formula: V4.0 — Seven-Layer, 100-Point
Market: Binance Spot USDT Only
Python: 3.11+

---

1. Primary Objectives

1. Scalp ও Short-term Swing-কে সমান গুরুত্ব দেওয়া।
2. নির্ভরযোগ্য Entry, Stop Loss ও Target তৈরি করা।
3. অতিরিক্ত কঠোর Filter দিয়ে সিগন্যাল বন্ধ না করা।
4. দুর্বল সিগন্যাল বাড়িয়ে লাভজনকতার ভান না করা।
5. Fees ও Slippage-সহ Net Profitability যাচাই করা।
6. বর্তমান "main" Scanner ও Telegram Delivery সুরক্ষিত রাখা।

2. Phase 1 — Repository Audit & Verified Baseline

Status: Initial audit started; detailed verification pending.

- [x] Repository URL শনাক্ত
- [x] "main" Branch শনাক্ত
- [x] প্রাথমিক File Structure পর্যবেক্ষণ
- [x] "coin_selector.py"-এর সঠিক নাম Screenshot দিয়ে নিশ্চিত
- [ ] Development Branch সরাসরি যাচাই
- [ ] Baseline Commit SHA যাচাই
- [ ] সব Python ফাইলের তালিকা তৈরি
- [ ] সব Workflow-এর অবস্থান যাচাই
- [ ] পূর্ণ Dependency ও Interface Mapping
- [ ] সাম্প্রতিক Test Failure History
- [ ] Analytics ও Signal History reconciliation
- [ ] Verified Baseline Freeze

3. Phase 2 — Architecture & Formula

- [ ] V4 Architecture চূড়ান্ত করা
- [ ] Seven-Layer Scoring যাচাই
- [ ] Missing Data Policy নির্ধারণ
- [ ] Scalp ও Swing পৃথক Calibration
- [ ] Signal Classification ও Threshold যাচাই
- [ ] Formula ও Documentation সামঞ্জস্য

Seven-Layer Scoring

Layer| Weight
BTC Market Regime| 15
Technical Structure| 20
Volume Momentum| 15
Liquidity & Order Flow| 15
Entry Quality| 15
Risk & Reward| 10
Fundamental & On-chain| 10
Total| 100

Initial Signal Classification

- 85–100: EXCELLENT BUY
- 75–84: STRONG BUY
- Below 75: No approved signal

Score alone cannot approve a signal. All mandatory safety and validation gates must pass.

4. Phase 3 — Market Data Engine

- [ ] Binance Spot Data Validation
- [ ] Closed Candle Validation
- [ ] Data Freshness ও API Failure Handling
- [ ] BTC Market Regime Validation
- [ ] Market Breadth ও Volatility Context
- [ ] Missing Data যেন ভুল Score তৈরি না করে

5. Phase 4 — Coin Selection & Market Filter

- [ ] USDT Spot Eligibility
- [ ] 24h Volume ও Trade Activity
- [ ] Spread, Order-book Depth ও Slippage
- [ ] Stablecoin, Leveraged Token ও Tokenized Stock Exclusion
- [ ] Scalp ও Swing উপযোগী Coin Selection
- [ ] Filter Rejection Diagnostics

6. Phase 5 — Signal Intelligence

- [ ] Technical Structure
- [ ] Volume Momentum
- [ ] Liquidity ও Order Flow
- [ ] Breakout ও Retest Confirmation
- [ ] Fundamental/On-chain Data Integration
- [ ] Score Calibration ও Signal Ranking

7. Phase 6 — Entry & Risk Management

- [ ] Entry Price Calculation
- [ ] ATR ও Structure-based Stop Loss
- [ ] T1, T2, T3 Calculation
- [ ] Fees ও Slippage-সহ Net R:R
- [ ] Position Sizing ও সর্বোচ্চ 1% Risk
- [ ] Invalid বা অতিরিক্ত দূরের Target প্রত্যাখ্যান
- [ ] Minimum Order Value Validation

8. Phase 7 — Signal Validation & Ranking

- [ ] Scalp ও Swing পৃথক Ranking
- [ ] একই Coin-এর Duplicate Signal Control
- [ ] সর্বোচ্চ 3 Signals per Scan
- [ ] দুর্বল Signal প্রত্যাখ্যান
- [ ] Balanced Signal Frequency পরীক্ষা

9. Phase 8 — Scanner & Telegram

- [ ] Scanner Integration
- [ ] Telegram Command ও Secret Alignment
- [ ] Bengali Signal Explanation
- [ ] Entry, SL, T1/T2/T3 ও Net Profit Display
- [ ] DRY_RUN ও LIVE Mode Validation
- [ ] Workflow Integration Test

10. Phase 9 — Tracking & Analytics

- [ ] Canonical Signal Ledger
- [ ] Entry Hit বনাম Actual Fill পৃথক করা
- [ ] Stop Loss ও Target Execution Order
- [ ] Partial Profit Accounting
- [ ] Fees ও Slippage-সহ Net PNL
- [ ] Scalp ও Swing পৃথক Performance
- [ ] 24-hour Report Validation
- [ ] Daily Report Schedule: 00:05 Bangladesh Time বজায় রাখা

11. Phase 10 — Final QA & Performance Validation

- [ ] Level 1: Syntax ও Import
- [ ] Level 2: Functionality ও Config Compatibility
- [ ] Level 3: Integration ও Regression
- [ ] Historical Backtest
- [ ] Out-of-sample Validation
- [ ] Paper/Forward Test
- [ ] Drawdown ও Profit Factor যাচাই
- [ ] Final Release Review

12. Performance Review Targets

- Positive Net Expectancy
- Profit Factor target greater than 1.30
- Positive Net PNL
- Controlled Maximum Drawdown
- At least 100 forward-test entry-eligible observations

These are validation targets, not guaranteed outcomes.

13. Permanent Development Rules

1. "main" Branch অকারণে পরিবর্তন করা যাবে না।
2. প্রতিটি ফাইলের পূর্ণ Dependency যাচাই করে পরিবর্তন করতে হবে।
3. একই ফাইল অপ্রয়োজনে বারবার পরিবর্তন করা যাবে না।
4. Test না চালিয়ে PASS লেখা যাবে না।
5. Verified File পরিবর্তনের প্রয়োজন না থাকলে Freeze থাকবে।
6. একটি কাজ শেষ হলে পরবর্তী পরিকল্পিত কাজ শুরু করতে হবে।
7. প্রতিটি পরিবর্তনে Version, Reason, Test Evidence ও Commit SHA রাখতে হবে।
8. Scanner এবং Tracking/Analytics failure একে অপরকে অকারণে থামাতে পারবে না।
9. Futures ও Margin সম্পূর্ণ নিষিদ্ধ।
10. অনুমানভিত্তিক Fundamental Score বা Profitability দাবি করা যাবে না।

14. Current Project Status

- Initial Repository Audit: Started
- Detailed Dependency Mapping: Pending
- Baseline SHA Verification: Pending
- Baseline Freeze: Pending
- Development Branch Verification: Pending
- Phase 2–10: Not started / not verified
- Master Development Chart: This document

Next Priority: Complete Repository Audit, Dependency Mapping, Verified Baseline Freeze, then proceed with architecture and implementation.

Project: Binance Spot Smart Signal Scanner V4
Development Branch: "v4-balanced-development"
Trading Mode: Spot Only

## VERIFIED CHECKPOINT — 2026-11-29

### Repository State
- Production Branch: main
- Verified Main SHA: db5299bae93d78bace51270a81fe1e25231cee01
- Development Branch: v4-balanced-development
- Verified Development SHA: 49da5bb0438b739ea0fe029a1654d04ffd3ffa4b
- Development Ahead: 6 commits
- Development Behind: 0 commits
- Production Branch Modified: No

### Repository Inventory
- Total Repository Files: 37
- Python Files: 30
- Test Files: test_system.py
- Workflow Files: 3

### CI Evidence
- Failed Run: 46250269145
- Failure: Python syntax check
- Successful Run: 46250669589
- Syntax Check: PASS
- Test Collection: PASS
- System Tests: PASS
- Verified Test Count: 36

### Test Coverage Audit
- Core Module Import Tests: Present
- Utility Tests: Present
- Basic Spot Safety Tests: Present
- Engine Contract Tests: Insufficient
- Entry and Risk Tests: Insufficient
- Scanner Integration Tests: Insufficient
- Tracker Lifecycle Tests: Insufficient
- Analytics Reconciliation Tests: Insufficient
- End-to-End Tests: Missing

### Known Architecture Blockers
1. main.py pipeline boundary intentionally blocks scanner activation.
2. Scanner stage adapters are not fully connected.
3. Analytics workflow performs preflight/archive, not actual analytics execution.
4. Tracker and Analytics default paths differ from DATA_CONFIG paths.
5. Existing test suite does not verify complete trading pipeline behavior.

### Phase 1 Progress
- Repository and branch verification: COMPLETE
- Baseline SHA verification: COMPLETE
- Python/workflow inventory: COMPLETE
- Import dependency inventory: COMPLETE
- Public interface inventory: INITIAL AUDIT COMPLETE
- Test failure history: COMPLETE
- Analytics/history reconciliation audit: COMPLETE
- Test coverage audit: COMPLETE
- Verified Baseline Freeze: PENDING

### Next Priority
Complete Verified Baseline Freeze.
Then begin Phase 2 — Architecture and Formula Audit.

IMPORTANT:
This checkpoint does not certify full pipeline integration,
live scanner readiness, or profitability.
No source code was modified during this audit.

## PHASE 2 AUDIT CHECKPOINT — 2026-11-29

### Verified Branch State
- Main SHA: db5299bae93d78bace51270a81fe1e25231cee01
- Development SHA: ddd0eaabfa5dfde854a6c55a85dc4ec27f5b3c9b
- Checkpoint commit: docs: record verified V4 audit checkpoint
- Main branch modified: No

### Architecture and Formula Audit Findings
1. BTC regime requires only 60 candles while calculating EMA200.
2. BTC regime permission field does not match validator field names.
3. Risk Manager exposes net_rr_t1/t2/t3; Validator and Ranker expect net_rr.
4. Liquidity Engine exposes orderbook_age_seconds; Validator expects timestamp.
5. Missing duplicate-check warning is incorrectly added to validation failures.
6. Entry distance calculation is ineffective because proposed_entry equals current price in all three identified setups.
7. EMA configuration differs between config.py and technical_engine.py.
8. ScoringEngine require_all_layers=False does not permit approval with missing layers.
9. Scoring and validation missing-data policies require a unified contract.

### Phase 2 Status
- Seven-layer weights: Initial verification complete
- Classification thresholds: Initial verification complete
- Missing-data policy: Design decision pending
- BTC regime interface: Mismatch confirmed
- Risk interface: Mismatch confirmed
- Liquidity interface: Mismatch confirmed
- Entry distance formula: Issue confirmed
- EMA configuration: Mismatch confirmed
- Full architecture contract: Pending
- Source modifications: None
- New tests executed: None

### Next Priority
Complete the architecture contract and missing-data policy.
Then prepare coordinated fixes with regression tests.
Do not bypass the main.py pipeline safety boundary.
Do not activate the scanner before integration tests pass.

This audit does not certify live scanner readiness or profitability.

## PHASE 2 ARCHITECTURE CONTRACT — CORRECTED FINDINGS

### Branch Verification
- Development Branch: v4-balanced-development
- Verified SHA: 2410e05f1bb25ef8f7d72415d184f260ece66c34
- Main SHA: db5299bae93d78bace51270a81fe1e25231cee01
- Latest documentation checkpoint verified: Yes

### Corrections to Earlier Audit
1. ScoringEngine supports normalized partial scoring when require_all_layers=False.
2. However, final approval intentionally remains blocked if any layer is missing.
3. This is a conservative policy, not an implementation bug.
4. Duplicate-check warning issue is confirmed: validate() passes reasons to _check_duplicate(), which places the missing-check warning in the rejection list.

### Additional Verified Findings
1. config.py layer keys do not fully match ScoringEngine aliases:
   - liquidity_order_flow
   - fundamental_onchain
2. BTCRegimeEngine calculates EMA200 but requires only 60 candles.
3. SignalValidator expects a generic net_rr field; RiskResult exposes net_rr_t1/t2/t3.
4. SignalRanker also expects generic net_rr.
5. LiquidityResult exposes orderbook_age_seconds, not a timestamp field.
6. Entry distance compares current price with proposed_entry, which is set to current price in all three setup types.
7. TechnicalEngine and BTCRegimeEngine use EMA20/50/200; config.py declares EMA9/20/50/200.

### Proposed Canonical Architecture Policy
- Required scoring layers: BTC, Technical, Volume, Liquidity, Entry, Risk.
- Fundamental/On-chain: optional only when genuinely unavailable.
- Missing layer scores must never be fabricated.
- Normalize only over available permitted weights.
- Display score coverage.
- Final validation gates remain mandatory.
- Canonical risk/reward metric: T2 net R:R.
- Liquidity freshness: validate measured orderbook_age_seconds.
- Entry chase protection: compare market price with setup-specific reference level.
- BTC EMA200 analysis requires at least 200 valid closed candles.

### Current Status
- Architecture audit: Initial implementation-level audit complete.
- Canonical interface contract: Proposed, not yet implemented.
- Missing-data policy: Proposed, not yet implemented.
- Source files changed: None.
- New tests run: None.
- Scanner activation: Still blocked intentionally.

### Next Priority
Prepare coordinated implementation across affected engines, validators, configuration and regression tests.
Preserve Spot-only restrictions and the main.py safety boundary.

## PHASE 1 — FINAL AUDIT CHECKPOINT
Date: 2026-11-30

### Verified Production Baseline
- Repository: Advanced-Binance-Spot-USDT-Signal-Scanner
- Production Branch: main
- Verified Main SHA: db5299bae93d78bace51270a81fe1e25231cee01
- Development Branch: v4-balanced-development
- Latest Verified CI Commit: 288caed0fbdbdd630ad3cc58eee2a516e7f9e1ed
- Development Ahead: 10 commits
- Development Behind: 0 commits
- Main Branch Modified During Audit: No

### CI Verification
- Earlier Failed Run: 46250269145
- Failure: signal_ranker.py line 539
- Cause: Invalid Bengali danda character U+0964
- Subsequent Test Run: 46250669589
- Latest Verified Test Run: 46282819038
- Latest Syntax Check: PASS
- Latest Test Collection: PASS
- Latest System Tests: 36 PASSED

### Workflow Audit
- scanner.yml: Manual preflight only
- analytics.yml: Manual preflight and archive only
- tests.yml: Push, Pull Request and Manual
- Daily 00:05 Bangladesh Report Schedule: Not implemented
- Live Scanner Activation: Disabled

### Analytics and History Audit
- Tracker default history path: signal_history.json
- Analytics default history path: signal_history.json
- Config history path: data/signal_history.json
- Config analytics path: data/signal_analytics.json
- Path consistency: FAIL
- Entry touch vs actual fill distinction: PASS
- Target touch vs actual execution distinction: PASS
- Actual realized PNL protection: PASS
- Runtime JSON reconciliation: PENDING

### Architecture Safety
- Scanner contains nine required stages.
- Concrete engine adapters are not fully connected.
- main.py pipeline safety boundary remains active.
- Live scanner activation is prohibited until integration tests pass.

### Phase 1 Final Status
- Repository identification: COMPLETE
- Main baseline verification: COMPLETE
- Branch comparison: COMPLETE
- Python and workflow inventory: COMPLETE
- CI failure investigation: COMPLETE
- Latest CI verification: COMPLETE
- Tracker/Analytics interface audit: COMPLETE
- Runtime history reconciliation: PENDING
- Workflow schedule verification: COMPLETE
- Verified baseline identification: COMPLETE
- Formal Phase 1 closure: PENDING

### Next Priority
Resolve canonical data paths.
Implement and test Analytics/History reconciliation.
Verify complete dependency and interface contracts.
Then freeze the verified baseline and proceed to Phase 2.

No source code was modified during this audit.

---

DEVELOPMENT RECONCILIATION — 2026-12-01

This reconciliation updates the project status and supersedes older progress statements where they conflict.

1. BRANCH CHECKPOINT

- Development branch: "v4-balanced-development"
- Development HEAD before documentation reconciliation: "dd4031d1470ce7a1e9bf1cd53782b4d1da0ccb41"
- Production branch: "main"
- Production HEAD checked: "710320588e34cd0c7bbdf787171047c9404eb9ef"
- Production branch modified: No

The "main" branch must remain unchanged during development.

2. VERIFIED COMPLETED WORK

The following work has been completed:

1. "canonical_paths.py" v1.0.0
2. "signal_tracker.py" v4.1.0 canonical path integration
3. "signal_analytics.py" v4.1.0 canonical path integration
4. "tests/test_canonical_paths.py"
5. "tests/test_data_path_integration.py" v1.0.0
6. Tracker and Analytics canonical path compatibility tests

Latest user-provided full pytest result:

"156 passed, 3 xpassed, 0 failures"

The V4 System Test workflow also completed without starting the scanner or placing live orders.

These results verify the reported test suite, not complete production readiness.

3. CONFIRMED OUTSTANDING BLOCKERS

3.1 Tracker Application Integration

"main.py" currently initializes:

"self.signal_tracker = None"

The application does not instantiate "SignalTracker".

3.2 Duplicate Detection

The pipeline expects one of:

- "is_duplicate()"
- "check_duplicate()"
- "has_active_signal()"

The current Tracker implementation does not expose these methods.

3.3 Signal Registration

The inspected final application run path does not register approved ranked signals using "register_signal()".

Therefore, the full signal lifecycle from scanner to History has not been established.

3.4 Analytics Workflow Execution

".github/workflows/analytics.yml" currently performs compilation, JSON checks and artifact archival.

It does not execute "run_analytics()".

3.5 Analytics Entry Point

"signal_analytics.py" exposes "run_analytics()" but the inspected source does not contain a CLI entry point.

The workflow must explicitly invoke the function or use a tested CLI entry point.

3.6 Daily Report Schedule

The required 00:05 Bangladesh-time reporting schedule has not been implemented.

3.7 Scanner Automation

".github/workflows/scanner.yml" remains preflight-only.

Scanner automation must remain disabled until all safety and integration gates pass.

3.8 Durable History Persistence

Durable History persistence between separate GitHub-hosted runner executions has not been demonstrated.

A runner's local filesystem must not be treated as permanent storage.

4. CORRECTED PROJECT STATUS

Work| Status
Canonical path implementation| Completed checkpoint
Canonical path tests| Completed checkpoint
Tracker-to-application integration| Blocked
Duplicate detection integration| Blocked
Approved signal registration| Blocked
Durable History persistence| Not verified
Analytics workflow execution| Not implemented
Daily report schedule| Not implemented
End-to-end Tracking and Analytics| Not completed
Final profitability validation| Not started
Live scanner activation| Not authorized

5. REQUIRED NEXT EXECUTION ORDER

Phase A — Tracker Integration

1. Implement duplicate detection in "signal_tracker.py".
2. Define active and terminal signal status semantics.
3. Instantiate the canonical Tracker in "main.py".
4. Connect duplicate validation to the Tracker.
5. Register each final approved signal exactly once.
6. Add restart persistence and duplicate registration tests.
7. Run targeted and full regression tests.

Phase B — Durable History

1. Define the permanent History storage strategy.
2. Verify persistence across separate GitHub Actions runs.
3. Verify backup and recovery.
4. Verify data integrity and concurrency behavior.
5. Keep recurring scanner execution disabled until verified.

Phase C — Analytics Workflow

1. Add explicit Analytics execution.
2. Verify canonical History input.
3. Verify Analytics output.
4. Verify snapshot timestamp consistency.
5. Verify backup and error handling.
6. Add fixture-based report reconciliation tests.

Phase D — Daily Reporting

Implement the 00:05 Bangladesh-time report schedule only after durable History and Analytics execution are verified.

Verify Telegram delivery and report completeness.

Phase E — Final Validation

1. Complete full pipeline integration.
2. Complete historical backtesting.
3. Complete out-of-sample validation.
4. Complete at least 100 entry-eligible forward observations.
5. Analyze net returns after fees and slippage.
6. Review drawdown, profit factor and signal quality.
7. Freeze and review the release candidate.

6. SAFETY REQUIREMENTS

- Binance Spot USDT only.
- No Futures or Margin.
- No short selling.
- No automatic order execution.
- Do not enable live scanner automation during development.
- Do not treat entry touch as actual fill.
- Do not treat target touch as realized PNL.
- Do not fabricate profitability, fees or slippage.
- Do not weaken validation gates to increase signal count.
- Preserve the production "main" branch.
- Require complete-file review and actual test evidence for every source change.

7. CURRENT NEXT TASK

The next development task is:

"signal_tracker.py" — duplicate detection and application integration contract.

After that, update and test "main.py".

Do not activate Analytics scheduling or scanner automation before the relevant integration and persistence gates pass.

This reconciliation is a documentation update only. It does not certify live readiness or profitability and does not activate any workflow.
