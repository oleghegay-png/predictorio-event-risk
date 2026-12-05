"""Strict CSV readers for externally sourced, manually verified inputs."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from .contracts import EventRecord, PortfolioPosition
from .engine import validate_prices


def _parse_aware_timestamp(value: object, field: str) -> datetime:
    if value is None or pd.isna(value) or not str(value).strip():
        raise ValueError(f"{field} is required")
    timestamp = pd.Timestamp(str(value))
    if timestamp.tzinfo is None:
        raise ValueError(f"{field} must include a timezone offset, e.g. 2024-01-03T08:30:00-05:00")
    return timestamp.to_pydatetime()


def read_prices_csv(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    return validate_prices(frame)


def read_events_csv(path: str | Path) -> list[EventRecord]:
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    required = {
        "event_id", "event_type", "subject_ticker", "affected_tickers", "benchmark_ticker",
        "first_public_at", "source_published_at", "source_url", "source_title", "source_quote",
        "source_id", "source_kind",
    }
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"events CSV missing columns: {sorted(missing)}")
    events: list[EventRecord] = []
    for row in frame.to_dict(orient="records"):
        affected = [ticker.strip() for ticker in row["affected_tickers"].split(";") if ticker.strip()]
        events.append(
            EventRecord(
                event_id=row["event_id"],
                event_type=row["event_type"],
                subject_ticker=row["subject_ticker"],
                affected_tickers=affected,
                benchmark_ticker=row["benchmark_ticker"] or "XLK",
                first_public_at=_parse_aware_timestamp(row["first_public_at"], "first_public_at"),
                source_published_at=_parse_aware_timestamp(row["source_published_at"], "source_published_at"),
                source_url=row["source_url"],
                source_title=row["source_title"],
                source_quote=row["source_quote"],
                source_id=row["source_id"],
                source_kind=row["source_kind"],
            )
        )
    if not events:
        raise ValueError("events CSV contains no events")
    if len({event.event_id for event in events}) != len(events):
        raise ValueError("events CSV contains duplicate event_id values")
    return events


def read_portfolio_csv(path: str | Path) -> list[PortfolioPosition]:
    frame = pd.read_csv(path)
    required = {"ticker", "weight"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"portfolio CSV missing columns: {sorted(missing)}")
    positions = [
        PortfolioPosition(ticker=str(row.ticker), weight=float(row.weight))
        for row in frame.itertuples(index=False)
    ]
    if not positions:
        raise ValueError("portfolio CSV contains no positions")
    if len({position.ticker for position in positions}) != len(positions):
        raise ValueError("portfolio CSV contains duplicate ticker values")
    return positions
