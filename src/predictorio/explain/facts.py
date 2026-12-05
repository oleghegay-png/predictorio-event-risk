"""Canonical fact registry and exact-permutation check for provider orderings.

The registry is built from the allowlisted payload that Python extracted from the deterministic
engine report (``build_payload``); values are copied unchanged. Each fact has an unambiguous
reference: scope, entity, event window, metric and exact value. The registry is authoritative:
every fact in it is shown in the final explanation exactly once.

A provider never supplies facts, values or claims. It may only propose the *order* in which the
fact IDs are presented. Python accepts that order only if it is an exact permutation of the
registry (nothing missing, nothing duplicated, nothing unknown); otherwise the canonical order
is used and the fallback is recorded.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

from .errors import ExplainError
from .schema import MAX_FACTS

VERIFIER_VERSION = "explain-verifier-v3"

TICKER_NUMERIC_METRICS = ("mean_car", "median_car", "share_positive", "naive_t_stat")
TICKER_COUNT_METRICS = (
    "n_events",
    "n_pending_events",
    "n_unsupported_events",
    "n_incomplete_data_events",
    "n_issuers",
)
PORTFOLIO_METRICS = ("portfolio_car",)
ALL_METRICS = TICKER_NUMERIC_METRICS + TICKER_COUNT_METRICS + PORTFOLIO_METRICS
_METRIC_RANK = {metric: index for index, metric in enumerate(ALL_METRICS)}
_WINDOW = re.compile(r"^\[(-?\d+),(-?\d+)\]$")


@dataclass(frozen=True)
class Fact:
    scope: str  # "ticker" or "portfolio"
    entity: str  # ticker symbol, or event_id for the portfolio scope
    window: str
    metric: str
    value: float | int | None

    @property
    def fact_id(self) -> str:
        return f"{self.scope}|{self.entity}|{self.window}|{self.metric}"

    def reference(self) -> dict[str, str]:
        return {"scope": self.scope, "entity": self.entity, "window": self.window, "metric": self.metric}


def _window_key(window: str) -> tuple[int, int, int, str]:
    match = _WINDOW.match(window)
    if match is None:  # payload validation guarantees the format; keep the sort total anyway
        return (1, 0, 0, window)
    return (0, int(match.group(1)), int(match.group(2)), window)


def _canonical_key(fact: Fact) -> tuple[Any, ...]:
    return (
        0 if fact.scope == "ticker" else 1,
        fact.entity,
        _window_key(fact.window),
        _METRIC_RANK[fact.metric],
    )


class FactRegistry:
    def __init__(self, facts: Iterable[Fact]):
        self._by_id: dict[str, Fact] = {}
        for fact in facts:
            if fact.fact_id in self._by_id:
                raise ExplainError(f"ambiguous report: duplicate fact for {fact.fact_id}")
            self._by_id[fact.fact_id] = fact
        if len(self._by_id) > MAX_FACTS:
            raise ExplainError("report has too many facts to explain; refusing to truncate")

    def get(self, fact_id: str) -> Fact | None:
        return self._by_id.get(fact_id)

    def require(self, fact_id: str) -> Fact:
        return self._by_id[fact_id]

    def canonical_order(self) -> list[Fact]:
        """The deterministic fallback order: ticker, window, then a fixed metric order."""

        return sorted(self._by_id.values(), key=_canonical_key)

    def canonical_ids(self) -> list[str]:
        return [fact.fact_id for fact in self.canonical_order()]

    def __len__(self) -> int:
        return len(self._by_id)

    def __contains__(self, fact_id: object) -> bool:
        return fact_id in self._by_id


def build_registry(payload: dict[str, Any]) -> FactRegistry:
    """Registry of every eligible fact in the allowlisted payload (values copied unchanged)."""

    facts: list[Fact] = []
    for row in payload["ticker_summary"]:
        for metric in TICKER_NUMERIC_METRICS + TICKER_COUNT_METRICS:
            facts.append(Fact("ticker", row["ticker"], row["window"], metric, row[metric]))
    for row in payload["portfolio_summary"]:
        for metric in PORTFOLIO_METRICS:
            facts.append(Fact("portfolio", row["event_id"], row["window"], metric, row[metric]))
    return FactRegistry(facts)


def check_permutation(order: list[str], registry: FactRegistry) -> list[str]:
    """Violation codes (never provider text) unless `order` is an exact permutation of the registry."""

    counts = Counter(order)
    unknown = sum(1 for fact_id in counts if fact_id not in registry)
    duplicated = sum(count - 1 for count in counts.values() if count > 1)
    missing = sum(1 for fact_id in registry.canonical_ids() if fact_id not in counts)
    violations: list[str] = []
    if missing:
        violations.append(f"missing_ids: {missing}")
    if duplicated:
        violations.append(f"duplicate_ids: {duplicated}")
    if unknown:
        violations.append(f"unknown_ids: {unknown}")
    return violations


def coverage(registry: FactRegistry, rendered_ids: list[str]) -> dict[str, Any]:
    """Coverage computed by Python from what was actually rendered (never from provider claims)."""

    counts = Counter(rendered_ids)
    omitted = sum(1 for fact_id in registry.canonical_ids() if fact_id not in counts)
    duplicates = sum(count - 1 for count in counts.values() if count > 1)
    unknown = sum(1 for fact_id in counts if fact_id not in registry)
    complete = omitted == 0 and duplicates == 0 and unknown == 0 and len(rendered_ids) == len(registry)
    return {
        "total_eligible_facts": len(registry),
        "rendered_facts": len(rendered_ids),
        "omitted_facts": omitted,
        "duplicate_facts": duplicates,
        "unknown_facts": unknown,
        "coverage_status": "complete" if complete else "incomplete",
    }
