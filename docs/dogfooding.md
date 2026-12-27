# Dogfooding: EvalGate on EvalGate

The workflow in `.github/workflows/evalgate-dogfood.yml` runs EvalGate
against this repository itself. Every pull request here gets the same
treatment an adopter's pull request gets: the local action
(`uses: ./`) compares two results files, renders the before/after
table, posts it as a PR comment (one comment, updated in place), and
sets the check from the gate's verdict.

## What it runs on

The checked-in pair in `examples/passing/`:

- `baseline.json`: three metrics with per-metric `cost_usd` /
  `latency_ms`, plus run totals.
- `current.json`: the same metrics, scores holding within the 2-point
  threshold, but with a cost increase on `tool_accuracy` and latency
  increases past the warning thresholds.

So a healthy dogfood run ends green, and its comment shows the PASS
verdict with cost/latency warnings visible. That is deliberate: the
examples exercise the warning path on every PR, not just the happy
path. If the dogfood check ever goes red on scores, EvalGate's own
behaviour changed and the PR that changed it should say why.

## What a real adopter copies

Copy the shape, swap the files:

1. Keep the `permissions: pull-requests: write` block; without it the
   action cannot post its comment.
2. Point `baseline-file` at results from your main branch (a checked-in
   file, or an artifact downloaded from a base-branch run) and
   `current-file` at the results this PR produced, or set
   `eval-command` and let the action run your suite to produce the
   current file.
3. Use the released action (`kundurukarthiksai-creator/evalgate@...`)
   instead of `./`; `./` only works inside this repo.
4. Size `threshold` to your suite's variance, and set
   `cost-threshold` / `latency-threshold` if your results files carry
   cost and latency. Leave `gate-cost-latency` at `"false"` until you
   trust the warnings; flip it to `"true"` when a cost blowout should
   block a merge the way a score regression does.

The worked examples under `examples/` (`passing/`, `prompt-eval/`,
and `inconclusive/`) show the local CLI equivalents with their real
output.
