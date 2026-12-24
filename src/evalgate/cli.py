"""EvalGate command line: compare results, run evals, post the report.

Usage:
    evalgate compare BASELINE.json CURRENT.json [--threshold 2.0]
                     [--thresholds '{"metric": 5}'] [--out comment.md]
                     [--cost-threshold 0.05] [--latency-threshold 100]
                     [--gate-cost-latency]
                     [--eval-command "python run_evals.py"]
                     [--eval-timeout 1800]
    evalgate post-comment --report comment.md [--repo owner/name]
                          [--pr 123] [--token TOKEN]

Exit codes for `compare`: 0 when the gate passes, 1 when it fails, and 2
when the run is INCONCLUSIVE (the eval command timed out or failed, or the
results files were missing or invalid). Inconclusive is deliberately a
different code from fail: a broken eval run is not a regression.

`post-comment` creates or updates the single EvalGate comment on a pull
request. Outside a pull request context it is a graceful no-op (exit 0).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .compare import (
    DEFAULT_COST_THRESHOLD_USD,
    DEFAULT_LATENCY_THRESHOLD_MS,
    DEFAULT_THRESHOLD,
    parse_thresholds,
    render_markdown,
)
from .github_comment import CommentError, post_comment
from .runner import (
    DEFAULT_EVAL_TIMEOUT,
    STATUS_INCONCLUSIVE,
    evaluate,
    render_inconclusive_markdown,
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
        "--cost-threshold",
        type=float,
        default=DEFAULT_COST_THRESHOLD_USD,
        help=(
            "allowed cost increase in USD, per metric and for the totals, "
            f"before a warning is reported (default {DEFAULT_COST_THRESHOLD_USD})"
        ),
    )
    cmp_parser.add_argument(
        "--latency-threshold",
        type=float,
        default=DEFAULT_LATENCY_THRESHOLD_MS,
        help=(
            "allowed latency increase in ms, per metric and for the totals, "
            f"before a warning is reported (default {DEFAULT_LATENCY_THRESHOLD_MS})"
        ),
    )
    cmp_parser.add_argument(
        "--cost-thresholds",
        default="",
        help='per-metric cost overrides (USD): JSON object or name=value pairs',
    )
    cmp_parser.add_argument(
        "--latency-thresholds",
        default="",
        help='per-metric latency overrides (ms): JSON object or name=value pairs',
    )
    cmp_parser.add_argument(
        "--gate-cost-latency",
        action="store_true",
        help=(
            "make cost/latency regressions past their thresholds fail the "
            "gate (default: they are warnings only)"
        ),
    )
    cmp_parser.add_argument(
        "--out",
        default="",
        help="also write the markdown report to this file",
    )
    cmp_parser.add_argument(
        "--eval-command",
        default="",
        help="shell command to run first; it must produce the current results file",
    )
    cmp_parser.add_argument(
        "--eval-timeout",
        type=int,
        default=DEFAULT_EVAL_TIMEOUT,
        help=f"seconds before the eval command is killed (default {DEFAULT_EVAL_TIMEOUT})",
    )

    post_parser = sub.add_parser(
        "post-comment", help="create or update the EvalGate PR comment"
    )
    post_parser.add_argument("--report", required=True, help="markdown report file")
    post_parser.add_argument("--repo", default="", help="owner/name (default: from the Actions environment)")
    post_parser.add_argument("--pr", type=int, default=0, help="pull request number (default: from the Actions environment)")
    post_parser.add_argument("--token", default="", help="GitHub token (default: GITHUB_TOKEN env)")

    args = parser.parse_args(argv)

    if args.command == "compare":
        thresholds = parse_thresholds(args.thresholds)
        outcome = evaluate(
            args.baseline,
            args.current,
            eval_command=args.eval_command or None,
            eval_timeout=args.eval_timeout,
            default_threshold=args.threshold,
            thresholds=thresholds,
            cost_threshold=args.cost_threshold,
            latency_threshold=args.latency_threshold,
            cost_thresholds=parse_thresholds(args.cost_thresholds),
            latency_thresholds=parse_thresholds(args.latency_thresholds),
            gate_cost_latency=args.gate_cost_latency,
        )
        if outcome.status == STATUS_INCONCLUSIVE:
            report = render_inconclusive_markdown(outcome.reason)
            code = 2
        else:
            report = render_markdown(outcome.comparison, default_threshold=args.threshold)
            code = 0 if outcome.comparison.passed else 1
        print(report, end="")
        if args.out:
            Path(args.out).write_text(report, encoding="utf-8")
        return code

    if args.command == "post-comment":
        try:
            action, detail = post_comment(
                args.report,
                token=args.token or None,
                repo=args.repo or None,
                number=args.pr or None,
            )
        except CommentError as exc:
            print(f"evalgate: could not post the PR comment: {exc}", file=sys.stderr)
            return 1
        print(f"evalgate: comment {action}: {detail}")
        return 0

    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
