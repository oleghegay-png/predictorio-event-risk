"""python -m predictorio.explain --report reports/demo_event_study.json [--provider mock|gemini]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .errors import ExplainError
from .service import PROVIDERS, explain_report_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m predictorio.explain",
        description="EXPERIMENTAL: explain an existing deterministic report. The report is never modified.",
    )
    parser.add_argument("--report", required=True, help="engine report JSON to explain (read-only)")
    parser.add_argument("--provider", choices=PROVIDERS, default="mock")
    parser.add_argument("--output", help="explanation JSON path (default: <report>.explanation.json)")
    args = parser.parse_args(argv)
    try:
        artifact, path = explain_report_file(
            Path(args.report), args.provider, output_path=Path(args.output) if args.output else None
        )
    except ExplainError as exc:
        print(f"Explanation failed: {exc}", file=sys.stderr)
        return 3
    print_summary(artifact, path)
    return 0


def print_summary(artifact: dict, path: Path) -> None:
    expl = artifact["explanation"]
    provider = artifact["provider"]
    print(f"Wrote {path}")
    print(f"EXPERIMENTAL AI explanation (provider={provider['name']}); not advice, not a forecast.")
    print(expl["headline"])
    print(expl["verdict_statement"])
    cover = artifact["coverage"]
    print(
        f"Coverage: {cover['rendered_facts']}/{cover['total_eligible_facts']} facts "
        f"(omitted {cover['omitted_facts']}, duplicates {cover['duplicate_facts']}; {cover['coverage_status']}); "
        f"ordering: {artifact['ordering']['source']}"
    )


if __name__ == "__main__":
    raise SystemExit(main())
