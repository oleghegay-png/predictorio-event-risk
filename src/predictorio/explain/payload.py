"""Allowlisted, aggregate-only payload extracted from a deterministic engine report.

Only the fields named below ever leave the process. Anything else in the report
(source documents, quotes, URLs, per-event rows, prices, weights, holdings lists,
market-model coefficients) is ignored, even if it is present.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .errors import ExplainError

PAYLOAD_VERSION = "predictorio.explain_payload.v1"

MAX_TICKER_ROWS = 200
MAX_PORTFOLIO_ROWS = 500
MAX_LIMITATIONS = 20
MAX_TEXT = 2000  # text is preserved exactly or the report is refused; it is never truncated
SUPPORTED_REPORT_STATUSES = ("exploratory_only",)

_TOKEN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
_WINDOW = re.compile(r"^\[-?\d{1,4},-?\d{1,4}\]$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")

TIME_STR_FIELDS = (
    "analysis_mode",
    "knowledge_as_of",
    "outcome_as_of",
    "knowledge_as_of_scope",
    "per_event_decision_as_of",
    "historical_analogue_selection",
)
TIME_INT_FIELDS = (
    "events_in_input",
    "events_included",
    "events_excluded_after_knowledge_as_of",
    "pending_event_windows",
    "pending_event_window_pairs",
    "pending_ticker_window_rows",
    "unsupported_event_timing_rows",
    "incomplete_market_data_rows",
)
TICKER_INT_FIELDS = (
    "n_events",
    "n_pending_events",
    "n_unsupported_events",
    "n_incomplete_data_events",
    "n_issuers",
)
TICKER_FLOAT_FIELDS = ("mean_car", "median_car", "share_positive", "naive_t_stat")
TICKER_TOKEN_FIELDS = ("car_basis", "summary_status", "verdict")
PORTFOLIO_BOOL_FIELDS = (
    "covers_full_invested_weight",
    "has_pending_outcomes",
    "has_incomplete_coverage",
    "has_unsupported_timing",
    "has_incomplete_market_data",
)
PORTFOLIO_TOKEN_FIELDS = ("portfolio_car_basis", "status")


def _num(value: Any, field: str, *, integer: bool = False, nullable: bool = False) -> Any:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExplainError(f"report field {field!r} must be numeric")
    if integer:
        if int(value) != value:
            raise ExplainError(f"report field {field!r} must be an integer")
        return int(value)
    if not math.isfinite(value):
        raise ExplainError(f"report field {field!r} is not finite")
    return float(value)


def _token(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _TOKEN.match(value):
        raise ExplainError(f"report field {field!r} is not a plain status token")
    return value


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ExplainError(f"report field {field!r} must be text")
    if len(value) > MAX_TEXT:
        raise ExplainError(f"report field {field!r} is longer than {MAX_TEXT} characters; refusing to truncate it")
    return value


def _require(mapping: Any, key: str, kind: type) -> Any:
    if not isinstance(mapping, dict) or key not in mapping or not isinstance(mapping[key], kind):
        raise ExplainError(f"report is missing {key!r}; is this an engine report?")
    return mapping[key]


def build_payload(report: dict[str, Any]) -> dict[str, Any]:
    """Return the allowlisted aggregate payload. Raises ExplainError on malformed reports."""

    status = _token(_require(report, "status", str), "status")
    if status not in SUPPORTED_REPORT_STATUSES:
        raise ExplainError(
            f"unsupported report status {status!r}; this layer only explains reports with status "
            f"{', '.join(SUPPORTED_REPORT_STATUSES)}"
        )
    semantics = _require(report, "time_semantics", dict)
    ticker_rows = _require(report, "ticker_summary", list)
    portfolio_rows = _require(report, "portfolio_summary", list)
    limitations = _require(report, "limitations", list)
    if len(ticker_rows) > MAX_TICKER_ROWS or len(portfolio_rows) > MAX_PORTFOLIO_ROWS:
        raise ExplainError("report is too large to explain; refusing to truncate silently")

    time_semantics: dict[str, Any] = {}
    for field in TIME_STR_FIELDS:
        if field in semantics:
            time_semantics[field] = _text(semantics[field], field)
    for field in TIME_INT_FIELDS:
        if field in semantics:
            time_semantics[field] = _num(semantics[field], field, integer=True)
    counts = semantics.get("event_timing_counts", {})
    if not isinstance(counts, dict):
        raise ExplainError("event_timing_counts must be a mapping")
    time_semantics["event_timing_counts"] = {
        _token(k, "event_timing_counts key"): _num(v, "event_timing_counts value", integer=True)
        for k, v in sorted(counts.items())
    }

    tickers = []
    for row in ticker_rows:
        if not isinstance(row, dict):
            raise ExplainError("ticker_summary rows must be mappings")
        ticker = row.get("ticker")
        window = row.get("window")
        if not isinstance(ticker, str) or not _TICKER.match(ticker):
            raise ExplainError("ticker_summary contains an unexpected ticker format")
        if not isinstance(window, str) or not _WINDOW.match(window):
            raise ExplainError("ticker_summary contains an unexpected window format")
        item: dict[str, Any] = {"ticker": ticker, "window": window}
        for field in TICKER_INT_FIELDS:
            item[field] = _num(row.get(field), field, integer=True)
        for field in TICKER_FLOAT_FIELDS:
            item[field] = _num(row.get(field), field, nullable=True)
        for field in TICKER_TOKEN_FIELDS:
            item[field] = _token(row.get(field), field)
        item["verdict_reason"] = _text(row.get("verdict_reason", ""), "verdict_reason")
        tickers.append(item)

    portfolio = []
    for index, row in enumerate(portfolio_rows, start=1):
        if not isinstance(row, dict):
            raise ExplainError("portfolio_summary rows must be mappings")
        window = row.get("window")
        if not isinstance(window, str) or not _WINDOW.match(window):
            raise ExplainError("portfolio_summary contains an unexpected window format")
        event_id = row.get("event_id")
        item = {
            "event_id": event_id if isinstance(event_id, str) and _EVENT_ID.match(event_id) else f"event_{index}",
            "window": window,
            "portfolio_car": _num(row.get("portfolio_car"), "portfolio_car", nullable=True),
            "invested_weight_coverage": _num(
                row.get("invested_weight_coverage"), "invested_weight_coverage", nullable=True
            ),
        }
        for field in PORTFOLIO_BOOL_FIELDS:
            if not isinstance(row.get(field), bool):
                raise ExplainError(f"report field {field!r} must be boolean")
            item[field] = row[field]
        for field in PORTFOLIO_TOKEN_FIELDS:
            item[field] = _token(row.get(field), field)
        portfolio.append(item)

    if len(limitations) > MAX_LIMITATIONS:
        raise ExplainError("report has too many limitations to explain")
    clean_limitations = [_text(x, "limitations") for x in limitations]

    # Derived by Python only; the per-event rows themselves are never sent.
    kinds = [r.get("source_kind") for r in report.get("event_results", []) if isinstance(r, dict)]
    if kinds and all(k == "synthetic_fixture" for k in kinds):
        provenance = "all_events_synthetic_fixture"
    elif any(k == "synthetic_fixture" for k in kinds):
        provenance = "some_events_synthetic_fixture"
    else:
        provenance = "no_synthetic_fixture_markers"

    return {
        "payload_version": PAYLOAD_VERSION,
        "report_status": status,
        "data_provenance": provenance,
        "time_semantics": time_semantics,
        "ticker_summary": tickers,
        "portfolio_summary": portfolio,
        "limitations": clean_limitations,
    }
