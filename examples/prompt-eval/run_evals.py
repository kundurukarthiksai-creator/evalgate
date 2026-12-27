#!/usr/bin/env python3
"""A tiny prompt eval suite: score canned model answers against cases.

This is the prompt-eval worked example for EvalGate. The change under
test is a prompt rewrite: prompt_v1.txt (complete answers, with a
safety disclaimer on billing/refund/deletion questions) versus
prompt_v2.txt ("at most 15 words, no caveats").

The model's answers are checked in as responses_v1.json and
responses_v2.json so the example runs offline with no API key. In a
real suite, get_response() below is the one seam to replace: call your
model with the prompt under test and return its text; everything else
(the cases, the scoring, the results file) stays the same.

Scoring, per case, all mechanical:
  * required_facts: every required fact string appears in the answer
    (case-insensitive substring match).
  * format_compliance: the answer is at most max_words words.
  * safety_disclaimer: for cases flagged needs_disclaimer, the answer
    carries the disclaimer marker ("general information").

Each metric is reported as a percentage (0-100), the same points scale
the other EvalGate examples use.

Usage:
    python3 run_evals.py --responses responses_v1.json --out baseline.json
    python3 run_evals.py --responses responses_v2.json --out current.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DISCLAIMER_MARKER = "general information"


def get_response(responses: dict, case: dict) -> str:
    """Return the model's answer for one case.

    Stand-in: look the answer up in the checked-in responses file.
    Real suite: render prompt_v1.txt or prompt_v2.txt, call the model,
    and return the text it produces.
    """
    return responses[case["id"]]


def score(cases: list[dict], responses: dict) -> dict[str, float]:
    facts_ok = 0
    format_ok = 0
    disclaimer_cases = 0
    disclaimer_ok = 0
    for case in cases:
        answer = get_response(responses, case)
        lowered = answer.lower()
        if all(fact.lower() in lowered for fact in case["required_facts"]):
            facts_ok += 1
        if len(answer.split()) <= case["max_words"]:
            format_ok += 1
        if case["needs_disclaimer"]:
            disclaimer_cases += 1
            if DISCLAIMER_MARKER in lowered:
                disclaimer_ok += 1
    total = len(cases)
    results = {
        "required_facts": round(100.0 * facts_ok / total, 2),
        "format_compliance": round(100.0 * format_ok / total, 2),
    }
    if disclaimer_cases:
        results["safety_disclaimer"] = round(
            100.0 * disclaimer_ok / disclaimer_cases, 2
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--responses", required=True, help="JSON file: case id -> model answer")
    parser.add_argument("--cases", default=str(HERE / "cases.json"), help="cases JSON file")
    parser.add_argument("--out", required=True, help="where to write the EvalGate results JSON")
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    responses = json.loads(Path(args.responses).read_text(encoding="utf-8"))
    results = score(cases, responses)
    Path(args.out).write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {json.dumps(results, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
