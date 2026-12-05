import numpy as np
import pandas as pd
import pytest

from datetime import datetime
from zoneinfo import ZoneInfo

from predictorio.calendar import resolve_event_session
from predictorio.contracts import EventRecord, PortfolioPosition
from predictorio.demo import make_demo_inputs
from predictorio.engine import EventStudyConfig, run_event_study, validate_prices

NY = ZoneInfo("America/New_York")


def test_validate_prices_rejects_duplicates():
    frame = pd.DataFrame([
        {"date": "2024-01-02", "ticker": "META", "adj_close": 100},
        {"date": "2024-01-02", "ticker": "META", "adj_close": 101},
    ])
    with pytest.raises(ValueError, match="duplicate"):
        validate_prices(frame)


def test_demo_pipeline_returns_expected_contract_and_exploratory_status():
    prices, events, portfolio = make_demo_inputs()
    result = run_event_study(
        prices,
        events,
        portfolio,
        EventStudyConfig(min_estimation_observations=180),
    )
    assert result["status"] == "exploratory_only"
    assert len(result["event_results"]) == 3 * 3 * 3
    assert len(result["ticker_summary"]) == 3 * 3
    assert len(result["portfolio_summary"]) == 3 * 3
    assert all(row["verdict"] == "inconclusive" for row in result["ticker_summary"])
    assert all(row["complete_weight"] == pytest.approx(1.0) for row in result["portfolio_summary"])
    assert all(row["pending_weight"] == pytest.approx(0.0) for row in result["portfolio_summary"])
    assert all(row["missing_weight"] == pytest.approx(0.0) for row in result["portfolio_summary"])
    assert all(row["cash_weight"] == pytest.approx(0.0) for row in result["portfolio_summary"])
    assert all(
        row["invested_weight_coverage"] == pytest.approx(1.0)
        for row in result["portfolio_summary"]
    )
    assert all(
        row["portfolio_car_basis"] == "full_holdings" for row in result["portfolio_summary"]
    )
    assert result["time_semantics"]["analysis_mode"] == "retrospective_pooled_event_study"
    assert result["time_semantics"]["per_event_decision_as_of"] == "not_implemented"


def test_engine_recovers_planted_abnormal_return_direction():
    prices, events, portfolio = make_demo_inputs()
    result = run_event_study(
        prices,
        events,
        portfolio,
        EventStudyConfig(min_estimation_observations=180, windows=((0, 5),)),
    )
    assert all(row["car"] > 0 for row in result["event_results"])


def test_engine_rejects_missing_estimation_prices_instead_of_imputing():
    prices, events, portfolio = make_demo_inputs()
    event_session = resolve_event_session(events[0].first_public_at)
    all_sessions = sorted(pd.to_datetime(prices["date"]).dt.date.unique())
    event_idx = all_sessions.index(event_session)
    missing_session = all_sessions[event_idx - 100]
    damaged = prices.loc[
        ~(
            (pd.to_datetime(prices["date"]).dt.date == missing_session)
            & (prices["ticker"] == "META")
        )
    ].copy()
    with pytest.raises(ValueError, match="incomplete windows are not silently imputed"):
        run_event_study(
            damaged,
            events[:1],
            portfolio,
            EventStudyConfig(min_estimation_observations=180, windows=((0, 5),)),
        )


def test_engine_marks_window_incomplete_when_entire_session_is_missing():
    prices, events, portfolio = make_demo_inputs()
    event = events[0]
    original_sessions = sorted(pd.to_datetime(prices["date"]).dt.date.unique())
    event_session = resolve_event_session(event.first_public_at)
    event_idx = original_sessions.index(event_session)
    missing_session = original_sessions[event_idx + 10]
    expected_window_end = original_sessions[event_idx + 20]
    damaged = prices.loc[
        pd.to_datetime(prices["date"]).dt.date != missing_session
    ].copy()

    result = run_event_study(
        damaged,
        [event],
        portfolio,
        EventStudyConfig(
            min_estimation_observations=180,
            windows=((-5, 5), (0, 20), (0, 60)),
        ),
    )
    rows = {(row["window"], row["ticker"]): row for row in result["event_results"]}
    short = rows[("[-5,5]", "META")]
    medium = rows[("[0,20]", "META")]
    long = rows[("[0,60]", "META")]

    assert short["status"] == "complete"
    assert medium["status"] == "incomplete_market_data"
    assert medium["car"] is None
    assert missing_session.isoformat() in medium["missing_sessions"]
    assert medium["window_end_session"] == expected_window_end.isoformat()
    assert medium["required_sessions"] == 21
    assert long["status"] == "incomplete_market_data"
    assert missing_session.isoformat() in result["data_quality"]["missing_price_sessions"]


def test_engine_rejects_benchmark_that_is_an_affected_ticker():
    prices, events, portfolio = make_demo_inputs()
    bad_event = events[0].model_copy(update={"benchmark_ticker": "META"})
    with pytest.raises(ValueError, match="must not also be an affected ticker"):
        run_event_study(
            prices,
            [bad_event],
            portfolio,
            EventStudyConfig(min_estimation_observations=180),
        )


def test_engine_rejects_flat_benchmark_estimation_data():
    prices, events, portfolio = make_demo_inputs()
    flat_benchmark = prices.copy()
    flat_benchmark.loc[flat_benchmark["ticker"] == "XLK", "adj_close"] = 100.0
    with pytest.raises(ValueError, match="flat|rank-deficient|unidentified"):
        run_event_study(
            flat_benchmark,
            [events[0]],
            portfolio,
            EventStudyConfig(min_estimation_observations=180),
        )


def test_engine_marks_intraday_event_as_unsupported_timing():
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
    assert result["time_semantics"]["unsupported_event_timing_rows"] == 9
    assert all(
        row["status"] == "unsupported_event_timing" for row in result["event_results"]
    )
    assert all(row["car"] is None for row in result["event_results"])
    assert all(row["event_timing_eligible"] is False for row in result["event_results"])
    assert all(
        row["has_unsupported_timing"] is True for row in result["portfolio_summary"]
    )
