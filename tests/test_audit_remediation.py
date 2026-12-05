"""Regression tests for the independent audit remediation batch."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from predictorio import cli
from predictorio.calendar import (
    CalendarHorizonError,
    resolve_event_session,
    session_close,
)
from predictorio.contracts import EventRecord, PortfolioPosition
from predictorio.demo import make_demo_inputs
from predictorio.engine import EventStudyConfig, run_event_study, validate_prices
from predictorio.loaders import read_events_csv

NY = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]


def make_fixture_event(
    event_id: str,
    first_public_at: datetime,
    *,
    subject_ticker: str = "META",
    affected_tickers: list[str] | None = None,
    benchmark_ticker: str = "XLK",
) -> EventRecord:
    affected = affected_tickers or [subject_ticker]
    return EventRecord(
        event_id=event_id,
        event_type="technology_workforce_reduction",
        subject_ticker=subject_ticker,
        affected_tickers=affected,
        benchmark_ticker=benchmark_ticker,
        first_public_at=first_public_at,
        source_published_at=first_public_at,
        source_url=f"fixture://{event_id}",
        source_title="Synthetic regression fixture — not real evidence",
        source_quote="SYNTHETIC TEST DATA ONLY; do not treat as historical evidence.",
        source_id=f"fixture:{event_id}",
        source_kind="synthetic_fixture",
    )


def make_price_frame(
    start: str,
    end: str,
    tickers: tuple[str, ...] = ("META", "XLK"),
    seed: int = 17,
) -> pd.DataFrame:
    calendar = xcals.get_calendar("XNYS")
    sessions = [timestamp.date() for timestamp in calendar.sessions_in_range(start, end)]
    rng = np.random.default_rng(seed)
    market = rng.normal(0.0002, 0.008, len(sessions))
    rows: list[dict] = []
    for ticker in tickers:
        if ticker == "XLK":
            returns = market
        else:
            returns = 0.0001 + 1.05 * market + rng.normal(0.0, 0.005, len(sessions))
        prices = 100.0 * np.cumprod(1.0 + returns)
        rows.extend(
            {
                "date": day.isoformat(),
                "ticker": ticker,
                "adj_close": float(price),
            }
            for day, price in zip(sessions, prices)
        )
    return pd.DataFrame(rows)


def sessions_and_event_index(
    prices: pd.DataFrame, event: EventRecord
) -> tuple[list, int]:
    sessions = sorted(pd.to_datetime(prices["date"]).dt.date.unique())
    return sessions, sessions.index(resolve_event_session(event.first_public_at))


def test_recent_short_windows_do_not_require_calendar_extension():
    """Exact audit regression: event 2026-12-04 16:30 ET with prices to 2026-12-10."""
    prices = make_price_frame("2025-10-01", "2026-12-10")
    event = make_fixture_event(
        "AUDIT-2026-12-04",
        datetime(2026, 12, 4, 16, 30, tzinfo=NY),
    )

    result = run_event_study(
        prices,
        [event],
        [PortfolioPosition(ticker="META", weight=1.0)],
        EventStudyConfig(
            min_estimation_observations=180,
            windows=((0, 0), (0, 1)),
        ),
        knowledge_as_of=datetime(2026, 12, 7, 23, 59, tzinfo=NY),
        outcome_as_of=datetime(2026, 12, 10, 23, 59, tzinfo=NY),
    )

    rows = result["event_results"]
    assert len(rows) == 2
    assert {row["window"] for row in rows} == {"[0,0]", "[0,1]"}
    assert all(row["event_session"] == "2026-12-07" for row in rows)
    assert all(row["status"] == "complete" for row in rows)
    assert all(row["window_complete"] is True for row in rows)
    assert all(row["car"] is not None and np.isfinite(row["car"]) for row in rows)
    long_row = next(row for row in rows if row["window"] == "[0,1]")
    assert long_row["window_end_session"] == "2026-12-08"


def test_window_beyond_calendar_horizon_is_a_controlled_error():
    prices, _, _ = make_demo_inputs()
    event = make_fixture_event(
        "BEYOND-HORIZON",
        datetime(2027, 11, 15, 16, 30, tzinfo=NY),
    )

    with pytest.raises(CalendarHorizonError, match="calendar horizon"):
        run_event_study(
            prices,
            [event],
            [PortfolioPosition(ticker="META", weight=1.0)],
            EventStudyConfig(min_estimation_observations=180, windows=((0, 60),)),
        )


def make_real_source_event(**overrides) -> EventRecord:
    base = {
        "event_id": "REAL-001",
        "event_type": "technology_workforce_reduction",
        "subject_ticker": "META",
        "affected_tickers": ["META"],
        "benchmark_ticker": "XLK",
        "first_public_at": datetime(2024, 1, 2, 16, 30, tzinfo=NY),
        "source_published_at": datetime(2024, 1, 2, 16, 30, tzinfo=NY),
        "source_url": "https://www.reuters.com/technology/verified-report",
        "source_title": "Verified report",
        "source_quote": "The company confirmed the workforce reduction.",
        "source_id": "reuters:verified",
        "source_kind": "news",
    }
    base.update(overrides)
    return EventRecord(**base)


@pytest.mark.parametrize(
    "source_kind",
    ["news", "sec_filing", "company_release"],
)
@pytest.mark.parametrize(
    "overrides",
    [
        {"source_url": "fixture://REAL-001"},
        {"source_url": "synthetic://REAL-001"},
        {"source_id": "fixture:REAL-001"},
        {"source_id": "synthetic:REAL-001"},
    ],
)
def test_real_source_kind_rejects_synthetic_fixture_identifiers(source_kind, overrides):
    with pytest.raises(ValidationError, match="synthetic fixture"):
        make_real_source_event(source_kind=source_kind, **overrides)


def test_event_loader_rejects_fixture_url_for_real_source_kind(tmp_path):
    path = tmp_path / "events.csv"
    frame = pd.read_csv(ROOT / "data/events.example.csv")
    frame.loc[0, "source_kind"] = "news"
    frame.loc[0, "source_url"] = "fixture://AUDIT-REAL"
    frame.loc[0, "source_title"] = "Verified company release"
    frame.loc[0, "source_quote"] = "The company confirmed the workforce reduction."
    frame.loc[0, "source_id"] = "reuters:verified"
    frame.to_csv(path, index=False)

    with pytest.raises(ValueError, match="synthetic fixture"):
        read_events_csv(path)


@pytest.mark.parametrize("bad_value", [np.inf, -np.inf])
def test_validate_prices_rejects_non_finite_values(bad_value):
    frame = pd.DataFrame(
        [{"date": "2024-01-02", "ticker": "META", "adj_close": bad_value}]
    )
    with pytest.raises(ValueError, match="finite"):
        validate_prices(frame)


def test_nonfinite_derived_return_is_rejected():
    calendar = xcals.get_calendar("XNYS")
    sessions = [
        timestamp.date()
        for timestamp in calendar.sessions_in_range("2024-01-02", "2025-12-31")
    ]
    event_index = 300
    meta_prices = [100.0 * (1.0 + 0.01 * np.sin(index)) for index in range(len(sessions))]
    meta_prices[event_index - 1] = 1e-300
    meta_prices[event_index] = 1e300
    xlk_prices = [100.0 * (1.0 + 0.01 * np.cos(index)) for index in range(len(sessions))]

    rows = []
    for index, day in enumerate(sessions):
        rows.append({"date": day.isoformat(), "ticker": "META", "adj_close": meta_prices[index]})
        rows.append({"date": day.isoformat(), "ticker": "XLK", "adj_close": xlk_prices[index]})
    prices = pd.DataFrame(rows)
    first_public = session_close(sessions[event_index - 1]) + timedelta(minutes=1)
    event = make_fixture_event("OVERFLOW-RETURN", first_public)

    with pytest.raises(ValueError, match="derived price return is non-finite"):
        run_event_study(
            prices,
            [event],
            [PortfolioPosition(ticker="META", weight=1.0)],
            EventStudyConfig(min_estimation_observations=180, windows=((0, 0),)),
        )


def test_nonfinite_derived_cumulative_return_is_rejected():
    calendar = xcals.get_calendar("XNYS")
    sessions = [
        timestamp.date()
        for timestamp in calendar.sessions_in_range("2024-01-02", "2026-12-31")
    ]
    event_index = 300
    meta_prices = [100.0 * (1.0 + 0.01 * np.sin(index)) for index in range(len(sessions))]
    for index in range(event_index - 1, len(sessions)):
        if index == event_index - 1:
            meta_prices[index] = 1e-300
        elif index <= event_index + 60:
            offset = index - event_index
            meta_prices[index] = 10.0 ** (-300 + 10 * offset)
        else:
            meta_prices[index] = 1e300
    xlk_prices = [100.0 * (1.0 + 0.01 * np.cos(index)) for index in range(len(sessions))]

    rows = []
    for index, day in enumerate(sessions):
        rows.append({"date": day.isoformat(), "ticker": "META", "adj_close": meta_prices[index]})
        rows.append({"date": day.isoformat(), "ticker": "XLK", "adj_close": xlk_prices[index]})
    prices = pd.DataFrame(rows)
    first_public = session_close(sessions[event_index - 1]) + timedelta(minutes=1)
    event = make_fixture_event("OVERFLOW-CAR", first_public)

    with pytest.raises(ValueError, match="cumulative return is non-finite"):
        run_event_study(
            prices,
            [event],
            [PortfolioPosition(ticker="META", weight=1.0)],
            EventStudyConfig(min_estimation_observations=180, windows=((0, 60),)),
        )


def test_result_json_contains_no_nan_or_infinity_tokens():
    prices, events, portfolio = make_demo_inputs()
    result = run_event_study(
        prices,
        events,
        portfolio,
        EventStudyConfig(min_estimation_observations=180),
    )
    text = json.dumps(result, allow_nan=False)
    assert "NaN" not in text
    assert "Infinity" not in text


def event_at_session(sessions: list, index: int, event_id: str) -> EventRecord:
    first_public = session_close(sessions[index - 1]) + timedelta(minutes=1)
    return make_fixture_event(event_id, first_public)


def test_mixed_pending_incomplete_and_complete_summary_status():
    prices, _, _ = make_demo_inputs()
    sessions = sorted(pd.to_datetime(prices["date"]).dt.date.unique())
    anchor = 330
    complete_event = event_at_session(sessions, anchor - 50, "MIXED-COMPLETE")
    pending_event = event_at_session(sessions, anchor + 30, "MIXED-PENDING")
    incomplete_event = event_at_session(sessions, anchor + 3, "MIXED-INCOMPLETE")
    missing_session = sessions[anchor + 10]
    damaged = prices.loc[
        pd.to_datetime(prices["date"]).dt.date != missing_session
    ].copy()

    result = run_event_study(
        damaged,
        [complete_event, pending_event, incomplete_event],
        [PortfolioPosition(ticker="META", weight=1.0)],
        EventStudyConfig(min_estimation_observations=180, windows=((0, 20),)),
        knowledge_as_of=session_close(sessions[anchor + 30]) + timedelta(hours=1),
        outcome_as_of=session_close(sessions[anchor + 25]),
    )

    assert len(result["ticker_summary"]) == 1
    row = result["ticker_summary"][0]
    assert row["ticker"] == "META"
    assert row["window"] == "[0,20]"
    assert row["n_events"] == 1
    assert row["n_pending_events"] == 1
    assert row["n_incomplete_data_events"] == 1
    assert row["n_unsupported_events"] == 0
    assert row["summary_status"] == "mixed_complete_pending_incomplete_data"


def test_mixed_pending_and_incomplete_summary_status_without_complete_rows():
    prices, _, _ = make_demo_inputs()
    sessions = sorted(pd.to_datetime(prices["date"]).dt.date.unique())
    anchor = 330
    pending_event = event_at_session(sessions, anchor + 30, "MIXED-PENDING-ONLY")
    incomplete_event = event_at_session(sessions, anchor + 3, "MIXED-INCOMPLETE-ONLY")
    missing_session = sessions[anchor + 10]
    damaged = prices.loc[
        pd.to_datetime(prices["date"]).dt.date != missing_session
    ].copy()

    result = run_event_study(
        damaged,
        [pending_event, incomplete_event],
        [PortfolioPosition(ticker="META", weight=1.0)],
        EventStudyConfig(min_estimation_observations=180, windows=((0, 20),)),
        knowledge_as_of=session_close(sessions[anchor + 30]) + timedelta(hours=1),
        outcome_as_of=session_close(sessions[anchor + 25]),
    )

    assert len(result["ticker_summary"]) == 1
    row = result["ticker_summary"][0]
    assert row["n_events"] == 0
    assert row["n_pending_events"] == 1
    assert row["n_incomplete_data_events"] == 1
    assert row["n_unsupported_events"] == 0
    assert row["summary_status"] == "mixed_pending_incomplete_data"


def test_missing_required_elapsed_sessions_beyond_price_range_are_reported():
    prices, events, portfolio = make_demo_inputs()
    event = events[0]
    sessions, event_index = sessions_and_event_index(prices, event)
    cutoff_session = sessions[event_index + 2]
    truncated = prices.loc[
        pd.to_datetime(prices["date"]).dt.date <= cutoff_session
    ].copy()

    result = run_event_study(
        truncated,
        [event],
        portfolio,
        EventStudyConfig(
            min_estimation_observations=180,
            windows=((0, 3), (0, 10)),
        ),
        knowledge_as_of=event.first_public_at + timedelta(hours=1),
        outcome_as_of=session_close(sessions[event_index + 10]),
    )

    expected_missing = {
        sessions[index].isoformat() for index in range(event_index + 3, event_index + 11)
    }
    quality = result["data_quality"]
    assert expected_missing <= set(quality["missing_price_sessions"])
    assert quality["missing_price_sessions_count"] >= len(expected_missing)
    assert quality["pending_price_sessions"] == []
    assert all(row["status"] == "incomplete_market_data" for row in result["event_results"])


def test_future_pending_sessions_are_kept_separate_from_missing_sessions():
    prices, events, portfolio = make_demo_inputs()
    event = events[0]
    sessions, event_index = sessions_and_event_index(prices, event)
    cutoff_session = sessions[event_index + 2]
    truncated = prices.loc[
        pd.to_datetime(prices["date"]).dt.date <= cutoff_session
    ].copy()

    result = run_event_study(
        truncated,
        [event],
        portfolio,
        EventStudyConfig(min_estimation_observations=180, windows=((0, 10),)),
        knowledge_as_of=event.first_public_at + timedelta(hours=1),
        outcome_as_of=session_close(sessions[event_index + 2]),
    )

    expected_pending = {
        sessions[index].isoformat() for index in range(event_index + 3, event_index + 11)
    }
    quality = result["data_quality"]
    assert expected_pending <= set(quality["pending_price_sessions"])
    assert expected_pending.isdisjoint(quality["missing_price_sessions"])
    assert all(row["status"] == "pending_outcome_window" for row in result["event_results"])


def test_event_sessions_are_null_for_unsupported_timing():
    prices, events, portfolio = make_demo_inputs()
    intraday = events[0].model_copy(
        update={
            "first_public_at": datetime(2024, 11, 14, 11, 0, tzinfo=NY),
            "source_published_at": datetime(2024, 11, 14, 11, 0, tzinfo=NY),
        }
    )

    result = run_event_study(
        prices,
        [intraday],
        portfolio,
        EventStudyConfig(min_estimation_observations=180),
    )

    assert result["data_quality"]["event_sessions"][intraday.event_id] is None
    assert all(row["event_session"] is None for row in result["event_results"])
    assert all(
        row["status"] == "unsupported_event_timing" for row in result["event_results"]
    )


def test_config_rejects_empty_event_windows():
    with pytest.raises(ValueError, match="at least one event window"):
        EventStudyConfig(windows=())


def test_config_rejects_duplicate_event_windows():
    with pytest.raises(ValueError, match="duplicate event windows"):
        EventStudyConfig(windows=((0, 5), (0, 5)))


def test_cli_prints_analysis_mode_and_key_limitations(tmp_path, monkeypatch, capsys):
    prices, _, _ = make_demo_inputs()
    prices_path = tmp_path / "prices.csv"
    output_path = tmp_path / "event-study.json"
    prices.to_csv(prices_path, index=False)

    monkeypatch.setattr(
        "sys.argv",
        [
            "predictorio",
            "run",
            "--prices",
            str(prices_path),
            "--events",
            str(ROOT / "data/events.example.csv"),
            "--portfolio",
            str(ROOT / "data/portfolio.example.csv"),
            "--knowledge-as-of",
            "2024-11-15T09:30:00-05:00",
            "--outcome-as-of",
            "2026-12-02T23:59:00-05:00",
            "--output",
            str(output_path),
        ],
    )

    cli.main()
    output = capsys.readouterr().out
    assert "retrospective_pooled_event_study" in output
    assert "Key limitations" in output
    assert "not a historical decision simulation" in output
    assert output_path.exists()
    text = output_path.read_text(encoding="utf-8")
    assert "NaN" not in text
    assert "Infinity" not in text
    json.loads(text)


def test_cross_event_benchmark_overlap_is_rejected():
    prices, events, portfolio = make_demo_inputs()
    first_event = events[0]
    conflicting_event = make_fixture_event(
        "CROSS-EVENT-BENCHMARK",
        first_event.first_public_at,
        subject_ticker="XLK",
        affected_tickers=["XLK"],
        benchmark_ticker="SPY",
    )

    with pytest.raises(ValueError, match="cross-event benchmark overlap"):
        run_event_study(
            prices,
            [first_event, conflicting_event],
            portfolio,
            EventStudyConfig(min_estimation_observations=180),
        )


def test_flat_affected_asset_estimation_data_is_rejected():
    prices, events, portfolio = make_demo_inputs()
    flat_asset = prices.copy()
    flat_asset.loc[flat_asset["ticker"] == "META", "adj_close"] = 100.0

    with pytest.raises(ValueError, match="affected-asset estimation returns are flat"):
        run_event_study(
            flat_asset,
            [events[0]],
            portfolio,
            EventStudyConfig(min_estimation_observations=180),
        )
