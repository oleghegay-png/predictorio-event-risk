from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from predictorio.calendar import (
    filter_prices_as_of,
    price_sessions_available_as_of,
    resolve_event_session,
    session_close,
)
from predictorio.contracts import PortfolioPosition
from predictorio.demo import make_demo_inputs
from predictorio.engine import EventStudyConfig, run_event_study

NY = ZoneInfo("America/New_York")
CONFIG = EventStudyConfig(min_estimation_observations=180)


def price_sessions(prices: pd.DataFrame) -> list[date]:
    return sorted(pd.to_datetime(prices["date"]).dt.date.unique())


def signal_inputs(result: dict) -> list[tuple]:
    return [
        (
            row["event_id"],
            row["ticker"],
            row["window"],
            row["alpha_daily"],
            row["beta"],
            row["estimation_observations"],
        )
        for row in result["event_results"]
    ]


def complete_cars(result: dict) -> dict[tuple[str, str, str], float]:
    return {
        (row["event_id"], row["ticker"], row["window"]): row["car"]
        for row in result["event_results"]
        if row["status"] == "complete"
    }


def test_prices_after_knowledge_as_of_do_not_change_selection_or_signal_inputs():
    prices, events, portfolio = make_demo_inputs()
    first_event = events[0]
    knowledge_as_of = first_event.first_public_at + timedelta(hours=1)
    outcome_as_of = datetime(2026, 12, 2, 23, 59, tzinfo=NY)

    baseline = run_event_study(
        prices,
        events,
        portfolio,
        CONFIG,
        knowledge_as_of=knowledge_as_of,
        outcome_as_of=outcome_as_of,
    )

    changed_prices = prices.copy()
    changed_mask = pd.to_datetime(changed_prices["date"]).dt.date >= knowledge_as_of.date()
    changed_prices.loc[changed_mask, "adj_close"] *= 2.0

    changed = run_event_study(
        changed_prices,
        events,
        portfolio,
        CONFIG,
        knowledge_as_of=knowledge_as_of,
        outcome_as_of=outcome_as_of,
    )

    assert baseline["time_semantics"]["events_included"] == 1
    assert {row["event_id"] for row in baseline["event_results"]} == {first_event.event_id}
    assert changed["time_semantics"]["events_included"] == baseline["time_semantics"]["events_included"]
    assert {row["event_id"] for row in changed["event_results"]} == {
        row["event_id"] for row in baseline["event_results"]
    }

    baseline_signals = signal_inputs(baseline)
    changed_signals = signal_inputs(changed)
    assert len(changed_signals) == len(baseline_signals)
    for before, after in zip(baseline_signals, changed_signals):
        assert before[:3] == after[:3]
        assert after[3] == pytest.approx(before[3], rel=1e-12, abs=1e-12)
        assert after[4] == pytest.approx(before[4], rel=1e-12, abs=1e-12)
        assert after[5] == before[5]

    # The changed post-knowledge prices do affect realized outcomes, proving the
    # fixture change was material while signal inputs stayed point-in-time.
    assert any(
        abs(before["car"] - after["car"]) > 1e-9
        for before, after in zip(baseline["event_results"], changed["event_results"])
    )


def test_prices_after_outcome_as_of_do_not_change_realized_car():
    prices, events, portfolio = make_demo_inputs()
    knowledge_as_of = datetime(2026, 12, 2, 23, 59, tzinfo=NY)
    sessions = price_sessions(prices)
    event_idx = sessions.index(resolve_event_session(events[0].first_public_at))
    outcome_as_of = session_close(sessions[event_idx + 65])

    baseline = run_event_study(
        prices,
        events,
        portfolio,
        CONFIG,
        knowledge_as_of=knowledge_as_of,
        outcome_as_of=outcome_as_of,
    )

    changed_prices = prices.copy()
    changed_mask = pd.to_datetime(changed_prices["date"]).dt.date > outcome_as_of.date()
    changed_prices.loc[changed_mask, "adj_close"] *= 3.0

    changed = run_event_study(
        changed_prices,
        events,
        portfolio,
        CONFIG,
        knowledge_as_of=knowledge_as_of,
        outcome_as_of=outcome_as_of,
    )

    baseline_cars = complete_cars(baseline)
    changed_cars = complete_cars(changed)
    assert baseline_cars
    assert set(changed_cars) == set(baseline_cars)
    for key, value in baseline_cars.items():
        assert changed_cars[key] == pytest.approx(value, rel=1e-12, abs=1e-12)

    pending_before = {
        (row["event_id"], row["window"])
        for row in baseline["event_results"]
        if row["status"] != "complete"
    }
    pending_after = {
        (row["event_id"], row["window"])
        for row in changed["event_results"]
        if row["status"] != "complete"
    }
    assert pending_after == pending_before
    assert pending_before
    assert not changed_prices.equals(prices)


def test_windows_not_elapsed_by_outcome_cutoff_are_pending():
    prices, events, portfolio = make_demo_inputs()
    first_event = events[0]
    knowledge_as_of = first_event.first_public_at + timedelta(hours=1)
    sessions = price_sessions(prices)
    event_idx = sessions.index(resolve_event_session(first_event.first_public_at))
    outcome_as_of = session_close(sessions[event_idx + 10])

    result = run_event_study(
        prices,
        events,
        portfolio,
        CONFIG,
        knowledge_as_of=knowledge_as_of,
        outcome_as_of=outcome_as_of,
    )

    complete = [row for row in result["event_results"] if row["window"] == "[-5,5]"]
    pending = [row for row in result["event_results"] if row["window"] != "[-5,5]"]
    assert complete and all(row["status"] == "complete" for row in complete)
    assert pending and all(row["status"] == "pending_outcome_window" for row in pending)
    assert all(row["car"] is None for row in pending)
    assert all(row["positive_car"] is None for row in pending)
    assert all(row["window_complete"] is False for row in pending)
    assert all(row["observed_sessions"] < row["required_sessions"] for row in pending)

    pending_summary = [
        row for row in result["ticker_summary"] if row["window"] == "[0,20]"
    ]
    assert all(row["n_events"] == 0 for row in pending_summary)
    assert all(row["n_pending_events"] == 1 for row in pending_summary)
    assert all(row["summary_status"] == "pending_only" for row in pending_summary)

    pending_portfolio = [
        row
        for row in result["portfolio_summary"]
        if row["window"] in {"[0,20]", "[0,60]"}
    ]
    assert pending_portfolio
    assert all(row["status"] == "pending_outcome_window" for row in pending_portfolio)
    assert all(row["portfolio_car"] is None for row in pending_portfolio)


def test_same_day_close_is_unavailable_before_market_close():
    session = date(2026, 12, 4)
    prices = pd.DataFrame(
        [{"date": session.isoformat(), "ticker": "META", "adj_close": 100.0}]
    )

    before_close = datetime(2026, 12, 4, 15, 59, tzinfo=NY)
    intraday = datetime(2026, 12, 4, 11, 0, tzinfo=NY)
    at_close = datetime(2026, 12, 4, 16, 0, tzinfo=NY)
    after_close = datetime(2026, 12, 4, 16, 1, tzinfo=NY)

    assert filter_prices_as_of(prices, before_close).empty
    assert filter_prices_as_of(prices, intraday).empty
    assert price_sessions_available_as_of(prices, intraday) == set()
    assert len(filter_prices_as_of(prices, at_close)) == 1
    assert price_sessions_available_as_of(prices, at_close) == {session}
    assert len(filter_prices_as_of(prices, after_close)) == 1


def test_complete_historical_windows_remain_calculable_with_late_outcome_as_of():
    prices, events, portfolio = make_demo_inputs()
    knowledge_as_of = datetime(2026, 12, 2, 23, 59, tzinfo=NY)
    outcome_as_of = datetime(2026, 12, 2, 23, 59, tzinfo=NY)

    result = run_event_study(
        prices,
        events,
        portfolio,
        CONFIG,
        knowledge_as_of=knowledge_as_of,
        outcome_as_of=outcome_as_of,
    )

    assert result["time_semantics"]["events_included"] == 3
    assert result["time_semantics"]["pending_event_windows"] == 0
    assert all(row["status"] == "complete" for row in result["event_results"])
    assert all(row["car"] is not None for row in result["event_results"])
    assert all(row["n_pending_events"] == 0 for row in result["ticker_summary"])


def test_after_close_event_return_excludes_announcement_day_run_up():
    prices, events, portfolio = make_demo_inputs()
    event = events[0]
    all_sessions = price_sessions(prices)
    event_session = resolve_event_session(event.first_public_at)
    event_idx = all_sessions.index(event_session)
    announcement_day = all_sessions[event_idx - 1]
    prior_session = all_sessions[event_idx - 2]

    changed = prices.copy()

    def scale_meta_from(target_day: date, target_price: float) -> None:
        dates = pd.to_datetime(changed["date"]).dt.date
        meta = changed["ticker"] == "META"
        current = float(changed.loc[meta & (dates == target_day), "adj_close"].iloc[0])
        factor = target_price / current
        mask = meta & (dates >= target_day)
        changed.loc[mask, "adj_close"] = changed.loc[mask, "adj_close"] * factor

    # Prior close = 100, announcement-day close = 150 (a 50% run-up before the
    # after-close announcement), next session close = 156 (the post-event move).
    scale_meta_from(prior_session, 100.0)
    scale_meta_from(announcement_day, 150.0)
    scale_meta_from(event_session, 156.0)

    result = run_event_study(
        changed,
        [event],
        portfolio,
        EventStudyConfig(min_estimation_observations=180, windows=((0, 0),)),
    )
    row = next(record for record in result["event_results"] if record["ticker"] == "META")
    assert row["event_timing_status"] == "after_session_close"
    assert row["event_session"] == event_session.isoformat()
    assert row["actual_return"] == pytest.approx(156.0 / 150.0 - 1.0, rel=1e-12)
    assert row["actual_return"] < 0.05


def test_portfolio_reports_complete_pending_and_missing_weights():
    prices, events, portfolio = make_demo_inputs()
    event = events[0]
    sessions = price_sessions(prices)
    event_idx = sessions.index(resolve_event_session(event.first_public_at))
    outcome_as_of = session_close(sessions[event_idx + 10])
    extended = [
        PortfolioPosition(ticker="META", weight=0.30),
        PortfolioPosition(ticker="GOOGL", weight=0.30),
        PortfolioPosition(ticker="MSFT", weight=0.30),
        PortfolioPosition(ticker="AAPL", weight=0.10),
    ]

    result = run_event_study(
        prices,
        [event],
        extended,
        CONFIG,
        knowledge_as_of=event.first_public_at + timedelta(hours=1),
        outcome_as_of=outcome_as_of,
    )

    pending_row = next(
        row for row in result["portfolio_summary"] if row["window"] == "[0,20]"
    )
    assert pending_row["portfolio_car"] is None
    assert pending_row["portfolio_car_basis"] == "no_complete_holdings"
    assert pending_row["complete_weight"] == pytest.approx(0.0)
    assert pending_row["pending_weight"] == pytest.approx(0.90)
    assert pending_row["missing_weight"] == pytest.approx(0.10)
    assert pending_row["invested_weight"] == pytest.approx(1.0)
    assert pending_row["invested_weight_coverage"] == pytest.approx(0.0)
    assert pending_row["has_pending_outcomes"] is True
    assert pending_row["has_incomplete_coverage"] is True
    assert pending_row["status"] == "pending_and_incomplete_coverage"

    complete_row = next(
        row for row in result["portfolio_summary"] if row["window"] == "[-5,5]"
    )
    assert complete_row["portfolio_car"] is not None
    assert complete_row["portfolio_car_basis"] == "complete_holdings_only"
    assert complete_row["complete_weight"] == pytest.approx(0.90)
    assert complete_row["pending_weight"] == pytest.approx(0.0)
    assert complete_row["missing_weight"] == pytest.approx(0.10)
    assert complete_row["invested_weight_coverage"] == pytest.approx(0.90)
    assert complete_row["covers_full_invested_weight"] is False
    assert complete_row["has_pending_outcomes"] is False
    assert complete_row["has_incomplete_coverage"] is True
    assert complete_row["status"] == "incomplete_portfolio_coverage"


def test_pending_only_window_does_not_report_full_portfolio_result():
    prices, events, portfolio = make_demo_inputs()
    event = events[0]
    sessions = price_sessions(prices)
    event_idx = sessions.index(resolve_event_session(event.first_public_at))
    outcome_as_of = session_close(sessions[event_idx + 10])

    result = run_event_study(
        prices,
        [event],
        portfolio,
        CONFIG,
        knowledge_as_of=event.first_public_at + timedelta(hours=1),
        outcome_as_of=outcome_as_of,
    )

    row = next(row for row in result["portfolio_summary"] if row["window"] == "[0,20]")
    assert row["portfolio_car"] is None
    assert row["portfolio_car_basis"] == "no_complete_holdings"
    assert row["complete_weight"] == pytest.approx(0.0)
    assert row["pending_weight"] == pytest.approx(1.0)
    assert row["missing_weight"] == pytest.approx(0.0)
    assert row["invested_weight_coverage"] == pytest.approx(0.0)
    assert row["covers_full_invested_weight"] is False
    assert row["has_pending_outcomes"] is True
    assert row["has_incomplete_coverage"] is False
    assert row["status"] == "pending_outcome_window"


def test_future_event_session_is_pending_when_prices_end_before_it():
    prices, events, portfolio = make_demo_inputs()
    event = events[0]
    all_sessions = price_sessions(prices)
    event_session = resolve_event_session(event.first_public_at)
    event_idx = all_sessions.index(event_session)
    announcement_day = all_sessions[event_idx - 1]
    truncated = prices.loc[
        pd.to_datetime(prices["date"]).dt.date <= announcement_day
    ].copy()
    outcome_as_of = datetime(
        event_session.year,
        event_session.month,
        event_session.day,
        11,
        0,
        tzinfo=NY,
    )

    result = run_event_study(
        truncated,
        [event],
        portfolio,
        CONFIG,
        knowledge_as_of=event.first_public_at + timedelta(hours=1),
        outcome_as_of=outcome_as_of,
    )

    assert result["time_semantics"]["pending_event_windows"] == 3
    assert all(
        row["status"] == "pending_outcome_window" for row in result["event_results"]
    )
    assert all(row["car"] is None for row in result["event_results"])
    assert all(
        row["has_pending_outcomes"] is True for row in result["portfolio_summary"]
    )

