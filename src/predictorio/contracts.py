"""Validated contracts shared by ingestion and deterministic research."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ClaimTag = Literal["fact", "user_assumption", "model_assumption", "inference"]

_PLACEHOLDER_EVIDENCE_MARKERS = (
    "replace this",
    "placeholder",
    "example.com",
    "example.org",
    "/example",
    "todo",
)

_SYNTHETIC_SOURCE_PREFIXES = (
    "fixture://",
    "fixture:",
    "synthetic://",
    "synthetic:",
    "synth://",
    "synth:",
    "urn:fixture:",
    "urn:synthetic:",
)


class Claim(BaseModel):
    """A thesis claim with explicit provenance and epistemic status."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    text: str = Field(min_length=1, max_length=1000)
    tag: ClaimTag
    source_url: str | None = None
    source_published_at: datetime | None = None
    source_quote: str | None = Field(default=None, max_length=500)
    depends_on: list[str] = Field(default_factory=list)
    rationale: str | None = None
    is_causal: bool = False

    @field_validator("source_published_at")
    @classmethod
    def source_datetime_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("source_published_at must include a timezone")
        return value

    @model_validator(mode="after")
    def enforce_claim_rules(self) -> "Claim":
        if self.tag == "fact":
            if not self.source_url or not self.source_published_at or not self.source_quote:
                raise ValueError("fact claims require source_url, source_published_at and source_quote")
            if self.is_causal:
                raise ValueError("causal claims cannot be tagged as fact")
        elif self.tag == "inference" and not self.depends_on:
            raise ValueError("inference claims require depends_on claim IDs")
        elif self.tag == "model_assumption" and not self.rationale:
            raise ValueError("model_assumption claims require a rationale")
        return self


class EventRecord(BaseModel):
    """A sourced event record. Session date is resolved from first-public time."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    event_type: str = Field(min_length=1, max_length=120)
    subject_ticker: str = Field(min_length=1, max_length=20)
    affected_tickers: list[str] = Field(min_length=1)
    benchmark_ticker: str = "XLK"
    first_public_at: datetime
    source_published_at: datetime
    source_url: str = Field(min_length=1)
    source_title: str = Field(min_length=1, max_length=300)
    source_quote: str = Field(min_length=1, max_length=500)
    source_id: str = Field(min_length=1)
    source_kind: Literal["sec_filing", "news", "company_release", "synthetic_fixture"]

    @field_validator("first_public_at", "source_published_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("event timestamps must include a timezone")
        return value

    @field_validator("subject_ticker", "benchmark_ticker")
    @classmethod
    def normalize_ticker(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("affected_tickers")
    @classmethod
    def normalize_affected_tickers(cls, values: list[str]) -> list[str]:
        cleaned = sorted({v.strip().upper() for v in values if v.strip()})
        if not cleaned:
            raise ValueError("affected_tickers cannot be empty")
        return cleaned

    @model_validator(mode="after")
    def validate_first_public_evidence(self) -> "EventRecord":
        if self.source_published_at > self.first_public_at:
            raise ValueError("source was published after the declared first-public event time")
        if self.subject_ticker not in self.affected_tickers:
            raise ValueError("subject_ticker must be included in affected_tickers")
        if self.source_kind != "synthetic_fixture":
            haystack = " ".join(
                [self.source_url, self.source_title, self.source_quote]
            ).lower()
            if any(marker in haystack for marker in _PLACEHOLDER_EVIDENCE_MARKERS):
                raise ValueError(
                    "placeholder source evidence is only allowed with source_kind='synthetic_fixture'"
                )
            identifiers = (self.source_url.strip().lower(), self.source_id.strip().lower())
            if any(
                identifier.startswith(prefix)
                for identifier in identifiers
                for prefix in _SYNTHETIC_SOURCE_PREFIXES
            ):
                raise ValueError(
                    "synthetic fixture source URLs and IDs are only allowed with "
                    "source_kind='synthetic_fixture'"
                )
        return self


class PortfolioPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    weight: float = Field(gt=0, le=1)

    @field_validator("ticker")
    @classmethod
    def normalize_ticker(cls, value: str) -> str:
        return value.strip().upper()


def validate_portfolio(positions: list[PortfolioPosition]) -> None:
    if not positions:
        raise ValueError("portfolio must contain at least one position")
    tickers = [p.ticker for p in positions]
    if len(tickers) != len(set(tickers)):
        raise ValueError("portfolio tickers must be unique")
    total = sum(p.weight for p in positions)
    if total > 1.0000001:
        raise ValueError(f"portfolio weights sum to {total:.6f}, greater than 1.0")
