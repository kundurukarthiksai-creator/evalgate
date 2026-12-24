"""EvalGate comparison engine.

Compares two eval-results files (JSON objects mapping a metric name to a
numeric score) and decides whether the current run regressed against the
baseline past the allowed threshold.

Semantics, deliberately simple and stated in the README:

* Scores are assumed "higher is better" and expressed in points on whatever
  scale the suite uses (0-100 in the examples).
* A metric FAILS the gate when its drop (baseline - current) is strictly
  greater than its threshold. The default threshold is 2.0 points;
  per-metric thresholds override it.
* A metric present in the baseline but missing from the current results is
  a FAILURE: the suite stopped reporting something it used to measure.
* A metric present only in the current results is reported as NEW and never
  fails the gate.
* The gate fails when any metric fails. Otherwise it passes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_THRESHOLD = 2.0

STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_NEW = "new"
STATUS_MISSING = "missing"


@dataclass
class MetricResult:
    name: str
    baseline: float | None
    current: float | None
    delta: float | None  # current - baseline; None when either side is absent
    threshold: float
    status: str  # one of the STATUS_* constants


@dataclass
class Comparison:
    results: list[MetricResult] = field(default_factory=list)

    @property
    def failed(self) -> list[MetricResult]:
        return [r for r in self.results if r.status in (STATUS_FAIL, STATUS_MISSING)]

    @property
    def passed(self) -> bool:
        return not self.failed


def load_results(path: str | Path) -> dict[str, float]:
    """Load a results file: a JSON object of metric name -> numeric score."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object of metric -> score")
    out: dict[str, float] = {}
    for key, value in data.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError(f"{path}: metric {key!r} is not a number: {value!r}")
        out[str(key)] = float(value)
    return out


def parse_thresholds(raw: str | None, default: float = DEFAULT_THRESHOLD) -> dict[str, float]:
    """Parse the per-metric threshold input.

    Accepts either a JSON object (``{"accuracy": 5}``) or comma-separated
    ``name=value`` pairs (``accuracy=5,latency=1``). Empty input means no
    overrides. ``default`` is validated by the caller.
    """
    if raw is None or not str(raw).strip():
        return {}
    text = str(raw).strip()
    thresholds: dict[str, float] = {}
    if text.startswith("{"):
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("thresholds JSON must be an object of metric -> points")
        for key, value in data.items():
            thresholds[str(key)] = float(value)
    else:
        for pair in text.split(","):
            pair = pair.strip()
            if not pair:
                continue
            name, sep, value = pair.partition("=")
            if not sep:
                raise ValueError(f"bad threshold pair {pair!r}; expected name=value")
            thresholds[name.strip()] = float(value)
    for name, value in thresholds.items():
        if value < 0:
            raise ValueError(f"threshold for {name!r} must be >= 0, got {value}")
    return thresholds


def compare(
    baseline: dict[str, float],
    current: dict[str, float],
    default_threshold: float = DEFAULT_THRESHOLD,
    thresholds: dict[str, float] | None = None,
) -> Comparison:
    """Compare current results against baseline and return the verdict."""
    if default_threshold < 0:
        raise ValueError(f"default threshold must be >= 0, got {default_threshold}")
    overrides = thresholds or {}
    comparison = Comparison()
    for name in sorted(set(baseline) | set(current)):
        threshold = float(overrides.get(name, default_threshold))
        base = baseline.get(name)
        cur = current.get(name)
        if base is None:
            comparison.results.append(
                MetricResult(name, None, cur, None, threshold, STATUS_NEW)
            )
        elif cur is None:
            comparison.results.append(
                MetricResult(name, base, None, None, threshold, STATUS_MISSING)
            )
        else:
            delta = cur - base
            status = STATUS_FAIL if -delta > threshold else STATUS_PASS
            comparison.results.append(
                MetricResult(name, base, cur, delta, threshold, status)
            )
    return comparison


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _fmt_delta(value: float | None) -> str:
    return "-" if value is None else f"{value:+.2f}"


_LABEL = {
    STATUS_PASS: "pass",
    STATUS_FAIL: "FAIL",
    STATUS_NEW: "new",
    STATUS_MISSING: "MISSING",
}


def render_markdown(comparison: Comparison, default_threshold: float = DEFAULT_THRESHOLD) -> str:
    """Render the before/after table used as the PR comment body."""
    verdict = "PASS" if comparison.passed else "FAIL"
    lines = [
        "## EvalGate report",
        "",
        "| Metric | Baseline | Current | Delta | Threshold | Result |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in comparison.results:
        lines.append(
            f"| {r.name} | {_fmt(r.baseline)} | {_fmt(r.current)} | "
            f"{_fmt_delta(r.delta)} | {r.threshold:.2f} | {_LABEL[r.status]} |"
        )
    lines.append("")
    if comparison.passed:
        lines.append(
            f"**Gate: {verdict}.** No metric dropped more than its threshold "
            f"(default {default_threshold:.2f} points)."
        )
    else:
        names = ", ".join(r.name for r in comparison.failed)
        lines.append(
            f"**Gate: {verdict}.** Regressions past threshold: {names}."
        )
    lines.append("")
    lines.append("_Generated by EvalGate._")
    return "\n".join(lines) + "\n"
