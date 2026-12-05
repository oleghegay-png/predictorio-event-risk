"""Structured contracts for the experimental explanation layer.

Two different shapes, deliberately kept apart:

* ``ModelOutput`` is all a provider (mock or Gemini) may return: an ordered list of fact IDs.
  It carries no prose, values or claims. Python requires it to be an exact permutation of the
  canonical fact registry; anything else is discarded and the canonical order is used.
* ``ReportExplanation`` is the final explanation. Every sentence in it is rendered by Python
  templates from registry values; no provider-written text is ever copied into it.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_FACTS = 5000  # >= the payload row caps (200 ticker rows x 9 metrics + 500 portfolio rows)
MAX_LIMITATION_CHARS = 2000

FactId = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class ModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_order: list[FactId] = Field(min_length=1, max_length=MAX_FACTS)


class ReportExplanation(BaseModel):
    """Final explanation. Built by Python templates only."""

    model_config = ConfigDict(extra="forbid")

    headline: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    plain_language_summary: Annotated[str, StringConstraints(min_length=1, max_length=4000)]
    observations: list[Annotated[str, StringConstraints(min_length=1, max_length=400)]] = Field(
        min_length=1, max_length=MAX_FACTS
    )
    limitations_explained: list[Annotated[str, StringConstraints(min_length=1, max_length=MAX_LIMITATION_CHARS)]] = Field(
        min_length=1, max_length=25
    )
    verdict_statement: Annotated[str, StringConstraints(min_length=1, max_length=800)]


# Hand-written, deliberately flat JSON-Schema subset sent to Gemini as the structured-output
# hint. It is only a hint: ModelOutput above is what Python enforces.
RESPONSE_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "fact_order": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_FACTS}
    },
    "required": ["fact_order"],
}
