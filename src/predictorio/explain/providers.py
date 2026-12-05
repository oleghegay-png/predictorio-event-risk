"""Provider interface and the deterministic offline mock provider.

A provider returns only an ordered list of fact IDs (see ``schema.ModelOutput``): no prose, no
values, no claims. Python requires an exact permutation of the registry and renders everything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from .facts import build_registry


@dataclass(frozen=True)
class ProviderOutput:
    """Raw provider answer. `raw_text` must be a JSON document; Python validates it."""

    raw_text: str
    provider: str
    model: str | None
    prompt_version: str
    request_settings: dict[str, Any] = field(default_factory=dict)


class ExplanationProvider(Protocol):
    name: str
    model: str | None

    def generate(self, payload: dict[str, Any]) -> ProviderOutput: ...


MOCK_PROMPT_VERSION = "mock-order-v3"


class MockProvider:
    """Deterministic, offline provider: proposes the canonical fact order.

    No network, no clock, no randomness. It goes through the same permutation check as any
    other provider.
    """

    name = "mock"
    model = None

    def generate(self, payload: dict[str, Any]) -> ProviderOutput:
        order = build_registry(payload).canonical_ids()
        return ProviderOutput(
            raw_text=json.dumps({"fact_order": order}),
            provider=self.name,
            model=None,
            prompt_version=MOCK_PROMPT_VERSION,
        )
