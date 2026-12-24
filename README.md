# EvalGate

**Gate pull requests on agent-eval regressions: a before/after results table posted on every PR, and a failing check when a metric drops past its threshold.**

Eval suites are easy to run once and easy to ignore forever. A prompt tweak ships, task success quietly drops four points, and nobody notices until users do. EvalGate turns the eval run you already have into a merge gate: it compares the PR's results against a baseline, posts the deltas as a table in a PR comment, and fails the check when a drop exceeds the threshold you set (2 points by default).

## How it works

1. Your eval suite writes a results file: a JSON object mapping metric names to scores, for the baseline and for the PR. The action can also run the suite for the PR side itself: give it an `eval-command` and it runs that command to produce the current results file before comparing.
2. EvalGate compares them metric by metric and computes each delta.
3. A metric fails when its drop is strictly greater than its threshold. A metric that disappears from the current results fails too: the suite stopped measuring something it used to measure. New metrics are reported, never failed.
4. EvalGate renders a markdown before/after table, posts it as a PR comment (one comment per PR, updated in place on re-runs, recognised by a hidden marker), and exits 0 (pass), 1 (fail), or 2 (inconclusive), so the GitHub check goes green or red with no extra plumbing.

The comparison engine is a small Python package with zero runtime dependencies. The same engine runs inside the GitHub Action and as a local CLI, so what you test on your machine is what gates the PR.

## Inconclusive runs

A gate that cries "regression" when the eval suite itself broke teaches people to ignore the gate. So EvalGate has a third verdict: **INCONCLUSIVE**. The run is inconclusive when there is nothing trustworthy to compare:

- the `eval-command` timed out (default limit 1800 seconds) and was killed,
- the `eval-command` exited non-zero,
- the current results file was never produced, or
- a results file is missing or not valid EvalGate JSON.

An inconclusive run is reported as inconclusive, in the step log, the `result` output, and the PR comment. It is never counted as a regression failure, and it is never counted as a pass either. The CLI signals it with exit code 2, distinct from pass (0) and fail (1).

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

Inputs: `baseline-file` and `current-file` (required), `eval-command` (optional shell command that produces the current results file), `eval-timeout` (seconds before the eval command is killed, default 1800), `threshold` (default allowed drop in points, default 2), `thresholds` (per-metric overrides, as a JSON object or `name=value` pairs), `comment-file` (where the markdown report is written, default `evalgate-comment.md`), `post-comment` (set to `"false"` to skip posting the PR comment), and `github-token` (defaults to the workflow's `GITHUB_TOKEN`). Outputs: `result` (`pass`, `fail`, or `inconclusive`) and `comment-file`.

Comment posting notes, stated plainly: the comment is posted through the GitHub API using the token above, so the workflow needs `pull-requests: write` permission. Outside a pull request context (for example a push build) posting is a graceful no-op. If posting itself fails, the action warns but never changes the gate's verdict.

## Use it locally

```bash
pip install -e .
evalgate compare baseline.json current.json --threshold 2 --thresholds "safety_score=0.5"
echo $?   # 0 = gate passed, 1 = gate failed, 2 = inconclusive

# Let EvalGate run the suite that produces current.json first:
evalgate compare baseline.json current.json --eval-command "python run_evals.py --out current.json"

# Post a report as a PR comment (uses GITHUB_TOKEN; no-op outside a PR):
evalgate post-comment --report evalgate-comment.md
```

Two worked example files live in `examples/` (`baseline.json`, `current.json`).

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
- Scores are "higher is better" points on your suite's own scale. Lower-is-better metrics (raw latency, cost) should be converted to scores before they reach EvalGate, or given a threshold that reflects that.
- It is not a statistics package. A 2-point threshold on a noisy 20-task suite will flap; use a threshold sized to your suite's variance, or a bigger suite.
- No Marketplace listing yet. That is on the roadmap below, stated plainly rather than implied.

## Roadmap

- **Starter:** comparison engine, CLI, composite action skeleton, tests, CI.
- **This stage:** automatic PR comment posting (create or update one comment per PR), an eval-command input so the action can run the suite itself, and honest "inconclusive" reporting for flaky or timed-out eval runs instead of a false pass or a false fail.
- **Next:** dogfooding on a real eval suite end to end, cost and latency delta columns, caching guidance, two worked end-to-end examples (one prompt eval, one agent eval), Marketplace listing and a tagged v1.0.0 once external repos are running it.

## Development

```bash
pip install -e ".[dev]"
pytest -q
```

## Licence

MIT, see `LICENSE`.
