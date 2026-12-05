"""Exchange-session mapping with explicit timezone handling."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

import exchange_calendars as xcals
import pandas as pd
from exchange_calendars.errors import DateOutOfBounds, RequestedSessionOutOfBounds

_CALENDAR_BOUNDS_ERRORS = (DateOutOfBounds, RequestedSessionOutOfBounds)


class CalendarHorizonError(ValueError):
    """A requested session lies outside the installed exchange-calendar horizon."""


@dataclass(frozen=True)
class EventTiming:
    """Classification of an announcement timestamp for daily-return event studies."""

    status: str
    eligible: bool
    session: date
    reason: str


def calendar_session_bounds(calendar_name: str = "XNYS") -> tuple[date, date]:
    """Return the first and last sessions covered by the installed calendar."""
    calendar = xcals.get_calendar(calendar_name)
    return calendar.first_session.date(), calendar.last_session.date()


def session_at_offset(
    session: date,
    offset: int,
    calendar_name: str = "XNYS",
) -> date:
    """Return the session ``offset`` trading sessions from ``session``.

    Raises :class:`CalendarHorizonError` instead of leaking a calendar-library
    exception when the requested session lies outside the installed horizon.
    """
    calendar = xcals.get_calendar(calendar_name)
    try:
        return calendar.session_offset(pd.Timestamp(session), offset).date()
    except _CALENDAR_BOUNDS_ERRORS as exc:
        first, last = calendar.first_session.date(), calendar.last_session.date()
        raise CalendarHorizonError(
            f"session {session.isoformat()} offset {offset:+d} is outside the installed "
            f"{calendar_name} calendar horizon ({first.isoformat()}..{last.isoformat()})"
        ) from exc


def _session_close(
    calendar: xcals.ExchangeCalendar,
    session: date,
    calendar_name: str,
) -> datetime:
    timestamp = pd.Timestamp(session)
    if not calendar.is_session(timestamp):
        raise ValueError(f"{session.isoformat()} is not a {calendar_name} trading session")
    return calendar.session_close(timestamp).to_pydatetime()


def session_close(session: date, calendar_name: str = "XNYS") -> datetime:
    """Return the timezone-aware close timestamp for an exchange session."""
    calendar = xcals.get_calendar(calendar_name)
    return _session_close(calendar, session, calendar_name)


def session_close_map(
    sessions: Iterable[date],
    calendar_name: str = "XNYS",
) -> dict[date, datetime]:
    """Return close timestamps for many sessions using one calendar instance."""
    calendar = xcals.get_calendar(calendar_name)
    return {session: _session_close(calendar, session, calendar_name) for session in sessions}


def price_sessions_available_as_of(
    prices: pd.DataFrame,
    as_of: datetime,
    calendar_name: str = "XNYS",
) -> set[date]:
    """Return price sessions whose exchange close is at or before ``as_of``.

    An intraday ``as_of`` excludes the same day's close. A timestamp at or after
    the session close includes it. Non-session price dates are rejected.
    """
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    calendar = xcals.get_calendar(calendar_name)
    parsed_dates = pd.to_datetime(prices["date"], errors="raise").dt.date
    return {
        session
        for session in set(parsed_dates)
        if _session_close(calendar, session, calendar_name) <= as_of
    }


def filter_prices_as_of(
    prices: pd.DataFrame,
    as_of: datetime,
    calendar_name: str = "XNYS",
) -> pd.DataFrame:
    """Filter price rows to sessions whose close is available at ``as_of``."""
    available = price_sessions_available_as_of(prices, as_of, calendar_name)
    parsed_dates = pd.to_datetime(prices["date"], errors="raise").dt.date
    return prices.loc[parsed_dates.isin(available)].copy()


def classify_event_timing(
    first_public_at: datetime,
    calendar_name: str = "XNYS",
) -> EventTiming:
    """Classify an announcement timestamp for a daily close-to-close event study.

    The MVP supports only after-close or non-trading-day announcements. Those
    timestamps map to the next tradable session, so the first event-window
    close-to-close return starts from a price that already reflects the
    announcement. Pre-market and intraday announcements are explicitly marked
    ineligible because daily data cannot separate post-announcement movement
    from earlier same-session movement.

    A timestamp exactly at the regular session close (including an early close)
    is treated conservatively as after-close and maps to the next session.
    """
    if first_public_at.tzinfo is None:
        raise ValueError("first_public_at must be timezone-aware")
    calendar = xcals.get_calendar(calendar_name)
    local = pd.Timestamp(first_public_at).tz_convert(calendar.tz)
    day = local.date()
    first_session = calendar.first_session.date()
    last_session = calendar.last_session.date()

    if day < first_session or day > last_session:
        return EventTiming(
            status="calendar_horizon_unavailable",
            eligible=False,
            session=first_session if day < first_session else last_session,
            reason=(
                "announcement date is outside the installed XNYS calendar horizon "
                f"({first_session.isoformat()}..{last_session.isoformat()}); the next "
                "eligible session cannot be resolved"
            ),
        )

    if not calendar.is_session(pd.Timestamp(day)):
        try:
            session = calendar.date_to_session(pd.Timestamp(day), direction="next").date()
        except _CALENDAR_BOUNDS_ERRORS:
            return EventTiming(
                status="calendar_horizon_unavailable",
                eligible=False,
                session=last_session,
                reason=(
                    "announcement falls after the last available XNYS session; the next "
                    "eligible session is beyond the installed calendar horizon"
                ),
            )
        return EventTiming(
            status="non_trading_day",
            eligible=True,
            session=session,
            reason=(
                "announcement falls on a non-trading day; the event window starts at "
                "the next XNYS session"
            ),
        )

    session_open = calendar.session_open(pd.Timestamp(day))
    session_close = calendar.session_close(pd.Timestamp(day))
    if local >= session_close:
        try:
            session = calendar.next_session(pd.Timestamp(day)).date()
        except _CALENDAR_BOUNDS_ERRORS:
            return EventTiming(
                status="calendar_horizon_unavailable",
                eligible=False,
                session=last_session,
                reason=(
                    "announcement is at or after the close of the last available XNYS "
                    "session; the next eligible session is beyond the installed calendar horizon"
                ),
            )
        return EventTiming(
            status="after_session_close",
            eligible=True,
            session=session,
            reason=(
                "announcement is at or after the regular-session close; the event window "
                "starts at the next XNYS session"
            ),
        )
    if local < session_open:
        return EventTiming(
            status="pre_market",
            eligible=False,
            session=day,
            reason=(
                "pre-market announcements are unsupported with daily close-to-close returns; "
                "use an after-close or non-trading-day timestamp"
            ),
        )
    return EventTiming(
        status="during_regular_session",
        eligible=False,
        session=day,
        reason=(
            "intraday announcements are unsupported with daily close-to-close returns; "
            "use an after-close or non-trading-day timestamp"
        ),
    )


def resolve_event_session(first_public_at: datetime, calendar_name: str = "XNYS") -> date:
    """Map first-public timestamp to the first tradable session at/after it.

    This is a thin wrapper over :func:`classify_event_timing`. Ineligible
    intraday timestamps still return their current session so callers can
    report the timing status, but they must not be used to construct a clean
    daily event window.
    """
    return classify_event_timing(first_public_at, calendar_name).session


def trading_sessions(
    start: date,
    end: date,
    calendar_name: str = "XNYS",
) -> list[date]:
    """Return the XNYS session sequence in ``[start, end]``."""
    calendar = xcals.get_calendar(calendar_name)
    return [
        timestamp.date()
        for timestamp in calendar.sessions_in_range(pd.Timestamp(start), pd.Timestamp(end))
    ]
