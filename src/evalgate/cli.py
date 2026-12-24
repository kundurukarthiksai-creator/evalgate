"""EvalGate command line: run the comparison outside GitHub Actions.

Usage:
    evalgate compare BASELINE.json CURRENT.json [--threshold 2.0]
                     [--thresholds '{"metric": 5}'] [--out comment.md]

Exit code is 0 when the gate passes and 1 when it fails, so the CLI can be
used directly as a CI step in any system, not only GitHub Actions.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .compare import (
    DEFAULT_THRESHOLD,
    compare,
    load_results,
    parse_thresholds,
    render_markdown,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalgate", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    cmp_parser = sub.add_parser("compare", help="compare two results files")
    cmp_parser.add_argument("baseline", help="baseline results JSON file")
    cmp_parser.add_argument("current", help="current results JSON file")
    cmp_parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help=f"default allowed drop in points (default {DEFAULT_THRESHOLD})",
    )
    cmp_parser.add_argument(
        "--thresholds",
        default="",
        help='per-metric overrides: JSON object or name=value pairs, e.g. "accuracy=5"',
    )
    cmp_parser.add_argument(
        "--out",
        default="",
        help="also write the markdown report to this file",
    )

    args = parser.parse_args(argv)

    if args.command == "compare":
        baseline = load_results(args.baseline)
        current = load_results(args.current)
        thresholds = parse_thresholds(args.thresholds)
        comparison = compare(
            baseline, current,
            default_threshold=args.threshold,
            thresholds=thresholds,
        )
        report = render_markdown(comparison, default_threshold=args.threshold)
        print(report, end="")
        if args.out:
            Path(args.out).write_text(report, encoding="utf-8")
        return 0 if comparison.passed else 1

    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
