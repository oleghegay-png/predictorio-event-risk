from datetime import datetime
from zoneinfo import ZoneInfo

from predictorio.calendar import classify_event_timing, resolve_event_session
from predictorio.contracts import EventRecord
from predictorio.pit import events_available_as_of

NY = ZoneInfo("America/New_York")


def make_event(event_id: str, first_public_at: datetime) -> EventRecord:
    return EventRecord(
        event_id=event_id,
        event_type="technology_workforce_reduction",
        subject_ticker="META",
        affected_tickers=["META"],
        benchmark_ticker="XLK",
        first_public_at=first_public_at,
        source_published_at=first_public_at,
        source_url=f"fixture://{event_id}",
        source_title="Fixture",
        source_quote="Synthetic test evidence",
        source_id=event_id,
        source_kind="synthetic_fixture",
    )


def test_after_close_announcement_maps_to_next_session():
    timestamp = datetime(2026, 12, 4, 16, 1, tzinfo=NY)
    assert resolve_event_session(timestamp).isoformat() == "2026-12-07"


def test_pre_market_announcement_maps_to_same_session():
    timestamp = datetime(2026, 12, 4, 8, 0, tzinfo=NY)
    assert resolve_event_session(timestamp).isoformat() == "2026-12-04"


def test_pre_market_event_is_marked_unsupported():
    timing = classify_event_timing(datetime(2026, 12, 4, 8, 25, tzinfo=NY))
    assert timing.status == "pre_market"
    assert timing.eligible is False


def test_intraday_events_are_marked_unsupported():
    for hour, minute in ((11, 0), (15, 0), (9, 30)):
        timing = classify_event_timing(datetime(2026, 12, 4, hour, minute, tzinfo=NY))
        assert timing.status == "during_regular_session"
        assert timing.eligible is False


def test_exactly_at_close_maps_conservatively_to_next_session():
    timing = classify_event_timing(datetime(2026, 12, 4, 16, 0, tzinfo=NY))
    assert timing.status == "after_session_close"
    assert timing.eligible is True
    assert timing.session.isoformat() == "2026-12-07"


def test_after_close_event_is_eligible_and_maps_to_next_session():
    timing = classify_event_timing(datetime(2026, 12, 4, 16, 30, tzinfo=NY))
    assert timing.status == "after_session_close"
    assert timing.eligible is True
    assert timing.session.isoformat() == "2026-12-07"


def test_weekend_event_is_eligible_and_maps_to_next_session():
    timing = classify_event_timing(datetime(2026, 12, 5, 12, 0, tzinfo=NY))
    assert timing.status == "non_trading_day"
    assert timing.eligible is True
    assert timing.session.isoformat() == "2026-12-07"


def test_holiday_event_is_eligible_and_maps_to_next_session():
    timing = classify_event_timing(datetime(2026, 12, 25, 12, 0, tzinfo=NY))
    assert timing.status == "non_trading_day"
    assert timing.eligible is True
    assert timing.session.isoformat() == "2026-12-28"


def test_early_close_boundary_is_respected():
    # 2026-11-27 is an XNYS early close at 13:00 ET.
    during = classify_event_timing(datetime(2026, 11, 27, 12, 0, tzinfo=NY))
    at_close = classify_event_timing(datetime(2026, 11, 27, 13, 0, tzinfo=NY))
    after = classify_event_timing(datetime(2026, 11, 27, 13, 1, tzinfo=NY))

    assert during.status == "during_regular_session"
    assert during.eligible is False
    assert at_close.status == "after_session_close"
    assert at_close.eligible is True
    assert at_close.session.isoformat() == "2026-11-30"
    assert after.status == "after_session_close"
    assert after.eligible is True
    assert after.session.isoformat() == "2026-11-30"


def test_pit_filter_excludes_future_events():
    old = make_event("old", datetime(2024, 1, 2, 10, tzinfo=NY))
    future = make_event("future", datetime(2024, 2, 2, 10, tzinfo=NY))
    result = events_available_as_of([old, future], datetime(2024, 1, 31, 23, tzinfo=NY))
    assert [event.event_id for event in result] == ["old"]
