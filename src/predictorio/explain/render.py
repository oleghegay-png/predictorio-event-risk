"""Deterministic rendering: every sentence is a Python template filled with registry values.

Provider output never reaches the final text. A provider only influences the *order* of the
facts. Every registry fact is rendered exactly once and every engine limitation is always
included, verbatim, so a provider can neither omit a fact nor a limitation.
"""

from __future__ import annotations

from typing import Any

from .facts import Fact
from .schema import ReportExplanation

RENDERER_VERSION = "explain-render-v3"

METRIC_LABELS = {
    "mean_car": "mean CAR",
    "median_car": "median CAR",
    "share_positive": "share of events with a positive CAR",
    "naive_t_stat": "naive t-statistic (descriptive only; the engine does not treat it as a significance test)",
    "n_events": "number of events",
    "n_pending_events": "number of pending events",
    "n_unsupported_events": "number of events with unsupported timing",
    "n_incomplete_data_events": "number of events with incomplete market data",
    "n_issuers": "number of issuers",
    "portfolio_car": "portfolio CAR",
}


def fmt(value: float | int) -> str:
    if isinstance(value, int):
        return str(value)
    return f"{round(value, 4) + 0.0:.4f}"  # "+ 0.0" turns -0.0 into 0.0


def render_fact(fact: Fact) -> str:
    if fact.scope == "portfolio":
        subject = f"Portfolio, event {fact.entity}, window {fact.window}"
    else:
        subject = f"{fact.entity}, window {fact.window}"
    label = METRIC_LABELS[fact.metric]
    if fact.value is None:
        return f"{subject}: {label} is not reported (the report has no value)."
    return f"{subject}: {label} is {fmt(fact.value)}."


_PROVENANCE = {
    "all_events_synthetic_fixture": (
        "All events are synthetic fixtures, so these figures illustrate the pipeline and are not market evidence."
    ),
    "some_events_synthetic_fixture": "Some events are synthetic fixtures; treat those figures as illustrative only.",
}


def render_explanation(payload: dict[str, Any], ordered_facts: list[Fact]) -> ReportExplanation:
    """Render the explanation. `ordered_facts` must already be a verified full permutation."""

    sem = payload["time_semantics"]
    tickers = payload["ticker_summary"]
    portfolio = payload["portfolio_summary"]
    n_tickers = len({r["ticker"] for r in tickers})
    n_windows = len({r["window"] for r in tickers})
    provenance = _PROVENANCE.get(payload["data_provenance"], "The figures describe the supplied sample only.")

    summary = (
        f"This is an exploratory, retrospective pooled event study (analysis mode: "
        f"{sem.get('analysis_mode', 'unknown')}) covering {sem.get('events_included', 'n/a')} of "
        f"{sem.get('events_in_input', 'n/a')} events, with knowledge_as_of {sem.get('knowledge_as_of', 'n/a')} "
        f"and outcome_as_of {sem.get('outcome_as_of', 'n/a')}. {provenance} The report gives cumulative "
        f"abnormal returns (CARs) for {n_tickers} tickers over {n_windows} event windows and "
        f"{len(portfolio)} event/window portfolio rows; {sem.get('pending_event_window_pairs', 0)} "
        f"event/window pairs are still pending. All {len(ordered_facts)} reported figures are listed below, "
        f"each exactly once, written by Python from fixed templates. An automated component may only have "
        f"chosen their order."
    )

    limitations = list(payload["limitations"]) or [
        "The report lists no limitations; the analysis is still exploratory only."
    ]
    if tickers:
        verdict = (
            f"Every verdict in this report ({len(tickers)} ticker-level verdict rows) is inconclusive and the "
            "analysis is exploratory. The figures describe this sample only; they do not establish causation, "
            "statistical significance or predictive value, and they are not trading advice."
        )
    else:
        verdict = (
            "Verdict data is unavailable: the report contains no ticker-level verdict rows, so this explanation "
            "makes no statement about verdicts. The analysis is exploratory; the figures describe this sample only "
            "and do not establish causation, statistical significance or predictive value, and they are not "
            "trading advice."
        )
    return ReportExplanation(
        headline="Exploratory event-study results (experimental explanation)",
        plain_language_summary=summary,
        observations=[render_fact(fact) for fact in ordered_facts],
        limitations_explained=limitations,
        verdict_statement=verdict,
    )
