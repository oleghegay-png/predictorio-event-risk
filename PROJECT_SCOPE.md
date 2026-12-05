# Predictorio Event Risk — MVP scope lock

## Product statement
Analyze how a defined class of public events was historically associated with market reactions in affected securities, and summarize the observed reactions for a sample portfolio.

The current MVP is a **retrospective pooled event study**, not a historical decision simulation. A single run-level `knowledge_as_of` cutoff selects the pooled sample. Per-event `decision_as_of`, point-in-time event universes and historical analogue selection are future scope.

## In scope for the first vertical slice
1. Accept structured, source-backed event records with one primary source.
2. Classify first-public timestamps and accept only after-close or non-trading-day announcements.
3. Resolve eligible timestamps to the next XNYS session.
4. Accept adjusted daily close prices as CSV and validate the required XNYS session sequence.
5. Estimate a market model on sessions [-250, -30].
6. Calculate abnormal returns and CAR for windows [-5, +5], [0, +20], [0, +60].
7. Distinguish complete, pending and incomplete-data event windows.
8. Summarize event-level CARs by ticker and calculate weighted sample-portfolio CAR with explicit complete, pending and missing weights.
9. Report data quality, sample sizes, timing status and limitations.

## Provisional demo theme
US-listed technology-company workforce-reduction announcements. This is a demo category only; it is not yet an approved complete event taxonomy or a complete historical dataset.

## Explicitly out of scope
- Per-event `decision_as_of`, point-in-time event universes and historical analogue selection.
- Multi-source evidence chains and retrospective verification records.
- General-purpose natural-language backtesting builder.
- Broad financial Q&A assistant.
- Automated causal inference.
- Live orders, broker connectivity or portfolio recommendations.
- Universal news ingestion, user accounts, persistent memory or multi-agent orchestration.
- Sponsor integrations with no confirmed need.

## Acceptance criteria
- The product is labelled a retrospective pooled event study. The global `knowledge_as_of` is documented as a run-level dataset cutoff, not a per-event decision timestamp.
- Only after-close and non-trading-day announcements are treated as eligible. Pre-market and intraday announcements are rejected from clean event windows or marked `unsupported_event_timing`.
- An announcement exactly at the regular close, including an early close, maps conservatively to the next XNYS session.
- For eligible events, the first event-window close-to-close return contains no pre-announcement regular-session movement.
- A `knowledge_as_of` cutoff excludes event evidence and source records not available by that instant. No price session after the cutoff may influence event selection, signal construction or features.
- An `outcome_as_of` cutoff bounds realized outcomes by exchange session close. An intraday cutoff does not expose that day's closing price.
- Event windows not fully elapsed by `outcome_as_of` are marked `pending_outcome_window` and are excluded from complete-window summaries.
- An elapsed window missing an entire required XNYS session or an asset/benchmark return is marked `incomplete_market_data`, not silently shifted or imputed.
- A benchmark that is also an affected ticker is rejected, including cross-event overlap where one event's benchmark is another event's affected ticker.
- Flat or rank-deficient benchmark or affected-asset estimation data raise an explicit error.
- Duplicate, nonpositive and non-finite price rows are rejected. Non-finite derived returns, coefficients, abnormal returns and CARs raise an explicit error and are never serialized or marked complete.
- Required XNYS sessions are generated from the installed calendar horizon. A window beyond `first_session`/`last_session` raises an explicit calendar-horizon error rather than being treated as missing market data.
- Market-model estimation and event-window calculations are deterministic.
- Portfolio weights above 100% are rejected. Portfolio summaries report complete, pending and missing weights plus separate pending/incomplete/unsupported flags.
- Placeholder source URLs or quotes are rejected unless `source_kind=synthetic_fixture`.
- MVP results remain labelled `exploratory_only`; every verdict is `inconclusive` until dependence-aware inference, sensitivity testing, point-in-time source coverage and survivorship checks are implemented.
- Synthetic fixtures are visibly labelled and never presented as historical market evidence.
