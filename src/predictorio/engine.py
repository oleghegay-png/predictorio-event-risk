"""Pure deterministic event-study calculations; no LLM, network or storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from .calendar import (
    CalendarHorizonError,
    EventTiming,
    classify_event_timing,
    price_sessions_available_as_of,
    session_at_offset,
    session_close_map,
)
from .contracts import EventRecord, PortfolioPosition, validate_portfolio
from .pit import events_available_as_of, validate_cutoffs


@dataclass(frozen=True)
class EventStudyConfig:
    estimation_start: int = -250
    estimation_end: int = -30
    min_estimation_observations: int = 180
    windows: tuple[tuple[int, int], ...] = ((-5, 5), (0, 20), (0, 60))

    def __post_init__(self) -> None:
        if self.estimation_start >= self.estimation_end:
            raise ValueError("estimation_start must be before estimation_end")
        if not self.windows:
            raise ValueError("at least one event window is required")
        seen_windows: set[tuple[int, int]] = set()
        for start, end in self.windows:
            if start > end:
                raise ValueError("event window start must be <= end")
            if (start, end) in seen_windows:
                raise ValueError("duplicate event windows are not allowed")
            seen_windows.add((start, end))
        if self.estimation_end >= min(start for start, _ in self.windows):
            raise ValueError("estimation window must end before event windows begin")
        if self.min_estimation_observations < 30:
            raise ValueError("min_estimation_observations must be at least 30")


def validate_prices(prices: pd.DataFrame) -> pd.DataFrame:
    required = {"date", "ticker", "adj_close"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"prices missing columns: {sorted(missing)}")
    if prices.empty:
        raise ValueError("prices contain no rows")
    frame = prices.loc[:, ["date", "ticker", "adj_close"]].copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="raise").dt.date
    frame["ticker"] = frame["ticker"].astype(str).str.strip().str.upper()
    frame["adj_close"] = pd.to_numeric(frame["adj_close"], errors="raise")
    if frame[["date", "ticker", "adj_close"]].isna().any().any():
        raise ValueError("prices contain null values")
    if not np.all(np.isfinite(frame["adj_close"].to_numpy(dtype=float))):
        raise ValueError("adj_close must be finite; NaN and +/-infinity are not allowed")
    if (frame["adj_close"] <= 0).any():
        raise ValueError("adj_close must be strictly positive")
    duplicates = frame.duplicated(["date", "ticker"], keep=False)
    if duplicates.any():
        sample = frame.loc[duplicates, ["date", "ticker"]].head(5).to_dict("records")
        raise ValueError(f"duplicate date/ticker rows: {sample}")
    return frame.sort_values(["date", "ticker"]).reset_index(drop=True)


def _fit_market_model(
    asset_returns: np.ndarray,
    market_returns: np.ndarray,
) -> tuple[float, float]:
    if len(market_returns) < 2:
        raise ValueError("market model needs at least two estimation observations")
    if not np.all(np.isfinite(asset_returns)) or not np.all(np.isfinite(market_returns)):
        raise ValueError("market model estimation data contain non-finite values")
    if float(np.std(asset_returns, ddof=1)) <= 1e-12:
        raise ValueError(
            "affected-asset estimation returns are flat; the market model is degenerate "
            "and cannot be used"
        )
    if float(np.std(market_returns, ddof=1)) <= 1e-12:
        raise ValueError(
            "benchmark estimation returns are flat; market model is unidentified and cannot be used"
        )
    design = np.column_stack([np.ones(len(market_returns)), market_returns])
    if np.linalg.matrix_rank(design) < 2:
        raise ValueError(
            "benchmark estimation design is rank-deficient; market model is unidentified and cannot be used"
        )
    coefficients, *_ = np.linalg.lstsq(design, asset_returns, rcond=None)
    alpha, beta = float(coefficients[0]), float(coefficients[1])
    if not np.isfinite(alpha) or not np.isfinite(beta):
        raise ValueError("market model coefficients are non-finite; refusing to use the fit")
    return alpha, beta


def _cum_return(values: np.ndarray) -> float:
    if not np.all(np.isfinite(values)):
        raise ValueError("cumulative return input contains non-finite values")
    with np.errstate(over="ignore", invalid="ignore"):
        total = float(np.prod(1.0 + values) - 1.0)
    if not np.isfinite(total):
        raise ValueError("cumulative return is non-finite; refusing to report an infinite CAR input")
    return total


def _return_available(returns: pd.DataFrame, session: date, ticker: str, benchmark: str) -> bool:
    if session not in returns.index:
        return False
    if ticker not in returns.columns or benchmark not in returns.columns:
        return False
    return bool(
        pd.notna(returns.at[session, ticker]) and pd.notna(returns.at[session, benchmark])
    )


def _records_without_nan(frame: pd.DataFrame) -> list[dict]:
    """Convert pandas NaN placeholders to JSON nulls and reject infinities."""
    records = frame.to_dict(orient="records")
    for record in records:
        for key, value in record.items():
            if isinstance(value, (float, np.floating)):
                if np.isnan(value):
                    record[key] = None
                elif np.isinf(value):
                    raise ValueError(
                        f"refusing to serialize non-finite value for {key}; "
                        "derived financial values must be finite"
                    )
    return records


def _event_window_rows(
    *,
    event: EventRecord,
    ticker: str,
    benchmark_ticker: str,
    timing: EventTiming,
    session_axis: list[date],
    returns: pd.DataFrame,
    session_closes: dict[date, datetime],
    price_dates: set[date],
    config: EventStudyConfig,
    knowledge_as_of: datetime | None,
    outcome_as_of: datetime | None,
) -> list[dict]:
    event_idx: int | None = None
    alpha: float | None = None
    beta: float | None = None
    estimation_observations = 0
    estimation_expected = 0
    estimation_complete = False

    if timing.eligible:
        if timing.session not in session_axis:
            raise ValueError(
                f"event {event.event_id}: session {timing.session.isoformat()} is outside "
                f"the supplied price calendar"
            )
        event_idx = session_axis.index(timing.session)
        est_start = event_idx + config.estimation_start
        est_end = event_idx + config.estimation_end
        if est_start < 0:
            raise ValueError(
                f"event {event.event_id}: insufficient pre-event history for estimation window"
            )
        est_dates = session_axis[est_start : est_end + 1]
        estimation_expected = len(est_dates)
        if len(est_dates) != config.estimation_end - config.estimation_start + 1:
            raise ValueError(
                f"event {event.event_id}: price calendar does not extend through the estimation window"
            )
        if knowledge_as_of is not None:
            late_sessions = [day for day in est_dates if session_closes[day] > knowledge_as_of]
            if late_sessions:
                raise ValueError(
                    f"event {event.event_id}/{ticker}: estimation window is not fully available "
                    f"by knowledge_as_of"
                )
        missing_sessions = [day for day in est_dates if day not in price_dates]
        if missing_sessions:
            sample = ", ".join(day.isoformat() for day in missing_sessions[:3])
            raise ValueError(
                f"event {event.event_id}/{ticker}: missing price session(s) in estimation window "
                f"({sample}); incomplete windows are not silently imputed"
            )
        if ticker not in returns.columns or benchmark_ticker not in returns.columns:
            raise ValueError(f"missing price series for {ticker} or benchmark {benchmark_ticker}")
        estimation = returns.loc[est_dates, [ticker, benchmark_ticker]].dropna()
        estimation_observations = len(estimation)
        if estimation_observations != estimation_expected:
            missing_count = estimation_expected - estimation_observations
            raise ValueError(
                f"event {event.event_id}/{ticker}: {missing_count} missing asset/benchmark returns "
                f"inside estimation window; incomplete windows are not silently imputed"
            )
        if estimation_observations < config.min_estimation_observations:
            raise ValueError(
                f"event {event.event_id}/{ticker}: only {estimation_observations} valid estimation "
                f"observations; need {config.min_estimation_observations}"
            )
        alpha, beta = _fit_market_model(
            estimation[ticker].to_numpy(dtype=float),
            estimation[benchmark_ticker].to_numpy(dtype=float),
        )
        estimation_complete = True

    rows: list[dict] = []
    for start, end in config.windows:
        required_sessions = end - start + 1
        window_end_session: date | None = None
        if event_idx is not None:
            lo, hi = event_idx + start, event_idx + end
            if lo < 0:
                raise ValueError(
                    f"event {event.event_id}: insufficient prices for window [{start}, {end}]"
                )
            if hi >= len(session_axis):
                raise ValueError(
                    f"event {event.event_id}: price calendar does not extend through window "
                    f"[{start}, {end}]"
                )
            window_sessions = session_axis[lo : hi + 1]
            window_end_session = window_sessions[-1]

        base = {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "subject_ticker": event.subject_ticker,
            "ticker": ticker,
            "benchmark_ticker": benchmark_ticker,
            "event_session": timing.session.isoformat() if event_idx is not None else None,
            "event_timing_status": timing.status,
            "event_timing_eligible": timing.eligible,
            "event_timing_reason": timing.reason,
            "first_public_at": event.first_public_at.isoformat(),
            "source_published_at": event.source_published_at.isoformat(),
            "source_id": event.source_id,
            "source_url": event.source_url,
            "source_title": event.source_title,
            "source_quote": event.source_quote,
            "source_kind": event.source_kind,
            "window": f"[{start},{end}]",
            "window_start": start,
            "window_end": end,
            "window_end_session": (
                window_end_session.isoformat() if window_end_session is not None else None
            ),
            "required_sessions": int(required_sessions),
            "alpha_daily": alpha,
            "beta": beta,
            "estimation_observations": int(estimation_observations),
            "estimation_expected_observations": int(estimation_expected),
            "estimation_window_complete": bool(estimation_complete),
        }

        if not timing.eligible:
            rows.append(
                {
                    **base,
                    "window_complete": False,
                    "observed_sessions": 0,
                    "status": "unsupported_event_timing",
                    "missing_sessions": [],
                    "actual_return": None,
                    "benchmark_return": None,
                    "car": None,
                    "positive_car": None,
                }
            )
            continue

        window_elapsed = (
            outcome_as_of is None or session_closes[window_end_session] <= outcome_as_of
        )
        if not window_elapsed:
            observed_sessions = sum(
                1
                for day in window_sessions
                if (outcome_as_of is None or session_closes[day] <= outcome_as_of)
                and _return_available(returns, day, ticker, benchmark_ticker)
            )
            rows.append(
                {
                    **base,
                    "window_complete": False,
                    "observed_sessions": int(observed_sessions),
                    "status": "pending_outcome_window",
                    "missing_sessions": [],
                    "actual_return": None,
                    "benchmark_return": None,
                    "car": None,
                    "positive_car": None,
                }
            )
            continue

        missing_window_sessions = [
            day
            for day in window_sessions
            if not _return_available(returns, day, ticker, benchmark_ticker)
        ]
        if missing_window_sessions:
            rows.append(
                {
                    **base,
                    "window_complete": False,
                    "observed_sessions": int(required_sessions - len(missing_window_sessions)),
                    "status": "incomplete_market_data",
                    "missing_sessions": [day.isoformat() for day in missing_window_sessions],
                    "actual_return": None,
                    "benchmark_return": None,
                    "car": None,
                    "positive_car": None,
                }
            )
            continue

        observed = returns.loc[window_sessions, [ticker, benchmark_ticker]]
        actual = observed[ticker].to_numpy(dtype=float)
        market = observed[benchmark_ticker].to_numpy(dtype=float)
        if not np.all(np.isfinite(actual)) or not np.all(np.isfinite(market)):
            raise ValueError(
                f"event {event.event_id}/{ticker}: event-window returns are non-finite"
            )
        expected = alpha + beta * market
        abnormal = actual - expected
        if not np.all(np.isfinite(expected)) or not np.all(np.isfinite(abnormal)):
            raise ValueError(
                f"event {event.event_id}/{ticker}: abnormal returns are non-finite"
            )
        car = float(abnormal.sum())
        if not np.isfinite(car):
            raise ValueError(
                f"event {event.event_id}/{ticker}: CAR is non-finite; refusing to mark the window complete"
            )
        rows.append(
            {
                **base,
                "window_complete": True,
                "observed_sessions": int(required_sessions),
                "status": "complete",
                "missing_sessions": [],
                "actual_return": _cum_return(actual),
                "benchmark_return": _cum_return(market),
                "car": car,
                "positive_car": bool(car > 0),
            }
        )
    return rows


def summarize_event_results(event_results: pd.DataFrame) -> pd.DataFrame:
    """Descriptive CAAR summaries over complete windows. These are not verdicts."""
    columns = [
        "ticker",
        "window",
        "n_events",
        "n_pending_events",
        "n_unsupported_events",
        "n_incomplete_data_events",
        "n_issuers",
        "mean_car",
        "median_car",
        "share_positive",
        "naive_t_stat",
        "car_basis",
        "summary_status",
        "verdict",
        "verdict_reason",
    ]
    if event_results.empty:
        return pd.DataFrame(columns=columns)
    out: list[dict] = []
    for (ticker, window), group in event_results.groupby(["ticker", "window"], sort=True):
        complete = group.loc[group["status"] == "complete"]
        pending = group.loc[group["status"] == "pending_outcome_window"]
        unsupported = group.loc[group["status"] == "unsupported_event_timing"]
        incomplete = group.loc[group["status"] == "incomplete_market_data"]
        values = complete["car"].dropna().to_numpy(dtype=float)
        n = len(values)
        if n > 0 and not np.all(np.isfinite(values)):
            raise ValueError("complete event results contain a non-finite CAR")
        if n > 0:
            mean_car = float(values.mean())
            median_car = float(np.median(values))
            share_positive = float((values > 0).mean())
            sd = float(values.std(ddof=1)) if n > 1 else float("nan")
            naive_t = float(mean_car / (sd / np.sqrt(n))) if n > 1 and sd > 0 else None
            issuers = int(complete["subject_ticker"].nunique())
        else:
            mean_car = None
            median_car = None
            share_positive = None
            naive_t = None
            issuers = 0

        present = []
        if n > 0:
            present.append("complete")
        if len(pending) > 0:
            present.append("pending")
        if len(unsupported) > 0:
            present.append("unsupported_timing")
        if len(incomplete) > 0:
            present.append("incomplete_data")

        if not present:
            summary_status = "no_event_rows"
        elif present == ["complete"]:
            summary_status = "complete_windows"
        elif present == ["pending"]:
            summary_status = "pending_only"
        elif present == ["unsupported_timing"]:
            summary_status = "unsupported_timing_only"
        elif present == ["incomplete_data"]:
            summary_status = "incomplete_data_only"
        else:
            summary_status = "mixed_" + "_".join(present)
        out.append(
            {
                "ticker": ticker,
                "window": window,
                "n_events": n,
                "n_pending_events": int(len(pending)),
                "n_unsupported_events": int(len(unsupported)),
                "n_incomplete_data_events": int(len(incomplete)),
                "n_issuers": issuers,
                "mean_car": mean_car,
                "median_car": median_car,
                "share_positive": share_positive,
                "naive_t_stat": naive_t,
                "car_basis": "complete_windows_only",
                "summary_status": summary_status,
                "verdict": "inconclusive",
                "verdict_reason": (
                    "Exploratory only: this MVP does not yet implement dependence-aware inference, "
                    "clustered/bootstrap confidence intervals or a pre-registered decision threshold. "
                    "Statistics cover complete windows only; pending, unsupported-timing and "
                    "incomplete-data rows are excluded and counted separately."
                ),
            }
        )
    return pd.DataFrame(out, columns=columns)


def summarize_portfolio(
    event_results: pd.DataFrame,
    positions: list[PortfolioPosition],
) -> pd.DataFrame:
    """Weighted portfolio CARs over complete windows with explicit weight bases."""
    columns = [
        "event_id",
        "window",
        "portfolio_car",
        "portfolio_car_basis",
        "complete_weight",
        "pending_weight",
        "missing_weight",
        "invested_weight",
        "cash_weight",
        "invested_weight_coverage",
        "covers_full_invested_weight",
        "has_pending_outcomes",
        "has_incomplete_coverage",
        "has_unsupported_timing",
        "has_incomplete_market_data",
        "status",
        "pending_tickers",
        "missing_tickers",
    ]
    validate_portfolio(positions)
    if event_results.empty:
        return pd.DataFrame(columns=columns)
    weights = {position.ticker: position.weight for position in positions}
    invested_weight = sum(weights.values())
    cash_weight = max(0.0, 1.0 - invested_weight)
    rows: list[dict] = []
    for (event_id, window), group in event_results.groupby(["event_id", "window"], sort=True):
        selected = group[group["ticker"].isin(weights)].copy()
        present_tickers = set(selected["ticker"])
        if selected.empty:
            rows.append(
                {
                    "event_id": event_id,
                    "window": window,
                    "portfolio_car": None,
                    "portfolio_car_basis": "no_complete_holdings",
                    "complete_weight": 0.0,
                    "pending_weight": 0.0,
                    "missing_weight": float(invested_weight),
                    "invested_weight": float(invested_weight),
                    "cash_weight": float(cash_weight),
                    "invested_weight_coverage": 0.0,
                    "covers_full_invested_weight": False,
                    "has_pending_outcomes": False,
                    "has_incomplete_coverage": bool(invested_weight > 0),
                    "has_unsupported_timing": False,
                    "has_incomplete_market_data": False,
                    "status": "no_portfolio_coverage",
                    "pending_tickers": [],
                    "missing_tickers": sorted(weights),
                }
            )
            continue

        complete = selected[selected["status"] == "complete"]
        pending = selected[selected["status"] == "pending_outcome_window"]
        unusable = selected[
            selected["status"].isin(["incomplete_market_data", "unsupported_event_timing"])
        ]
        unsupported_timing = selected[selected["status"] == "unsupported_event_timing"]
        incomplete_market_data = selected[selected["status"] == "incomplete_market_data"]
        complete_tickers = set(complete["ticker"])
        pending_tickers = set(pending["ticker"])
        unusable_tickers = set(unusable["ticker"])
        absent_tickers = set(weights) - present_tickers

        complete_weight = sum(weights[ticker] for ticker in complete_tickers)
        pending_weight = sum(weights[ticker] for ticker in pending_tickers)
        missing_weight = sum(weights[ticker] for ticker in unusable_tickers | absent_tickers)
        coverage_ratio = complete_weight / invested_weight if invested_weight else 0.0

        if complete.empty:
            portfolio_car = None
            portfolio_car_basis = "no_complete_holdings"
        else:
            complete_cars = complete["car"].to_numpy(dtype=float)
            if not np.all(np.isfinite(complete_cars)):
                raise ValueError(
                    "portfolio aggregation received a non-finite complete-window CAR"
                )
            portfolio_car = float(
                sum(weights[row.ticker] * row.car for row in complete.itertuples(index=False))
            )
            portfolio_car_basis = (
                "full_holdings"
                if abs(complete_weight - invested_weight) <= 1e-12
                else "complete_holdings_only"
            )

        has_pending = pending_weight > 1e-12
        has_incomplete_coverage = missing_weight > 1e-12
        covers_full_invested_weight = abs(complete_weight - invested_weight) <= 1e-12

        if complete.empty and has_pending and has_incomplete_coverage:
            status = "pending_and_incomplete_coverage"
        elif complete.empty and has_pending:
            status = "pending_outcome_window"
        elif complete.empty and has_incomplete_coverage:
            status = "incomplete_portfolio_coverage"
        elif complete.empty:
            status = "no_portfolio_coverage"
        elif has_pending and has_incomplete_coverage:
            status = "partial_pending_and_incomplete_coverage"
        elif has_pending:
            status = "partial_pending_outcome_windows"
        elif has_incomplete_coverage:
            status = "incomplete_portfolio_coverage"
        else:
            status = "ok"

        rows.append(
            {
                "event_id": event_id,
                "window": window,
                "portfolio_car": portfolio_car,
                "portfolio_car_basis": portfolio_car_basis,
                "complete_weight": float(complete_weight),
                "pending_weight": float(pending_weight),
                "missing_weight": float(missing_weight),
                "invested_weight": float(invested_weight),
                "cash_weight": float(cash_weight),
                "invested_weight_coverage": float(coverage_ratio),
                "covers_full_invested_weight": bool(covers_full_invested_weight),
                "has_pending_outcomes": bool(has_pending),
                "has_incomplete_coverage": bool(has_incomplete_coverage),
                "has_unsupported_timing": bool(len(unsupported_timing) > 0),
                "has_incomplete_market_data": bool(len(incomplete_market_data) > 0),
                "status": status,
                "pending_tickers": sorted(pending_tickers),
                "missing_tickers": sorted(unusable_tickers | absent_tickers),
            }
        )
    return pd.DataFrame(rows, columns=columns)


def run_event_study(
    prices: pd.DataFrame,
    events: Iterable[EventRecord],
    portfolio: list[PortfolioPosition],
    config: EventStudyConfig | None = None,
    *,
    knowledge_as_of: datetime | None = None,
    outcome_as_of: datetime | None = None,
) -> dict:
    """Run a retrospective pooled event study over source-backed events.

    ``knowledge_as_of`` is a run-level dataset cutoff for event evidence and
    signal construction. It is not a per-event decision timestamp: the current
    MVP pools all selected events and does not implement historical analogue
    selection. ``outcome_as_of`` is the latest exchange session close allowed
    for realized outcomes. If a cutoff is omitted, the corresponding supplied
    data are used without a time filter (full-sample research mode).
    """
    config = config or EventStudyConfig()
    validate_cutoffs(knowledge_as_of, outcome_as_of)
    clean_prices = validate_prices(prices)
    validate_portfolio(portfolio)
    if not portfolio:
        raise ValueError("portfolio is required")

    calendar = xcals.get_calendar("XNYS")
    calendar_first = calendar.first_session.date()
    calendar_last = calendar.last_session.date()
    price_dates_sorted = sorted(clean_prices["date"].unique())
    for day in price_dates_sorted:
        if day < calendar_first or day > calendar_last:
            raise ValueError(
                f"price date {day.isoformat()} is outside the installed XNYS calendar "
                f"horizon ({calendar_first.isoformat()}..{calendar_last.isoformat()})"
            )
        if not calendar.is_session(pd.Timestamp(day)):
            raise ValueError(f"price date {day.isoformat()} is not an XNYS session")
    min_price_date = price_dates_sorted[0]
    max_price_date = price_dates_sorted[-1]
    price_dates = set(price_dates_sorted)

    event_list = list(events)
    event_ids = [event.event_id for event in event_list]
    if len(event_ids) != len(set(event_ids)):
        raise ValueError("event_id values must be unique")
    events_in_input = len(event_list)
    if knowledge_as_of is not None:
        event_list = events_available_as_of(event_list, knowledge_as_of)
        if not event_list:
            raise ValueError("no events are available by knowledge_as_of")
    events_excluded = events_in_input - len(event_list)

    timings: dict[str, EventTiming] = {}
    for event in event_list:
        if event.benchmark_ticker in event.affected_tickers:
            raise ValueError(
                f"event {event.event_id}: benchmark {event.benchmark_ticker} must not also be "
                f"an affected ticker"
            )
        timings[event.event_id] = classify_event_timing(event.first_public_at)

    affected_tickers = {ticker for event in event_list for ticker in event.affected_tickers}
    benchmark_tickers = {event.benchmark_ticker for event in event_list}
    cross_event_overlap = sorted(affected_tickers & benchmark_tickers)
    if cross_event_overlap:
        raise ValueError(
            "cross-event benchmark overlap is not allowed: benchmark ticker(s) "
            f"{cross_event_overlap} are also affected tickers in this run"
        )

    # Extend the session axis only through sessions that an eligible event window
    # actually needs. Session offsets are checked against the installed calendar
    # horizon instead of probing a fixed 400-day extension.
    required_sessions: list[date] = [
        timing.session for timing in timings.values() if timing.eligible
    ]
    for event in event_list:
        timing = timings[event.event_id]
        if not timing.eligible:
            continue
        for start, end in config.windows:
            try:
                session_at_offset(timing.session, start)
                window_end_session = session_at_offset(timing.session, end)
            except CalendarHorizonError as exc:
                raise CalendarHorizonError(
                    f"event {event.event_id}: event window [{start},{end}] cannot be "
                    f"generated on the installed XNYS calendar: {exc}"
                ) from exc
            required_sessions.append(window_end_session)
    analysis_end = max([max_price_date, *required_sessions])

    session_axis = [
        timestamp.date()
        for timestamp in calendar.sessions_in_range(
            pd.Timestamp(min_price_date), pd.Timestamp(analysis_end)
        )
    ]
    matrix = (
        clean_prices.pivot(index="date", columns="ticker", values="adj_close")
        .reindex(session_axis)
        .sort_index()
    )
    returns = matrix.pct_change(fill_method=None)
    return_values = returns.to_numpy(dtype=float)
    if np.isinf(return_values).any():
        row_index, column_index = np.argwhere(np.isinf(return_values))[0]
        raise ValueError(
            "derived price return is non-finite for "
            f"{returns.columns[column_index]} on {returns.index[row_index]}; "
            "refusing to continue with an infinite return"
        )
    session_closes = session_close_map(session_axis)

    signal_dates = (
        price_sessions_available_as_of(clean_prices, knowledge_as_of)
        if knowledge_as_of is not None
        else set(price_dates)
    )
    outcome_dates = (
        price_sessions_available_as_of(clean_prices, outcome_as_of)
        if outcome_as_of is not None
        else set(price_dates)
    )

    event_rows: list[dict] = []
    sessions: dict[str, str | None] = {}
    for event in event_list:
        timing = timings[event.event_id]
        sessions[event.event_id] = timing.session.isoformat() if timing.eligible else None
        for ticker in event.affected_tickers:
            event_rows.extend(
                _event_window_rows(
                    event=event,
                    ticker=ticker,
                    benchmark_ticker=event.benchmark_ticker,
                    timing=timing,
                    session_axis=session_axis,
                    returns=returns,
                    session_closes=session_closes,
                    price_dates=price_dates,
                    config=config,
                    knowledge_as_of=knowledge_as_of,
                    outcome_as_of=outcome_as_of,
                )
            )

    results = pd.DataFrame(event_rows)
    ticker_summary = summarize_event_results(results)
    portfolio_summary = summarize_portfolio(results, portfolio)

    if results.empty:
        pending_rows = results
        unsupported_rows = results
        incomplete_rows = results
    else:
        pending_rows = results.loc[results["status"] == "pending_outcome_window"]
        unsupported_rows = results.loc[results["status"] == "unsupported_event_timing"]
        incomplete_rows = results.loc[results["status"] == "incomplete_market_data"]
    pending_ticker_window_rows = int(len(pending_rows))
    pending_event_window_pairs = (
        int(pending_rows[["event_id", "window"]].drop_duplicates().shape[0])
        if not pending_rows.empty
        else 0
    )
    unsupported_event_timing_rows = int(len(unsupported_rows))
    incomplete_market_data_rows = int(len(incomplete_rows))

    timing_counts: dict[str, int] = {}
    for timing in timings.values():
        timing_counts[timing.status] = timing_counts.get(timing.status, 0) + 1

    session_index = {day: index for index, day in enumerate(session_axis)}
    required_elapsed_missing: set[date] = set()
    required_future_pending: set[date] = set()
    for event in event_list:
        timing = timings[event.event_id]
        if not timing.eligible or timing.session not in session_index:
            continue
        event_index = session_index[timing.session]
        for start, end in config.windows:
            lo, hi = event_index + start, event_index + end
            if lo < 0 or hi >= len(session_axis):
                continue
            for day in session_axis[lo : hi + 1]:
                if outcome_as_of is not None and session_closes[day] > outcome_as_of:
                    required_future_pending.add(day)
                elif day not in price_dates:
                    required_elapsed_missing.add(day)

    missing_price_sessions = [
        day.isoformat()
        for day in sorted(
            {
                day
                for day in session_axis
                if min_price_date <= day <= max_price_date and day not in price_dates
            }
            | required_elapsed_missing
        )
    ]
    pending_price_sessions = [
        day.isoformat() for day in sorted(required_future_pending)
    ]
    expected_sessions_in_range = [
        day for day in session_axis if min_price_date <= day <= max_price_date
    ]

    quality = {
        "price_rows": int(len(clean_prices)),
        "tickers": sorted(clean_prices["ticker"].unique().tolist()),
        "date_start": min_price_date.isoformat(),
        "date_end": max_price_date.isoformat(),
        "price_sessions_present": int(len(price_dates)),
        "price_sessions_expected_within_input_range": int(len(expected_sessions_in_range)),
        "missing_price_sessions": missing_price_sessions,
        "missing_price_sessions_count": int(len(missing_price_sessions)),
        "pending_price_sessions": pending_price_sessions,
        "pending_price_sessions_count": int(len(pending_price_sessions)),
        "signal_price_date_start": min(signal_dates).isoformat() if signal_dates else None,
        "signal_price_date_end": max(signal_dates).isoformat() if signal_dates else None,
        "signal_price_sessions": int(len(signal_dates)),
        "outcome_price_date_start": min(outcome_dates).isoformat() if outcome_dates else None,
        "outcome_price_date_end": max(outcome_dates).isoformat() if outcome_dates else None,
        "outcome_price_sessions": int(len(outcome_dates)),
        "duplicate_date_ticker_rows": 0,
        "nonpositive_prices": 0,
        "events": int(len(sessions)),
        "events_filtered_by_knowledge_as_of": int(events_excluded),
        "event_sessions": sessions,
        "event_timing_counts": timing_counts,
        "note": (
            "CSV input only; provider provenance and survivorship coverage must be audited separately."
        ),
    }
    return {
        "status": "exploratory_only",
        "config": {
            "estimation_window": [config.estimation_start, config.estimation_end],
            "min_estimation_observations": config.min_estimation_observations,
            "event_windows": [list(window) for window in config.windows],
            "execution": "descriptive event study; no trading simulation or order execution",
        },
        "time_semantics": {
            "analysis_mode": "retrospective_pooled_event_study",
            "knowledge_as_of": knowledge_as_of.isoformat() if knowledge_as_of is not None else None,
            "outcome_as_of": outcome_as_of.isoformat() if outcome_as_of is not None else None,
            "knowledge_as_of_scope": "run_level_dataset_cutoff",
            "per_event_decision_as_of": "not_implemented",
            "historical_analogue_selection": "not_implemented",
            "event_timing_policy": (
                "Only after-close and non-trading-day announcements are supported. They map to "
                "the next XNYS session, so the first event-window close-to-close return starts "
                "from a price that already reflects the announcement. Pre-market and intraday "
                "announcements are marked unsupported_event_timing."
            ),
            "event_timing_counts": timing_counts,
            "events_in_input": int(events_in_input),
            "events_included": int(len(event_list)),
            "events_excluded_after_knowledge_as_of": int(events_excluded),
            "pending_event_windows": int(pending_event_window_pairs),
            "pending_event_window_pairs": int(pending_event_window_pairs),
            "pending_ticker_window_rows": int(pending_ticker_window_rows),
            "unsupported_event_timing_rows": int(unsupported_event_timing_rows),
            "incomplete_market_data_rows": int(incomplete_market_data_rows),
            "policy": (
                "knowledge_as_of is a run-level dataset cutoff for event/source evidence and all "
                "signal inputs; no session after it is used for event selection, estimation, "
                "features or claims. outcome_as_of bounds realized outcome measurement by exchange "
                "session close; an intraday timestamp excludes that day's close. A window whose "
                "final session close is after outcome_as_of is marked pending_outcome_window and "
                "has no CAR. A window that has elapsed but is missing an entire required XNYS "
                "session or a ticker/benchmark return is marked incomplete_market_data and has no "
                "CAR."
            ),
        },
        "data_quality": quality,
        "event_results": _records_without_nan(results),
        "ticker_summary": _records_without_nan(ticker_summary),
        "portfolio_summary": _records_without_nan(portfolio_summary),
        "limitations": [
            "Results are retrospective pooled associations, not a historical decision simulation.",
            "The global knowledge_as_of is a run-level dataset cutoff. Per-event decision_as_of, "
            "point-in-time event universes and historical analogue selection are not implemented.",
            "All verdicts remain inconclusive until dependence-aware inference and sensitivity checks are implemented.",
            "Only after-close and non-trading-day announcements are supported with daily close-to-close returns.",
            "The MVP does not yet establish survivorship-safe universe coverage.",
            "Event discovery and source verification are manual inputs in this first slice.",
            "Each event carries one primary source. Later corroborating sources are not modelled and must not be backdated.",
            "Synthetic demo data are not market evidence.",
            "Pending and incomplete-data windows are excluded from summaries until their final session close is available and complete market data are present.",
            "Adjusted prices may embed later corporate-action revisions; the provider revision policy must be audited.",
        ],
    }
