# EvalGate

**Gate pull requests on agent-eval regressions: a before/after results table posted on every PR, and a failing check when a metric drops past its threshold.**

Eval suites are easy to run once and easy to ignore forever. A prompt tweak ships, task success quietly drops four points, and nobody notices until users do. EvalGate turns the eval run you already have into a merge gate: it compares the PR's results against a baseline, posts the deltas as a table in a PR comment, and fails the check when a drop exceeds the threshold you set (2 points by default).

## How it works

1. Your eval suite writes a results file: a JSON object mapping metric names to scores, for the baseline and for the PR. The action can also run the suite for the PR side itself: give it an `eval-command` and it runs that command to produce the current results file before comparing.
2. EvalGate compares them metric by metric and computes each delta.
3. A metric fails when its drop is strictly greater than its threshold. A metric that disappears from the current results fails too: the suite stopped measuring something it used to measure. New metrics are reported, never failed.
4. If the results files also carry cost and latency, the table gains Cost Δ and Latency Δ columns and the increases are judged against their own thresholds: warnings by default, gate failures only if you ask for that (see "Cost and latency" below).
5. EvalGate renders a markdown before/after table, posts it as a PR comment (one comment per PR, updated in place on re-runs, recognised by a hidden marker), and exits 0 (pass), 1 (fail), or 2 (inconclusive), so the GitHub check goes green or red with no extra plumbing.

The comparison engine is a small Python package with zero runtime dependencies. The same engine runs inside the GitHub Action and as a local CLI, so what you test on your machine is what gates the PR.

## Inconclusive runs

A gate that cries "regression" when the eval suite itself broke teaches people to ignore the gate. So EvalGate has a third verdict: **INCONCLUSIVE**. The run is inconclusive when there is nothing trustworthy to compare:

- the `eval-command` timed out (default limit 1800 seconds) and was killed,
- the `eval-command` exited non-zero,
- the current results file was never produced, or
- a results file is missing or not valid EvalGate JSON.

An inconclusive run is reported as inconclusive, in the step log, the `result` output, and the PR comment. It is never counted as a regression failure, and it is never counted as a pass either. The CLI signals it with exit code 2, distinct from pass (0) and fail (1).

## Cost and latency

Scores are not the only way a change can regress. A prompt tweak that holds accuracy but doubles the bill, or adds two seconds to every call, is a regression too, just a quieter one. So a metric's value in a results file can be an object instead of a bare number:

```json
{
  "cost_usd": 4.20,
  "latency_ms": 18200,
  "task_success": {"score": 86.0, "cost_usd": 1.80, "latency_ms": 8200},
  "safety_score": 97.0
}
```

The format, exactly:

- A metric value is either a number (its score) or an object with a required `score` and optional `cost_usd` (US dollars) and `latency_ms` (milliseconds).
- The top-level keys `cost_usd` and `latency_ms` are reserved: they hold the whole run's totals and are never treated as metrics.
- Every cost/latency field is optional, per metric and per file. A metric or file without them simply gets no cost/latency judgement; the columns appear only when at least one metric (or the totals) has data on both sides. Missing numbers are shown as `-`, never invented.

Judgement: cost and latency are lower-is-better, so a regression is an *increase* past the resource threshold (defaults: $0.05 and 100 ms, per metric and for the totals; per-metric overrides work like score thresholds). By default a resource regression is a **warning**: it is marked `(warn)` in the table, listed under the verdict, and the gate still passes. Set `--gate-cost-latency` (CLI) or `gate-cost-latency: "true"` (action) and the same regression fails the gate like a score drop. A fully worked example, with real output, is in `examples/passing/`.

## Use it as a GitHub Action

```yaml
name: evals
on: [pull_request]
permissions:
  pull-requests: write   # lets the action post its report comment
jobs:
  evalgate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      # Produce baseline.json from your suite (an artifact, a base-branch
      # run, or a checked-in baseline file), then let EvalGate run the
      # suite for the PR side:
      - uses: kundurukarthiksai-creator/evalgate@v0.1.0
        with:
          baseline-file: baseline.json
          current-file: current.json
          eval-command: "python run_evals.py --out current.json"
          threshold: "2"
          thresholds: '{"safety_score": 0.5}'
```

If your workflow already produces both results files, omit `eval-command` and EvalGate only compares.

Producing the baseline on every PR is the expensive way to run this. Cache it, keyed on the base commit, and regenerate only when the base moves: the pattern, with a complete workflow, is in `docs/caching.md`. For what the action can see, what it never logs, and how fork pull requests behave, see `docs/security.md`.

Inputs: `baseline-file` and `current-file` (required), `eval-command` (optional shell command that produces the current results file), `eval-timeout` (seconds before the eval command is killed, default 1800), `threshold` (default allowed drop in points, default 2), `thresholds` (per-metric overrides, as a JSON object or `name=value` pairs), `cost-threshold` and `latency-threshold` (allowed cost/latency increases before a warning; empty means the defaults, $0.05 and 100 ms), `cost-thresholds` and `latency-thresholds` (per-metric resource overrides, same format as `thresholds`), `gate-cost-latency` (set to `"true"` to make cost/latency regressions fail the check; default `"false"`, warnings only), `comment-file` (where the markdown report is written, default `evalgate-comment.md`), `post-comment` (set to `"false"` to skip posting the PR comment), and `github-token` (defaults to the workflow's `GITHUB_TOKEN`). Outputs: `result` (`pass`, `fail`, or `inconclusive`) and `comment-file`.

The complete reference for every input and output, the CLI flags, and the environment variables the posting path reads is in `docs/configuration.md`, kept honest against `action.yml` by a test in the suite.

Comment posting notes, stated plainly: the comment is posted through the GitHub API using the token above, so the workflow needs `pull-requests: write` permission. Outside a pull request context (for example a push build) posting is a graceful no-op. If posting itself fails, the action warns but never changes the gate's verdict.

## Use it locally

```bash
pip install -e .
evalgate compare baseline.json current.json --threshold 2 --thresholds "safety_score=0.5"
echo $?   # 0 = gate passed, 1 = gate failed, 2 = inconclusive

# Let EvalGate run the suite that produces current.json first:
evalgate compare baseline.json current.json --eval-command "python run_evals.py --out current.json"

# Cost/latency: warnings by default, gate failures with the flag:
evalgate compare baseline.json current.json --cost-threshold 0.10 --latency-threshold 250
evalgate compare baseline.json current.json --gate-cost-latency

# Post a report as a PR comment (uses GITHUB_TOKEN; no-op outside a PR):
evalgate post-comment --report evalgate-comment.md
```

Worked examples live in `examples/`: the original flat pair (`baseline.json`, `current.json`, used for the report below), an agent eval that passes with cost/latency warnings (`examples/passing/`, with the exact commands and real output), a prompt eval whose rewrite silently drops a safety disclaimer and fails the gate (`examples/prompt-eval/`), and an inconclusive run whose eval suite crashes (`examples/inconclusive/`).

## Example PR comment

Running the engine on the files in `examples/` produces this report (real output, not a mockup), which is the body of the comment the action posts:

## EvalGate report

| Metric | Baseline | Current | Delta | Threshold | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| cost_efficiency | 74.00 | 76.00 | +2.00 | 2.00 | pass |
| safety_score | 97.00 | 97.50 | +0.50 | 2.00 | pass |
| task_success | 86.00 | 84.50 | -1.50 | 2.00 | pass |
| tool_accuracy | 92.50 | 88.00 | -4.50 | 2.00 | FAIL |

**Gate: FAIL.** Regressions past threshold: tool_accuracy.

_Generated by EvalGate._

## What EvalGate is not

- It does not write your evals. With `eval-command` it can run the suite you point it at, but the suite, its tasks, and its scoring are yours; EvalGate compares, reports, and gates.
- Scores are "higher is better" points on your suite's own scale. Cost and latency are handled separately, as their own fields with their own thresholds (above); any other lower-is-better quantity should be converted to a score before it reaches EvalGate.
- It is not a statistics package. A 2-point threshold on a noisy 20-task suite will flap; use a threshold sized to your suite's variance, or a bigger suite.
- No Marketplace listing yet, and no tagged release. That is on the roadmap below, stated plainly rather than implied.

## Roadmap

- **Starter:** comparison engine, CLI, composite action skeleton, tests, CI.
- **PR comment stage:** automatic PR comment posting (create or update one comment per PR), an eval-command input so the action can run the suite itself, and honest "inconclusive" reporting for flaky or timed-out eval runs instead of a false pass or a false fail.
- **This stage:** cost and latency delta columns with warning-by-default thresholds and an opt-in gating mode, dogfooding on this repo's own pull requests (`.github/workflows/evalgate-dogfood.yml`, see `docs/dogfooding.md`), and two worked end-to-end examples (passing, inconclusive).
- **Hardening stage:** a complete configuration reference (`docs/configuration.md`, guarded by a test against `action.yml`), caching guidance for the baseline run (`docs/caching.md`), security notes on secrets and fork PRs (`docs/security.md`), and a prompt-eval worked example alongside the agent-eval one.
- **Next:** Marketplace listing and a tagged v1.0.0 once external repos are running it.

## Development

```bash
pip install -e ".[dev]"
pytest -q
```

## Licence

MIT, see `LICENSE`.
