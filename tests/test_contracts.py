from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from predictorio.contracts import Claim, EventRecord, PortfolioPosition, validate_portfolio


def make_event(**overrides) -> EventRecord:
    base = {
        "event_id": "e1",
        "event_type": "technology_workforce_reduction",
        "subject_ticker": "META",
        "affected_tickers": ["META"],
        "benchmark_ticker": "XLK",
        "first_public_at": datetime(2024, 1, 2, 16, 30, tzinfo=timezone.utc),
        "source_published_at": datetime(2024, 1, 2, 16, 30, tzinfo=timezone.utc),
        "source_url": "https://www.reuters.com/technology/verified-report",
        "source_title": "Verified report",
        "source_quote": "The company confirmed the workforce reduction.",
        "source_id": "reuters:verified",
        "source_kind": "news",
    }
    base.update(overrides)
    return EventRecord(**base)


def test_fact_requires_source_and_quote():
    with pytest.raises(ValidationError):
        Claim(claim_id="c1", text="A company announced layoffs", tag="fact")


def test_causal_claim_cannot_be_fact():
    with pytest.raises(ValidationError):
        Claim(
            claim_id="c1",
            text="The company cut jobs to fund AI",
            tag="fact",
            source_url="https://example.com/filing",
            source_published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            source_quote="We announced a workforce reduction.",
            is_causal=True,
        )


def test_inference_requires_dependencies():
    with pytest.raises(ValidationError):
        Claim(claim_id="c1", text="Savings funded AI", tag="inference")


def test_portfolio_weights_cannot_exceed_one():
    with pytest.raises(ValueError):
        validate_portfolio([
            PortfolioPosition(ticker="META", weight=0.7),
            PortfolioPosition(ticker="MSFT", weight=0.4),
        ])


def test_source_published_after_first_public_is_rejected():
    with pytest.raises(ValidationError, match="published after"):
        make_event(
            first_public_at=datetime(2024, 1, 2, 16, 30, tzinfo=timezone.utc),
            source_published_at=datetime(2024, 1, 2, 17, 30, tzinfo=timezone.utc),
        )


def test_placeholder_source_requires_synthetic_fixture():
    with pytest.raises(ValidationError, match="placeholder source evidence"):
        make_event(
            source_kind="sec_filing",
            source_url="https://www.sec.gov/Archives/edgar/data/example",
            source_quote="Replace this with an exact short quote from the source",
        )


def test_synthetic_fixture_allows_placeholder_source():
    event = make_event(
        source_kind="synthetic_fixture",
        source_url="fixture://e1",
        source_title="Synthetic fixture",
        source_quote="Replace this with an exact short quote from the source",
    )
    assert event.source_kind == "synthetic_fixture"
