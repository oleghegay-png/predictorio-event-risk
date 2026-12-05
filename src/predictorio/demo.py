"""Generate a deterministic synthetic fixture and run the MVP end to end."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from .calendar import classify_event_timing
from .contracts import EventRecord, PortfolioPosition
from .engine import EventStudyConfig, run_event_study

NY = ZoneInfo("America/New_York")


def make_demo_inputs() -> tuple[pd.DataFrame, list[EventRecord], list[PortfolioPosition]]:
    calendar = xcals.get_calendar("XNYS")
    sessions = calendar.sessions_in_range("2022-01-03", "2026-12-01")
    dates = [session.date() for session in sessions]
    rng = np.random.default_rng(20261205)
    market = rng.normal(0.00025, 0.009, len(dates))

    tickers = {"XLK": (1.0, 0.0), "META": (1.15, 0.012), "GOOGL": (1.05, 0.010), "MSFT": (0.95, 0.009)}
    returns: dict[str, np.ndarray] = {"XLK": market.copy()}
    for ticker, (beta, noise_sd) in tickers.items():
        if ticker == "XLK":
            continue
        returns[ticker] = 0.00015 + beta * market + rng.normal(0.0, noise_sd, len(dates))

    event_indices = [330, 650, 970]
    event_defs = [
        ("SYN-LAYOFF-001", "META"),
        ("SYN-LAYOFF-002", "GOOGL"),
        ("SYN-LAYOFF-003", "MSFT"),
    ]
    for event_index in event_indices:
        for ticker in ("META", "GOOGL", "MSFT"):
            returns[ticker][event_index] += 0.030
            returns[ticker][event_index + 1 : event_index + 6] += 0.006

    rows = []
    for ticker, daily_returns in returns.items():
        prices = 100.0 * np.cumprod(1.0 + daily_returns)
        rows.extend(
            {"date": day.isoformat(), "ticker": ticker, "adj_close": float(price)}
            for day, price in zip(dates, prices)
        )
    price_frame = pd.DataFrame(rows)

    events = []
    for (event_id, subject), event_index in zip(event_defs, event_indices):
        # Announce after the close of the prior session so the mapped event
        # session is dates[event_index] and the first window return starts from
        # the already-public announcement-day close.
        announcement_day = dates[event_index - 1]
        first_public = datetime(
            announcement_day.year,
            announcement_day.month,
            announcement_day.day,
            16,
            30,
            tzinfo=NY,
        )
        events.append(
            EventRecord(
                event_id=event_id,
                event_type="technology_workforce_reduction",
                subject_ticker=subject,
                affected_tickers=["META", "GOOGL", "MSFT"],
                benchmark_ticker="XLK",
                first_public_at=first_public,
                source_published_at=first_public,
                source_url=f"fixture://{event_id}",
                source_title="Synthetic fixture event — not a real company announcement",
                source_quote="SYNTHETIC TEST DATA ONLY; do not treat as historical evidence.",
                source_id=f"fixture:{event_id}",
                source_kind="synthetic_fixture",
            )
        )
    assert all(classify_event_timing(event.first_public_at).eligible for event in events)

    portfolio = [
        PortfolioPosition(ticker="META", weight=0.40),
        PortfolioPosition(ticker="GOOGL", weight=0.35),
        PortfolioPosition(ticker="MSFT", weight=0.25),
    ]
    return price_frame, events, portfolio


def main() -> None:
    prices, events, portfolio = make_demo_inputs()
    knowledge_as_of = max(event.first_public_at for event in events) + timedelta(days=1)
    outcome_as_of = datetime(2026, 12, 2, 23, 59, tzinfo=NY)
    result = run_event_study(
        prices,
        events,
        portfolio,
        EventStudyConfig(min_estimation_observations=180),
        knowledge_as_of=knowledge_as_of,
        outcome_as_of=outcome_as_of,
    )
    out = Path("reports/demo_event_study.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    print(f"Wrote {out}")
    print("SYNTHETIC FIXTURE — NOT REAL MARKET EVIDENCE")
    print(f"Analysis mode: {result['time_semantics']['analysis_mode']}")
    print(f"knowledge_as_of={knowledge_as_of.isoformat()} (event/signal cutoff)")
    print(f"outcome_as_of={outcome_as_of.isoformat()} (realized-outcome cutoff)")
    print("Event timing: all demo events are after-session-close announcements.")
    print(pd.DataFrame(result["ticker_summary"]).to_string(index=False))
    print("\nPortfolio event CARs:")
    print(pd.DataFrame(result["portfolio_summary"]).to_string(index=False))
    print("\nAll verdicts are intentionally inconclusive in this MVP.")


if __name__ == "__main__":
    main()
