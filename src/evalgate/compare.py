"""EvalGate comparison engine.

Compares two eval-results files and decides whether the current run
regressed against the baseline past the allowed thresholds.

Results file format
-------------------
A results file is a JSON object mapping a metric name to its score. A
score is either a plain number::

    {"accuracy": 91.5}

or an object carrying the score plus optional resource usage::

    {"accuracy": {"score": 91.5, "cost_usd": 0.42, "latency_ms": 1800}}

The file may also carry two reserved top-level keys, ``cost_usd`` and
``latency_ms``, holding the run's totals. Those keys are never treated
as metrics. Cost is in US dollars, latency in milliseconds. Every field
is optional except the score itself; a metric (or a whole file) with no
cost/latency data simply produces no cost/latency columns. Numbers are
never invented for missing data.

Score semantics, deliberately simple and stated in the README:

* Scores are assumed "higher is better" and expressed in points on
  whatever scale the suite uses (0-100 in the examples).
* A metric FAILS the gate when its drop (baseline - current) is strictly
  greater than its threshold. The default threshold is 2.0 points;
  per-metric thresholds override it.
* A metric present in the baseline but missing from the current results
  is a FAILURE: the suite stopped reporting something it used to
  measure.
* A metric present only in the current results is reported as NEW and
  never fails the gate.
* The gate fails when any metric fails. Otherwise it passes.

Cost/latency semantics:

* Cost and latency are "lower is better", the opposite of scores, so a
  regression is an *increase* past the resource threshold (defaults:
  $0.05 per metric and for the totals, 100 ms likewise; per-metric
  overrides work like score thresholds).
* A resource regression is a WARNING by default: it is printed in the
  report and never fails the gate. Only when the caller sets
  ``gate_cost_latency`` do resource regressions fail the gate like
  score regressions.
* A resource delta is judged only when both sides report that field.
  One-sided data is shown as "-" and judged as nothing: EvalGate does
  not guess.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_THRESHOLD = 2.0
DEFAULT_COST_THRESHOLD_USD = 0.05
DEFAULT_LATENCY_THRESHOLD_MS = 100.0

STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_NEW = "new"
STATUS_MISSING = "missing"

# Resource (cost/latency) judgement for one metric or for the totals.
R_OK = "ok"        # data on both sides, increase within threshold
R_WARN = "warn"    # increase past threshold, not gating
R_FAIL = "fail"    # increase past threshold, gating enabled
R_NA = "na"        # not judged: data missing on at least one side

RESERVED_TOTAL_KEYS = ("cost_usd", "latency_ms")
_METRIC_OBJECT_KEYS = ("score", "cost_usd", "latency_ms")


@dataclass
class MetricStats:
    """Optional resource usage attached to one metric or a whole run."""

    cost_usd: float | None = None
    latency_ms: float | None = None


@dataclass
class ResultsData:
    """A parsed results file: scores plus whatever resource data exists."""

    scores: dict[str, float] = field(default_factory=dict)
    per_metric: dict[str, MetricStats] = field(default_factory=dict)
    totals: MetricStats = field(default_factory=MetricStats)


@dataclass
class MetricResult:
    name: str
    baseline: float | None
    current: float | None
    delta: float | None  # current - baseline; None when either side is absent
    threshold: float
    status: str  # one of the STATUS_* constants
    cost_delta: float | None = None  # current - baseline, USD
    latency_delta: float | None = None  # current - baseline, ms
    cost_status: str = R_NA
    latency_status: str = R_NA


@dataclass
class Comparison:
    results: list[MetricResult] = field(default_factory=list)
    total_cost_delta: float | None = None
    total_latency_delta: float | None = None
    total_cost_status: str = R_NA
    total_latency_status: str = R_NA
    baseline_totals: MetricStats = field(default_factory=MetricStats)
    current_totals: MetricStats = field(default_factory=MetricStats)

    @property
    def failed(self) -> list[MetricResult]:
        return [
            r
            for r in self.results
            if r.status in (STATUS_FAIL, STATUS_MISSING)
            or R_FAIL in (r.cost_status, r.latency_status)
        ]

    @property
    def totals_failed(self) -> bool:
        return R_FAIL in (self.total_cost_status, self.total_latency_status)

    @property
    def passed(self) -> bool:
        return not self.failed and not self.totals_failed

    @property
    def has_cost_data(self) -> bool:
        return any(r.cost_delta is not None for r in self.results) or (
            self.total_cost_delta is not None
        )

    @property
    def has_latency_data(self) -> bool:
        return any(r.latency_delta is not None for r in self.results) or (
            self.total_latency_delta is not None
        )

    @property
    def warnings(self) -> list[str]:
        """Human-readable resource warnings (regressions not gating)."""
        out: list[str] = []
        for r in self.results:
            if r.cost_status == R_WARN:
                out.append(f"{r.name} cost {_fmt_cost_delta(r.cost_delta)}")
            if r.latency_status == R_WARN:
                out.append(f"{r.name} latency {_fmt_latency_delta(r.latency_delta)}")
        if self.total_cost_status == R_WARN:
            out.append(f"total cost {_fmt_cost_delta(self.total_cost_delta)}")
        if self.total_latency_status == R_WARN:
            out.append(f"total latency {_fmt_latency_delta(self.total_latency_delta)}")
        return out

    @property
    def resource_failures(self) -> list[str]:
        """Human-readable resource regressions that failed the gate."""
        out: list[str] = []
        for r in self.results:
            if r.cost_status == R_FAIL:
                out.append(f"{r.name} cost {_fmt_cost_delta(r.cost_delta)}")
            if r.latency_status == R_FAIL:
                out.append(f"{r.name} latency {_fmt_latency_delta(r.latency_delta)}")
        if self.total_cost_status == R_FAIL:
            out.append(f"total cost {_fmt_cost_delta(self.total_cost_delta)}")
        if self.total_latency_status == R_FAIL:
            out.append(f"total latency {_fmt_latency_delta(self.total_latency_delta)}")
        return out


def _number(path: str | Path, what: str, value: object) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{path}: {what} is not a number: {value!r}")
    return float(value)


def load_results_file(path: str | Path) -> ResultsData:
    """Load a results file in either the flat or the object format."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object of metric -> score")
    out = ResultsData()
    for key, value in data.items():
        if key in RESERVED_TOTAL_KEYS:
            number = _number(path, f"total {key!r}", value)
            if key == "cost_usd":
                out.totals.cost_usd = number
            else:
                out.totals.latency_ms = number
            continue
        if isinstance(value, dict):
            unknown = set(value) - set(_METRIC_OBJECT_KEYS)
            if unknown:
                raise ValueError(
                    f"{path}: metric {key!r} has unknown fields: {sorted(unknown)}"
                )
            if "score" not in value:
                raise ValueError(f"{path}: metric {key!r} object has no 'score'")
            out.scores[str(key)] = _number(path, f"metric {key!r} score", value["score"])
            stats = MetricStats(
                cost_usd=(
                    _number(path, f"metric {key!r} cost_usd", value["cost_usd"])
                    if "cost_usd" in value
                    else None
                ),
                latency_ms=(
                    _number(path, f"metric {key!r} latency_ms", value["latency_ms"])
                    if "latency_ms" in value
                    else None
                ),
            )
            if stats.cost_usd is not None or stats.latency_ms is not None:
                out.per_metric[str(key)] = stats
        else:
            out.scores[str(key)] = _number(path, f"metric {key!r}", value)
    return out


def load_results(path: str | Path) -> dict[str, float]:
    """Load just the scores from a results file (either format)."""
    return load_results_file(path).scores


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


def _as_data(value: dict[str, float] | ResultsData) -> ResultsData:
    if isinstance(value, ResultsData):
        return value
    return ResultsData(scores=dict(value))


def _judge_resource(
    baseline: float | None,
    current: float | None,
    threshold: float,
    gating: bool,
) -> tuple[float | None, str]:
    """Judge one cost/latency field. Returns (delta, R_* status)."""
    if baseline is None or current is None:
        return None, R_NA
    delta = current - baseline
    if delta > threshold:
        return delta, (R_FAIL if gating else R_WARN)
    return delta, R_OK


def compare(
    baseline: dict[str, float] | ResultsData,
    current: dict[str, float] | ResultsData,
    default_threshold: float = DEFAULT_THRESHOLD,
    thresholds: dict[str, float] | None = None,
    cost_threshold: float = DEFAULT_COST_THRESHOLD_USD,
    latency_threshold: float = DEFAULT_LATENCY_THRESHOLD_MS,
    cost_thresholds: dict[str, float] | None = None,
    latency_thresholds: dict[str, float] | None = None,
    gate_cost_latency: bool = False,
) -> Comparison:
    """Compare current results against baseline and return the verdict."""
    if default_threshold < 0:
        raise ValueError(f"default threshold must be >= 0, got {default_threshold}")
    if cost_threshold < 0:
        raise ValueError(f"cost threshold must be >= 0, got {cost_threshold}")
    if latency_threshold < 0:
        raise ValueError(f"latency threshold must be >= 0, got {latency_threshold}")
    base = _as_data(baseline)
    cur = _as_data(current)
    overrides = thresholds or {}
    cost_overrides = cost_thresholds or {}
    latency_overrides = latency_thresholds or {}
    comparison = Comparison(
        baseline_totals=base.totals,
        current_totals=cur.totals,
    )
    for name in sorted(set(base.scores) | set(cur.scores)):
        threshold = float(overrides.get(name, default_threshold))
        b = base.scores.get(name)
        c = cur.scores.get(name)
        b_stats = base.per_metric.get(name, MetricStats())
        c_stats = cur.per_metric.get(name, MetricStats())
        cost_delta, cost_status = _judge_resource(
            b_stats.cost_usd,
            c_stats.cost_usd,
            float(cost_overrides.get(name, cost_threshold)),
            gate_cost_latency,
        )
        latency_delta, latency_status = _judge_resource(
            b_stats.latency_ms,
            c_stats.latency_ms,
            float(latency_overrides.get(name, latency_threshold)),
            gate_cost_latency,
        )
        if b is None:
            result = MetricResult(name, None, c, None, threshold, STATUS_NEW)
        elif c is None:
            result = MetricResult(name, b, None, None, threshold, STATUS_MISSING)
        else:
            delta = c - b
            status = STATUS_FAIL if -delta > threshold else STATUS_PASS
            result = MetricResult(name, b, c, delta, threshold, status)
        result.cost_delta = cost_delta
        result.latency_delta = latency_delta
        result.cost_status = cost_status
        result.latency_status = latency_status
        comparison.results.append(result)
    comparison.total_cost_delta, comparison.total_cost_status = _judge_resource(
        base.totals.cost_usd, cur.totals.cost_usd, cost_threshold, gate_cost_latency
    )
    comparison.total_latency_delta, comparison.total_latency_status = _judge_resource(
        base.totals.latency_ms,
        cur.totals.latency_ms,
        latency_threshold,
        gate_cost_latency,
    )
    return comparison


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _fmt_delta(value: float | None) -> str:
    return "-" if value is None else f"{value:+.2f}"


def _fmt_cost(value: float | None) -> str:
    return "-" if value is None else f"${value:.2f}"


def _fmt_cost_delta(value: float | None) -> str:
    return "-" if value is None else f"{'+' if value >= 0 else '-'}${abs(value):.2f}"


def _fmt_latency(value: float | None) -> str:
    return "-" if value is None else f"{value:,.0f} ms"


def _fmt_latency_delta(value: float | None) -> str:
    return "-" if value is None else f"{value:+,.0f} ms"


def _resource_cell(delta: float | None, status: str, fmt) -> str:
    if delta is None:
        return "-"
    cell = fmt(delta)
    if status == R_WARN:
        cell += " (warn)"
    elif status == R_FAIL:
        cell += " (fail)"
    return cell


_LABEL = {
    STATUS_PASS: "pass",
    STATUS_FAIL: "FAIL",
    STATUS_NEW: "new",
    STATUS_MISSING: "MISSING",
}


def render_markdown(comparison: Comparison, default_threshold: float = DEFAULT_THRESHOLD) -> str:
    """Render the before/after table used as the PR comment body."""
    verdict = "PASS" if comparison.passed else "FAIL"
    show_cost = comparison.has_cost_data
    show_latency = comparison.has_latency_data
    header = "| Metric | Baseline | Current | Delta |"
    divider = "| --- | ---: | ---: | ---: |"
    if show_cost:
        header += " Cost Δ |"
        divider += " ---: |"
    if show_latency:
        header += " Latency Δ |"
        divider += " ---: |"
    header += " Threshold | Result |"
    divider += " ---: | --- |"
    lines = ["## EvalGate report", "", header, divider]
    for r in comparison.results:
        row = (
            f"| {r.name} | {_fmt(r.baseline)} | {_fmt(r.current)} | "
            f"{_fmt_delta(r.delta)} |"
        )
        if show_cost:
            row += f" {_resource_cell(r.cost_delta, r.cost_status, _fmt_cost_delta)} |"
        if show_latency:
            row += (
                f" {_resource_cell(r.latency_delta, r.latency_status, _fmt_latency_delta)} |"
            )
        label = _LABEL[r.status]
        if r.status == STATUS_PASS and R_FAIL in (r.cost_status, r.latency_status):
            label = "FAIL"
        row += f" {r.threshold:.2f} | {label} |"
        lines.append(row)
    lines.append("")
    totals_parts: list[str] = []
    if comparison.total_cost_delta is not None:
        part = (
            f"cost {_fmt_cost(comparison.baseline_totals.cost_usd)} → "
            f"{_fmt_cost(comparison.current_totals.cost_usd)} "
            f"(Δ {_fmt_cost_delta(comparison.total_cost_delta)}"
        )
        if comparison.total_cost_status == R_WARN:
            part += ", warn"
        elif comparison.total_cost_status == R_FAIL:
            part += ", fail"
        totals_parts.append(part + ")")
    if comparison.total_latency_delta is not None:
        part = (
            f"latency {_fmt_latency(comparison.baseline_totals.latency_ms)} → "
            f"{_fmt_latency(comparison.current_totals.latency_ms)} "
            f"(Δ {_fmt_latency_delta(comparison.total_latency_delta)}"
        )
        if comparison.total_latency_status == R_WARN:
            part += ", warn"
        elif comparison.total_latency_status == R_FAIL:
            part += ", fail"
        totals_parts.append(part + ")")
    if totals_parts:
        lines.append("**Totals:** " + "; ".join(totals_parts) + ".")
        lines.append("")
    if comparison.passed:
        lines.append(
            f"**Gate: {verdict}.** No metric dropped more than its threshold "
            f"(default {default_threshold:.2f} points)."
        )
    else:
        reasons: list[str] = []
        score_failed = [
            r.name
            for r in comparison.failed
            if r.status in (STATUS_FAIL, STATUS_MISSING)
        ]
        if score_failed:
            reasons.append("Regressions past threshold: " + ", ".join(score_failed))
        resource_failed = comparison.resource_failures
        if resource_failed:
            reasons.append(
                "Cost/latency regressions past their gating thresholds: "
                + ", ".join(resource_failed)
            )
        lines.append(f"**Gate: {verdict}.** " + ". ".join(reasons) + ".")
    warnings = comparison.warnings
    if warnings:
        lines.append(
            "**Warnings (not gating):** cost/latency regressions past their "
            "warning thresholds: " + ", ".join(warnings) + "."
        )
    lines.append("")
    lines.append("_Generated by EvalGate._")
    return "\n".join(lines) + "\n"
