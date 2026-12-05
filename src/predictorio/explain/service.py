"""Orchestration: allowlist -> provider -> strict validation -> separate JSON artifact."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from collections import Counter
from dataclasses import dataclass
from typing import Any, Mapping

from pydantic import ValidationError

from .errors import ExplainConfigError, ExplainError
from .facts import (
    VERIFIER_VERSION,
    Fact,
    FactRegistry,
    build_registry,
    check_permutation,
    coverage,
)
from .payload import build_payload
from .providers import ExplanationProvider, MockProvider, ProviderOutput
from .render import RENDERER_VERSION, render_explanation, render_fact
from .schema import ModelOutput, ReportExplanation

ARTIFACT_TYPE = "predictorio.llm_report_explanation"
ARTIFACT_VERSION = 3
PROVIDERS = ("mock", "gemini")

DISCLAIMER = (
    "EXPERIMENTAL AI report-explanation layer. It is not the Research Agent, not event discovery, "
    "not independent source verification and not a validated forecasting system. It restates figures "
    "from the deterministic engine report, does not change them, and is not investment advice."
)
GENERATION_NOTE = (
    "A provider could only propose the order of fact IDs. Python accepted that order only if it was an "
    "exact permutation of the canonical fact registry built from the deterministic report (otherwise the "
    "canonical order was used and the fallback is recorded under 'ordering'), and rendered every sentence "
    "from fixed templates. Every eligible fact is shown exactly once. No provider-written text is in the "
    "explanation."
)
GEMINI_DATA_NOTE = (
    "Only the allowlisted aggregate fields recorded in payload_sent_to_provider were sent to Gemini, "
    "with store=False and automatic_continuation=False. These settings do not guarantee the absence "
    "of provider-side processing, retention or logging."
)


def make_provider(name: str, *, environ: Mapping[str, str] | None = None) -> ExplanationProvider:
    if name == "mock":
        return MockProvider()
    if name == "gemini":
        from .gemini import GeminiExplainer  # lazy: keeps the default path free of Gemini code

        return GeminiExplainer(environ=environ)
    raise ExplainConfigError(f"unknown provider {name!r}; expected one of {PROVIDERS}")


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class ResolvedExplanation:
    explanation: ReportExplanation
    ordered_facts: list[Fact]
    ordering: dict[str, Any]
    coverage: dict[str, Any]


def provider_payload(payload: dict[str, Any], registry: FactRegistry) -> dict[str, Any]:
    """What a provider receives: the allowlisted payload plus the canonical fact IDs to be ordered."""

    return {**payload, "fact_ids": registry.canonical_ids()}


def _proposed_order(output: ProviderOutput, registry: FactRegistry) -> tuple[list[str] | None, list[str]]:
    """The provider's proposed order, or (None, reason codes). Reasons never contain provider text."""

    try:
        data = json.loads(output.raw_text)
    except (TypeError, ValueError):
        return None, ["provider_output_not_json"]
    if not isinstance(data, dict):
        return None, ["provider_output_not_an_object"]
    try:
        model_output = ModelOutput.model_validate(data)
    except ValidationError as exc:
        kinds = Counter(error["type"] for error in exc.errors())
        return None, ["schema_invalid: " + ", ".join(f"{kind}={n}" for kind, n in sorted(kinds.items()))]
    violations = check_permutation(model_output.fact_order, registry)
    if violations:
        return None, violations
    return model_output.fact_order, []


def validate_output(
    output: ProviderOutput, payload: dict[str, Any], registry: FactRegistry | None = None
) -> ResolvedExplanation:
    """Resolve the final ordering and render. Never renders a partial report.

    A provider order is used only if it is an exact permutation of the registry. Anything else
    (not JSON, extra fields, missing/duplicate/unknown IDs) falls back to the canonical order,
    and the fallback and its reason codes are recorded.
    """

    registry = registry or build_registry(payload)
    if len(registry) == 0:
        raise ExplainError("report contains no facts to explain")
    proposed, reasons = _proposed_order(output, registry)
    if proposed is None:
        ordered_ids = registry.canonical_ids()
        source = "canonical_fallback"
    else:
        ordered_ids = proposed
        source = "provider"
    ordered_facts: list[Fact] = [registry.require(fact_id) for fact_id in ordered_ids]

    cover = coverage(registry, [fact.fact_id for fact in ordered_facts])
    if cover["coverage_status"] != "complete":  # internal invariant; never write a partial report
        raise ExplainError(f"internal error: explanation coverage is {cover}")
    ordering = {
        "source": source,
        "fallback_used": source == "canonical_fallback",
        "fallback_reasons": reasons,
        "provider_output_sha256": hashlib.sha256(output.raw_text.encode("utf-8")).hexdigest(),
    }
    return ResolvedExplanation(render_explanation(payload, ordered_facts), ordered_facts, ordering, cover)


def explain_report(
    report: dict[str, Any],
    provider: ExplanationProvider,
    *,
    report_sha256: str | None = None,
    report_path: str | None = None,
) -> dict[str, Any]:
    """Return the explanation artifact (a new dict). The report is never modified."""

    payload = build_payload(report)
    if any(row["verdict"] != "inconclusive" for row in payload["ticker_summary"]):
        raise ExplainError("report contains a non-inconclusive verdict; refusing to explain it")
    registry = build_registry(payload)
    if len(registry) == 0:
        raise ExplainError("report contains no facts to explain")
    sent = provider_payload(payload, registry)
    output = provider.generate(sent)
    resolved = validate_output(output, payload, registry)
    if report_sha256 is None:
        report_sha256 = hashlib.sha256(_canonical_json(report).encode("utf-8")).hexdigest()
    artifact: dict[str, Any] = {
        "artifact_type": ARTIFACT_TYPE,
        "artifact_version": ARTIFACT_VERSION,
        "experimental": True,
        "disclaimer": DISCLAIMER,
        "provider": {
            "name": output.provider,
            "model": output.model,
            "prompt_version": output.prompt_version,
        },
        "source_report": {"path": report_path, "sha256": report_sha256},
        "data_provenance": payload["data_provenance"],
        "payload_sha256": hashlib.sha256(_canonical_json(sent).encode("utf-8")).hexdigest(),
        "payload_sent_to_provider": sent,
        "generation_note": GENERATION_NOTE,
        "explanation": resolved.explanation.model_dump(),
        "rendered_facts": [
            {
                "position": position,
                "fact_id": fact.fact_id,
                "reference": fact.reference(),
                "report_value": fact.value,
                "text": render_fact(fact),
            }
            for position, fact in enumerate(resolved.ordered_facts, start=1)
        ],
        "ordering": resolved.ordering,
        "coverage": resolved.coverage,
        "validation": {
            "schema": "passed" if not resolved.ordering["fallback_used"] else "provider_output_rejected",
            "order_is_exact_permutation": not resolved.ordering["fallback_used"],
            "text_source": "python_templates",
            "verifier_version": VERIFIER_VERSION,
            "renderer_version": RENDERER_VERSION,
        },
    }
    if output.provider == "gemini":
        artifact["gemini_request_settings"] = output.request_settings
        artifact["data_handling_note"] = GEMINI_DATA_NOTE
    return artifact


def default_artifact_path(report_path: Path) -> Path:
    return report_path.with_name(report_path.stem + ".explanation.json")


def write_artifact(artifact: dict[str, Any], path: Path, *, engine_output: Path | None = None) -> Path:
    """Write the artifact to its own file; refuse to touch the engine result."""

    path = Path(path)
    if engine_output is not None and path.resolve() == Path(engine_output).resolve():
        raise ExplainError("refusing to write the explanation over the engine result file")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(artifact, indent=2, allow_nan=False, ensure_ascii=False), encoding="utf-8")
    return path


def explain_report_file(
    report_path: Path,
    provider_name: str,
    *,
    output_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, Any], Path]:
    """Explain an engine report that already exists on disk (read-only on that file)."""

    report_path = Path(report_path)
    raw = report_path.read_bytes()
    try:
        report = json.loads(raw)
    except ValueError as exc:
        raise ExplainError(f"{report_path} is not valid JSON") from exc
    provider = make_provider(provider_name, environ=environ)
    artifact = explain_report(
        report, provider, report_sha256=hashlib.sha256(raw).hexdigest(), report_path=str(report_path)
    )
    target = output_path or default_artifact_path(report_path)
    return artifact, write_artifact(artifact, target, engine_output=report_path)
