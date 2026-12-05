# Predictorio agent instructions

## Product boundary
- Build Predictorio Event Risk, not a general prompt-to-backtest SaaS.
- Current vertical slice: source-backed event record -> eligible XNYS session -> deterministic market-model event study -> ticker and sample-portfolio summaries.
- The current product is a retrospective pooled event study, not a historical decision simulation. Per-event `decision_as_of`, point-in-time event universes and historical analogue selection are future scope.
- No order placement, live trading, investment recommendations, or claims of causal impact.

## Research invariants
- LLMs may propose and explain; Python computes every financial number.
- A `fact` requires source URL, source publication timestamp and exact quote.
- Causal claims must never be tagged as facts.
- Inferences must name their upstream claim IDs.
- Event timestamps must be timezone-aware.
- Global `knowledge_as_of` is a run-level dataset cutoff, not a per-event decision timestamp. Do not describe pooled results as a historical decision simulation.
- Daily-price event timing: accept only after-close or non-trading-day announcements. Pre-market and intraday announcements must be rejected or marked `unsupported_event_timing`. An announcement exactly at the regular close, including an early close, maps conservatively to the next session.
- For eligible events, the first event-window close-to-close return must contain no pre-announcement regular-session movement.
- Point-in-time filters must use the source's actual publication timestamp. Do not infer historical availability from an article's current page or event date alone.
- Separate `knowledge_as_of` (event evidence and signal cutoff) from `outcome_as_of` (realized-outcome cutoff). No price session after `knowledge_as_of` may influence event selection, signal construction or features. An intraday `outcome_as_of` must not expose the same day's close.
- Event windows not fully elapsed by `outcome_as_of` are pending, not complete CARs.
- An elapsed window missing an entire required XNYS session or an asset/benchmark return is incomplete market data, not a silently shifted window.
- Never use future prices to calculate a historical event's inputs or choose analogues.
- Reject a benchmark that is also an affected ticker, including cross-event overlap where one event's benchmark is another event's affected ticker. Reject flat or rank-deficient benchmark or affected-asset estimation data instead of producing a meaningless fit.
- Reject non-finite prices and non-finite derived returns, coefficients, abnormal returns or CARs. Never serialize NaN or infinity as JSON and never mark an infinite CAR complete.
- Keep exploratory results distinct from validated results. The current MVP always returns an `inconclusive` verdict.
- Do not silently fill missing prices, source timestamps, or affected tickers.
- Placeholder source URLs or quotes are allowed only for `source_kind=synthetic_fixture`. Each event currently has one primary source; later corroborating sources must not be backdated.
- Keep all APIs read-only. No trade execution tools.

## Engineering rules
- Keep `engine.py` pure: no network, LLM, database or file writes.
- Add deterministic tests for every financial calculation and every data-leakage guard.
- Prefer fixtures over live network calls in CI.
- Do not add sponsor integrations unless they solve a demonstrated need or qualify for a verified prize.
- Never commit `.env`, API keys, tokens or user account data.
