"""Run an eval command and judge the gate, honestly.

The gate has three outcomes, not two:

* ``pass`` / ``fail``: trustworthy current results existed and were
  compared against the baseline.
* ``inconclusive``: there was nothing trustworthy to compare. The eval
  command timed out, exited non-zero, never produced its results file, or
  the results file was not valid EvalGate JSON. An inconclusive run is
  reported as inconclusive and is NEVER treated as a regression failure:
  a broken eval run says nothing about the code under test. It is also
  never treated as a pass.

This module is the single place those rules live, so the CLI and the
GitHub Action cannot drift apart.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .compare import (
    DEFAULT_COST_THRESHOLD_USD,
    DEFAULT_LATENCY_THRESHOLD_MS,
    DEFAULT_THRESHOLD,
    Comparison,
    compare,
    load_results_file,
)

DEFAULT_EVAL_TIMEOUT = 1800  # seconds; eval suites are slow, flaky is not failing

STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_INCONCLUSIVE = "inconclusive"


@dataclass
class CommandOutcome:
    status: str  # "ok" | "timeout" | "failed"
    returncode: int | None
    output_tail: str = ""


def _tail(text: str, limit: int = 2000) -> str:
    return text[-limit:] if len(text) > limit else text


def run_eval_command(command: str, timeout: int = DEFAULT_EVAL_TIMEOUT) -> CommandOutcome:
    """Run the user's eval command in a shell, with a hard timeout."""
    try:
        proc = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        partial = ""
        for chunk in (exc.output, exc.stderr):
            if chunk:
                partial += chunk if isinstance(chunk, str) else chunk.decode("utf-8", "replace")
        return CommandOutcome("timeout", None, _tail(partial))
    output = (proc.stdout or "") + (proc.stderr or "")
    status = "ok" if proc.returncode == 0 else "failed"
    return CommandOutcome(status, proc.returncode, _tail(output))


@dataclass
class GateOutcome:
    status: str  # STATUS_PASS | STATUS_FAIL | STATUS_INCONCLUSIVE
    comparison: Comparison | None  # None exactly when inconclusive
    reason: str = ""  # why, when inconclusive


def evaluate(
    baseline_path: str | Path,
    current_path: str | Path,
    eval_command: str | None = None,
    eval_timeout: int = DEFAULT_EVAL_TIMEOUT,
    default_threshold: float = DEFAULT_THRESHOLD,
    thresholds: dict[str, float] | None = None,
    cost_threshold: float = DEFAULT_COST_THRESHOLD_USD,
    latency_threshold: float = DEFAULT_LATENCY_THRESHOLD_MS,
    cost_thresholds: dict[str, float] | None = None,
    latency_thresholds: dict[str, float] | None = None,
    gate_cost_latency: bool = False,
    command_runner=run_eval_command,
) -> GateOutcome:
    """Optionally run the eval command, then compare, honestly.

    ``command_runner`` is injectable so tests can simulate timeouts and
    failures without real subprocesses.
    """
    if eval_command:
        outcome = command_runner(eval_command, eval_timeout)
        if outcome.status == "timeout":
            return GateOutcome(
                STATUS_INCONCLUSIVE,
                None,
                f"the eval command timed out after {eval_timeout} seconds "
                "and was killed, so it produced no trustworthy results",
            )
        if outcome.status != "ok":
            return GateOutcome(
                STATUS_INCONCLUSIVE,
                None,
                f"the eval command exited with code {outcome.returncode}, "
                "so its results cannot be trusted",
            )
    try:
        baseline = load_results_file(baseline_path)
    except (OSError, ValueError) as exc:
        return GateOutcome(
            STATUS_INCONCLUSIVE, None, f"the baseline results could not be read: {exc}"
        )
    if not Path(current_path).exists():
        return GateOutcome(
            STATUS_INCONCLUSIVE,
            None,
            f"the current results file {current_path} was not produced",
        )
    try:
        current = load_results_file(current_path)
    except (OSError, ValueError) as exc:
        return GateOutcome(
            STATUS_INCONCLUSIVE, None, f"the current results are not valid: {exc}"
        )
    comparison = compare(
        baseline,
        current,
        default_threshold=default_threshold,
        thresholds=thresholds,
        cost_threshold=cost_threshold,
        latency_threshold=latency_threshold,
        cost_thresholds=cost_thresholds,
        latency_thresholds=latency_thresholds,
        gate_cost_latency=gate_cost_latency,
    )
    return GateOutcome(
        STATUS_PASS if comparison.passed else STATUS_FAIL, comparison, ""
    )


def render_inconclusive_markdown(reason: str) -> str:
    """The report for an inconclusive run: no table, no pass/fail claim."""
    lines = [
        "## EvalGate report",
        "",
        "**Gate: INCONCLUSIVE.** EvalGate could not judge this run, and an "
        "inconclusive result is neither a pass nor a regression failure.",
        "",
        f"Reason: {reason}.",
        "",
        "Re-run the eval suite and check its logs; the gate will judge the "
        "next trustworthy set of results.",
        "",
        "_Generated by EvalGate._",
    ]
    return "\n".join(lines) + "\n"
