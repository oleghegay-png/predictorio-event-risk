"""Point-in-time filters for event evidence."""

from __future__ import annotations

from datetime import datetime

from .contracts import EventRecord


def events_available_as_of(events: list[EventRecord], as_of: datetime) -> list[EventRecord]:
    """Return only events whose first-public timestamp and source existed by as_of."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    cutoff = as_of
    return [
        event
        for event in events
        if event.first_public_at <= cutoff and event.source_published_at <= cutoff
    ]


def validate_cutoffs(knowledge_as_of: datetime | None, outcome_as_of: datetime | None) -> None:
    """Validate the two independent time cutoffs used by the analysis."""
    for name, value in (("knowledge_as_of", knowledge_as_of), ("outcome_as_of", outcome_as_of)):
        if value is not None and value.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
