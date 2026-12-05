"""Command-line runner for sourced event and price CSV inputs."""

from __future__ import annotations

import argparse
import json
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
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command != "run":
        raise SystemExit("unknown command")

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


if __name__ == "__main__":
    main()
