"""Command-line runner for sourced event and price CSV inputs."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

from .contracts import validate_portfolio
from .engine import EventStudyConfig, run_event_study
from .loaders import read_events_csv, read_portfolio_csv, read_prices_csv
from .pit import events_available_as_of


def _aware(value: str) -> datetime:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        raise argparse.ArgumentTypeError("timestamps must include a timezone offset")
    return timestamp.to_pydatetime()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="predictorio", description="Deterministic event-risk research MVP")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run event study from verified CSV files")
    run.add_argument("--prices", required=True, help="CSV: date,ticker,adj_close")
    run.add_argument("--events", required=True, help="CSV with sourced event records; see data/events.example.csv")
    run.add_argument("--portfolio", required=True, help="CSV: ticker,weight")
    run.add_argument(
        "--knowledge-as-of",
        required=True,
        type=_aware,
        help="historical information cutoff; events, sources and signal inputs must exist by this timestamp",
    )
    run.add_argument(
        "--outcome-as-of",
        required=True,
        type=_aware,
        help="latest exchange session close allowed for realized outcomes; intraday excludes the same-day close",
    )
    run.add_argument("--output", default="reports/event-study.json")
    run.add_argument("--min-estimation-observations", type=int, default=180)
    run.add_argument(
        "--explain",
        action="store_true",
        help="EXPERIMENTAL: also write a separate AI report-explanation JSON (off by default)",
    )
    run.add_argument(
        "--llm-provider",
        choices=("mock", "gemini"),
        default=None,
        help="explanation provider, only with --explain (default: mock; gemini needs GEMINI_API_KEY and PREDICTORIO_GEMINI_MODEL)",
    )
    run.add_argument(
        "--explain-output",
        default=None,
        help="explanation JSON path, only with --explain (default: <output>.explanation.json)",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command != "run":
        raise SystemExit("unknown command")

    if not args.explain and (args.llm_provider is not None or args.explain_output is not None):
        parser.error("--llm-provider and --explain-output require --explain")

    prices = read_prices_csv(args.prices)
    all_events = read_events_csv(args.events)
    events = events_available_as_of(all_events, args.knowledge_as_of)
    if not events:
        raise SystemExit("No events pass the --knowledge-as-of information cutoff.")
    portfolio = read_portfolio_csv(args.portfolio)
    validate_portfolio(portfolio)

    result = run_event_study(
        prices,
        all_events,
        portfolio,
        EventStudyConfig(min_estimation_observations=args.min_estimation_observations),
        knowledge_as_of=args.knowledge_as_of,
        outcome_as_of=args.outcome_as_of,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    semantics = result["time_semantics"]
    print(f"Wrote {output}")
    print(f"Analysis mode:    {semantics['analysis_mode']}")
    print(f"Knowledge cutoff: {semantics['knowledge_as_of']}")
    print(f"Outcome cutoff:   {semantics['outcome_as_of']}")
    print(f"Events included:  {semantics['events_included']} / {semantics['events_in_input']}")
    print(
        f"Pending windows:  {semantics['pending_event_windows']} event/window pairs "
        f"({semantics['pending_ticker_window_rows']} ticker rows)"
    )
    if semantics["unsupported_event_timing_rows"]:
        print(f"Unsupported timing rows: {semantics['unsupported_event_timing_rows']}")
    if semantics["incomplete_market_data_rows"]:
        print(f"Incomplete data rows:    {semantics['incomplete_market_data_rows']}")
    print("Key limitations:")
    for limitation in result["limitations"]:
        print(f"  - {limitation}")
    print("Status: exploratory_only; verdicts remain inconclusive.")

    if args.explain:
        _explain(args, output)


def _explain(args: argparse.Namespace, output: Path) -> None:
    # Imported lazily so the default path never loads (or needs credentials for) the explanation layer.
    import hashlib

    from .explain import ExplainError, default_artifact_path, explain_report, make_provider, write_artifact
    from .explain.__main__ import print_summary

    provider_name = args.llm_provider or "mock"
    try:
        # Re-read the file just written so the explanation is bound to the exact engine bytes.
        raw = output.read_bytes()
        provider = make_provider(provider_name)
        artifact = explain_report(
            json.loads(raw),
            provider,
            report_sha256=hashlib.sha256(raw).hexdigest(),
            report_path=str(output),
        )
        target = Path(args.explain_output) if args.explain_output else default_artifact_path(output)
        written = write_artifact(artifact, target, engine_output=output)
    except ExplainError as exc:
        print(f"Explanation failed: {exc}", file=sys.stderr)
        print(f"The deterministic engine result was written and is unchanged: {output}", file=sys.stderr)
        raise SystemExit(3) from exc
    print_summary(artifact, written)


if __name__ == "__main__":
    main()
