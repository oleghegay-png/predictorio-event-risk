# Predictorio Event Risk — first vertical slice

A deterministic research prototype for event-impact analysis. It takes structured event records with source provenance, maps eligible first-public timestamps to an NYSE trading session, estimates a market model, calculates abnormal returns/CAR, and summarizes the observed reactions for tickers and a sample portfolio.

**This is a retrospective pooled event study, not a historical decision simulation.** The current MVP pools every event selected by a single run-level knowledge cutoff. It does not reconstruct a per-event decision universe, a per-event `decision_as_of`, or historical analogue selection. Those are future scope.

**This is not a validated forecasting model.** The included demo data are synthetic fixtures, not real company announcements or market data. The MVP intentionally returns `exploratory_only` and `inconclusive` verdicts.

## Why this is the first slice

Predictorio's core question is narrower than a general-purpose backtesting platform: what happened to relevant securities after comparable public events, and what would those historical reactions imply descriptively for a sample portfolio? This module builds the calculation and provenance foundation before adding LLM orchestration or a frontend.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytest
predictorio-demo
```

The demo writes `reports/demo_event_study.json` and prints a summary. It uses a fixed random seed so the fixture is reproducible. All demo events are after-session-close announcements.

To run on externally collected data, prepare the three CSVs and run:

```bash
predictorio run \
  --prices data/prices.csv \
  --events data/events.csv \
  --portfolio data/portfolio.csv \
  --knowledge-as-of 2024-11-15T09:30:00-05:00 \
  --outcome-as-of 2025-02-28T16:00:00-05:00 \
  --output reports/event-study.json
```

See `data/events.example.csv`, `data/portfolio.example.csv`, and `data/prices.schema.csv` for input shapes. The example event row is a synthetic fixture, not verified evidence, and must be replaced before a real run.

## Time semantics: knowledge vs outcome

The CLI requires two distinct, timezone-aware cutoffs.

### Run-level knowledge cutoff

`--knowledge-as-of` is a **run-level dataset cutoff**, not a per-event decision timestamp. Only events whose `first_public_at` and `source_published_at` are at or before this instant are selected. All signal construction, including market-model estimation, uses only price sessions whose exchange close is at or before this cutoff. Prices after the knowledge cutoff never influence event selection, features, similarity scoring or claims.

Because the same cutoff is applied to every event, the result is retrospective pooled evidence. A 2023 event and a 2024 event selected by a 2024 cutoff are analyzed together even though the 2024 event was unknowable at the 2023 event's decision time. Per-event `decision_as_of`, point-in-time event universes and historical analogue selection are **not implemented**.

### Realized-outcome cutoff

`--outcome-as-of` is the realized-outcome cutoff. Event-window returns use only price sessions whose exchange close is at or before this instant. An intraday timestamp does not expose that day's closing price; the close becomes available at or after the session close.

The cutoffs are independent. `knowledge_as_of` bounds what may inform selection and signals; `outcome_as_of` bounds which realized sessions may be measured. Setting `outcome_as_of` earlier than `knowledge_as_of` is allowed, but it means signals may use information that post-dates the outcome cutoff.

### Pending and incomplete windows

A window is complete only when every required session through its final day is available by `outcome_as_of` and complete market data are present. Otherwise the event row is either:

- `pending_outcome_window` — the final required session close is after `outcome_as_of`; or
- `incomplete_market_data` — the window has elapsed but an entire required XNYS session or an asset/benchmark return is missing.

Both statuses have `window_complete: false` and `car: null`. They are excluded from ticker and portfolio statistics and reported in `time_semantics` and `data_quality.missing_price_sessions`. Required elapsed XNYS sessions that are absent beyond the end of the supplied price CSV are still counted as missing market data. Required sessions whose close is after `outcome_as_of` are reported separately in `data_quality.pending_price_sessions`, not as missing data.

Ex-post event-study analysis remains possible: set `knowledge_as_of` after the event evidence and `outcome_as_of` after the final event-window session close.

Example: an event first public at `2024-11-14T16:30:00-05:00` maps to the `2024-11-15` XNYS session. With `knowledge_as_of=2024-11-15T09:30:00-05:00`, the event and its pre-event estimation window are available. With `outcome_as_of=2025-02-28T16:00:00-05:00`, the `[0,60]` window is complete. With `outcome_as_of=2024-11-15T11:00:00-05:00`, the event is known but the same-day close is not yet available, so every window that includes November 15 is `pending_outcome_window`. If the outcome cutoff is later but a required session is absent from the price input, the row becomes `incomplete_market_data` instead.

## Daily-price event timing

Daily close-to-close returns cannot isolate the reaction to an intraday announcement. The MVP therefore accepts only:

- announcements at or after the regular XNYS session close, including exactly at the close; and
- announcements on non-trading days (weekends and exchange holidays).

Eligible announcements map to the next XNYS session. The first event-window close-to-close return therefore starts from a close that already reflects the announcement. A run-up during the announcement day's regular session is not counted as post-event reaction.

Pre-market announcements and announcements during the regular session are marked `unsupported_event_timing`. They receive no CAR and are excluded from summaries. An announcement exactly at 16:00 ET, or exactly at an early-close time such as 13:00 ET, is treated conservatively as after-close and maps to the next session.

The `[-5,+5]` window intentionally includes pre-event sessions. `[0,+20]` and `[0,+60]` begin at the mapped event session.

## Input contracts

### Prices CSV

`date,ticker,adj_close`

- `date`: XNYS session date. Non-session dates are rejected.
- `ticker`: uppercase ticker.
- `adj_close`: positive, finite split- and dividend-adjusted close.
- Duplicate `(date, ticker)` rows, nonpositive values, NaN and +/-infinity are rejected.
- The engine constructs only the XNYS session sequence required by the event windows and estimation window. It respects the installed calendar's `first_session` and `last_session`; a window that would extend beyond that horizon raises an explicit calendar-horizon error instead of probing a fixed extension or treating the horizon as missing market data.
- A missing whole session is detected instead of silently shortening or shifting a window. Derived returns, model coefficients, abnormal returns and CARs must also be finite; a non-finite derived value is an explicit data-quality error.

### Event record

The `EventRecord` Pydantic contract requires:

- event ID and event type;
- subject ticker and affected tickers;
- benchmark ticker;
- timezone-aware `first_public_at` and `source_published_at`;
- source URL, title, quote, source ID and source kind.

The first-public timestamp is screened with `classify_event_timing`: after-close and non-trading-day announcements map to the next session; pre-market and intraday announcements are ineligible. A timestamp without timezone is rejected.

The included `data/events.example.csv` is marked `source_kind=synthetic_fixture` and uses a `fixture://` URL. Placeholder URLs or quotes are rejected for non-fixture source kinds. Synthetic fixture identifiers such as `fixture://`, `fixture:`, `synthetic://` and `synthetic:` are rejected for `news`, `sec_filing`, `company_release` and any other real source kind. The current contract supports **one primary source per event**. A source published after `first_public_at` is rejected, and later corroborating sources must not be backdated. Multi-source evidence chains and retrospective verification records are future scope.

### Claims

Claims have exactly one tag: `fact`, `user_assumption`, `model_assumption`, or `inference`.

- `fact` requires a source URL, source timestamp and exact quote.
- a causal claim cannot be tagged as `fact`;
- `model_assumption` requires a rationale;
- `inference` requires upstream claim IDs.

## Event-study specification

- Estimation window: sessions `[-250, -30]` relative to event session.
- Market model: `r_asset = alpha + beta * r_benchmark`.
- Abnormal return: actual asset return minus market-model expected return.
- CAR windows: `[-5, +5]`, `[0, +20]`, `[0, +60]`.
- Portfolio CAR: weighted sum of the holdings' event-level CARs, with complete, pending and missing portfolio weight reported separately.

Market-model safeguards:

- A benchmark that is also an affected ticker is rejected. The same rule is applied across the pooled run: a benchmark ticker may not be an affected ticker in any included event, because that would contaminate the market-model benchmark for the whole sample.
- Flat or rank-deficient benchmark estimation data raise an explicit error rather than producing a meaningless fit.
- Flat affected-asset estimation returns are rejected as degenerate. They provide no identifying variation and would produce a meaningless market-model fit.
- Model coefficients, abnormal returns, cumulative returns and CARs must be finite. Infinite or NaN derived values raise an explicit data-quality error and are never marked complete or serialized as JSON.

A CAR window is complete only when its final session close is at or before `outcome_as_of` and all required sessions and returns are present. Otherwise it is `pending_outcome_window` or `incomplete_market_data` with no CAR. Ticker summary `summary_status` reports single statuses (`complete_windows`, `pending_only`, `unsupported_timing_only`, `incomplete_data_only`) or an explicit `mixed_*` label when multiple statuses coexist for the same ticker and window; the status therefore agrees with the separate event counts.

The first version reports descriptive means, medians and positive-event shares over complete windows only. The naive t-statistic is diagnostic only. It is not used to assign a verdict because clustered events, overlapping windows and issuer dependence require dependence-aware inference. Verdicts therefore remain `inconclusive`.

### Portfolio aggregation

Portfolio summaries report `complete_weight`, `pending_weight` and `missing_weight`, plus `invested_weight` and `cash_weight`. `portfolio_car` is computed only over complete holdings. `portfolio_car_basis` is `full_holdings` only when complete weight equals invested weight; otherwise it is `complete_holdings_only` or `no_complete_holdings`. Separate flags `has_pending_outcomes`, `has_incomplete_coverage`, `has_unsupported_timing` and `has_incomplete_market_data` remain visible. A partial-coverage CAR is never presented as the full portfolio result.

## Known limitations

1. This is a retrospective pooled event study. Per-event `decision_as_of`, point-in-time event universes and historical analogue selection are not implemented.
2. Only after-close and non-trading-day announcements are supported with daily close-to-close returns.
3. Event discovery and source verification are manual; no news or SEC adapter is included yet. Every source quote still requires human verification against the original document.
4. Each event carries one primary source. Later corroborating sources are not modelled and must not be backdated.
5. CSV source provenance and historical source availability still require a separate audit.
6. The module does not establish a survivorship-safe historical security universe.
7. Earnings and other confounder calendars are not yet integrated.
8. No cluster bootstrap, sensitivity grid, regime analysis or out-of-sample predictive test is implemented.
9. Adjusted prices must be supplied by a provider whose adjustment and historical-revision behaviour is understood.
10. Exchange-session coverage is bounded by the installed XNYS calendar. A requested window beyond `first_session`/`last_session` raises an explicit calendar-horizon error; the calendar package must be updated to analyze later events.

## Project guardrails

See [AGENTS.md](AGENTS.md) and [PROJECT_SCOPE.md](PROJECT_SCOPE.md). No `.env` is needed for this deterministic slice; never commit API keys or tokens.

## Experimental AI report explanation

An optional, **experimental** layer that explains an existing deterministic report in plain language.
It is not the Research Agent, not event discovery, not independent source verification and not a
validated forecasting system. It never changes engine figures and is off by default.

```bash
python -m predictorio.demo
python -m predictorio.explain --report reports/demo_event_study.json --provider mock   # offline, deterministic
python -m predictorio.cli run ... --explain --llm-provider mock                        # same, from the CLI
```

- Output is a separate file, `<report>.explanation.json`; the engine result is never overwritten.
- Only an allowlist of aggregate fields (time semantics, counts, ticker and portfolio aggregate CAR
  statistics, statuses, limitations) is given to a provider. No sources, quotes, prices, CSV contents,
  holdings or weights.
- A provider never writes the explanation and cannot choose which facts appear. Python builds a registry
  of every figure in the engine report (ticker and portfolio CARs, counts, shares, ...), each with an
  unambiguous ID (scope, ticker or event id, window, metric). A provider may only return an ordered list of
  those IDs. Python accepts it only as an exact permutation of the registry (nothing missing, duplicated or
  unknown, no extra fields); otherwise it uses the canonical order and records the fallback in the artifact.
- Every fact is rendered exactly once from fixed templates using the report's own values, and every engine
  limitation is included verbatim. The artifact carries coverage metadata (eligible, rendered, omitted and
  duplicate facts). Reports with an unsupported status, oversized text, or no facts are refused, never
  truncated. No lexical screening of free text is used.
- `--llm-provider gemini` uses the Gemini Interactions API with `store=False` and
  `automatic_continuation=False`. It needs `pip install -e ".[gemini]"`, `GEMINI_API_KEY` and
  `PREDICTORIO_GEMINI_MODEL`, and fails closed otherwise. These settings do not guarantee the absence of
  provider-side processing or logging. Live Gemini output has not been verified in this repository's tests.
