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

## Research Agent addendum

Status: scope addendum approved ahead of implementation. Design baseline: `RESEARCH_AGENT_ARCHITECTURE.md` (v4.1). Nothing described here is implemented yet.

The research agent is a bounded, single-agent layer **around** the existing deterministic engine. It records source-backed event evidence and feeds validated events into the unchanged event study. The product remains a retrospective pooled event study; the engine, `EventRecord`, `Claim`, loaders and point-in-time rules are not changed.

### In scope
- A retrospective workflow that accepts user-supplied evidence with exactly one confirmation tier per event: `primary_source_verified` (verification scope `consistency_only`) or `human_attested`.
- Strict Python validation of timestamps, timezone awareness, exact quotes (verbatim after Unicode NFC normalization, no fuzzy matching), URLs, event timing and cutoffs. LLM output is a proposal and is never trusted.
- Treating all retrieved source content as untrusted data (prompt-injection controls).
- **Auditable** local run bundles that record evidence metadata, hashes, exact quotes, minimal excerpts, validation results, configuration, engine inputs and outputs, and the final report.
- An optional You.com live-discovery adapter that only produces `UNVERIFIED_CANDIDATE` records. The core retrospective workflow, demo and tests do not require You.com.
- Gemini and Mock LLM providers, used for proposals and explanation only. Gemini requests are stateless, single-shot and self-contained.

### Labelling and attestation rules
- Runs containing any human-attested event are labelled **CONDITIONAL**. A human attestation is a user assumption, not independent verification.
- Runs whose included events are all `primary_source_verified` are labelled `PRIMARY_SOURCE_CONSISTENCY_CHECKED`. This is not a statement of source authenticity: the agent checks the internal consistency of a user-supplied record and does not authenticate the document, verify the URL or establish first disclosure.
- Every human-attested event states whether its source is the original disclosure. A later report is rejected as the event source. A news article's timestamp alone never establishes first public disclosure.
- Results remain `exploratory_only` and every verdict remains `inconclusive`.

### Content, inputs and run bundles
- No full source text is stored by default. Full-text storage is a per-run opt-in that requires a rights note, which is the user's attestation and not proof of authorization.
- You.com Search Content (highlights, snippets, descriptions) is never retained in run bundles. Only necessary metadata, URLs, attribution and hashes are kept.
- Price and portfolio CSVs are not copied by default; hashes and limited metadata are recorded. Copying is a per-run opt-in. Synthetic demo inputs may always be stored.
- No cross-run content corpus, cache or index.
- A default run bundle is auditable but **not self-contained**. Replay and quote re-verification require the user to re-supply the original price and portfolio CSVs and source files unless copies were explicitly stored.
- The full deterministic `engine/result.json` is kept in the default bundle as an essential audit artifact. It **may reveal portfolio tickers, portfolio weights and price-derived values**, which may be subject to the input data provider's licensing terms. The user decides whether a bundle may be retained or shared.
- Where the platform supports it, bundle directories are created with mode `0700` and bundle files with mode `0600`. On platforms where these permissions cannot be applied, the agent degrades gracefully, does not fail silently, and tells the user that restrictive permissions could not be applied.
- Bundle writing and `verify_bundle` use no-follow, directory-descriptor traversal where the platform supports it: a symlink inside the bundle tree is a failure and is never written or read through. The configured runs root is trusted and may intentionally be a symlink. Where this protection cannot be established, the agent records that it is unavailable, warns the user, and makes no symlink-safety claim.
- Users are warned to inspect a bundle before sharing it.

### Boundaries unchanged
Retrospective pooled event study with a run-level `knowledge_as_of`; no per-event `decision_as_of`; no point-in-time event universes or historical analogue selection; no causal claims; no trading, orders or recommendations; no price-data provider (prices stay user-supplied CSV); no database; no multi-agent orchestration; no multi-source corroboration chains; no mandatory sponsor integration.
