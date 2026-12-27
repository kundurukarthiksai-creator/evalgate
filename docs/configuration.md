# Configuration reference

Every input, output, CLI flag, and environment variable EvalGate
honours, in one place. This page is generated from the shipped code by
hand and kept honest by a test (`tests/test_docs_config.py`) that
parses `action.yml` and fails if an input or output is missing here,
or if a documented default disagrees with the action definition.

## GitHub Action inputs

| Input | Required | Default | What it does |
| --- | --- | --- | --- |
| `baseline-file` | yes | none | Path to the baseline results JSON (metric name -> score). |
| `current-file` | yes | none | Path to the current (this PR's) results JSON. When `eval-command` is set, that command is expected to produce this file. |
| `eval-command` | no | `""` | Shell command that runs the eval suite and writes the current results file, run before the comparison. Leave empty when your workflow produces the results file itself. |
| `eval-timeout` | no | `"1800"` | Seconds before the eval command is killed and the run is reported inconclusive. |
| `threshold` | no | `"2"` | Default allowed drop, in points, before the gate fails. |
| `thresholds` | no | `""` | Per-metric threshold overrides: a JSON object such as `{"accuracy": 5}` or name=value pairs such as `accuracy=5,latency=1`. |
| `cost-threshold` | no | `""` | Allowed cost increase in USD, per metric and for the run totals, before a warning is reported. Empty means the engine default of 0.05. Cost/latency regressions warn by default; they fail the gate only when `gate-cost-latency` is `"true"`. |
| `latency-threshold` | no | `""` | Allowed latency increase in ms, per metric and for the run totals, before a warning is reported. Empty means the engine default of 100. |
| `cost-thresholds` | no | `""` | Per-metric cost overrides (USD), same format as `thresholds`. |
| `latency-thresholds` | no | `""` | Per-metric latency overrides (ms), same format as `thresholds`. |
| `gate-cost-latency` | no | `"false"` | Set to `"true"` to make cost/latency regressions past their thresholds fail the check. At `"false"` they are warnings only. |
| `comment-file` | no | `evalgate-comment.md` | Where to write the markdown report that is posted as the PR comment. |
| `post-comment` | no | `"true"` | Post (or update) the report as a PR comment. Set to `"false"` to only write the file. |
| `github-token` | no | `${{ github.token }}` | Token used to post the PR comment. Needs pull-requests write permission. |

## GitHub Action outputs

| Output | Values |
| --- | --- |
| `result` | `"pass"`, `"fail"`, or `"inconclusive"`. Inconclusive means the eval run itself could not be trusted (timeout, crash, missing or invalid results); the step warns but does not fail the check as a regression. |
| `comment-file` | Path to the generated markdown report (the value of the `comment-file` input). |

## CLI: `evalgate compare`

```
evalgate compare BASELINE CURRENT [flags]
```

| Flag | Default | What it does |
| --- | --- | --- |
| `--threshold` | `2.0` | Default allowed drop in points. |
| `--thresholds` | `""` | Per-metric overrides: JSON object or name=value pairs, e.g. `"accuracy=5"`. |
| `--cost-threshold` | `0.05` | Allowed cost increase in USD, per metric and for the totals, before a warning is reported. |
| `--latency-threshold` | `100.0` | Allowed latency increase in ms, per metric and for the totals, before a warning is reported. |
| `--cost-thresholds` | `""` | Per-metric cost overrides (USD): JSON object or name=value pairs. |
| `--latency-thresholds` | `""` | Per-metric latency overrides (ms): JSON object or name=value pairs. |
| `--gate-cost-latency` | off | Make cost/latency regressions past their thresholds fail the gate (default: warnings only). |
| `--out` | `""` | Also write the markdown report to this file. The report is always printed to stdout. |
| `--eval-command` | `""` | Shell command to run first; it must produce the current results file. |
| `--eval-timeout` | `1800` | Seconds before the eval command is killed. |

Exit codes: `0` the gate passed, `1` the gate failed, `2` the run is
inconclusive. Inconclusive is deliberately distinct from fail: a
broken eval run is not a regression.

One asymmetry worth knowing: in the action, `cost-threshold` and
`latency-threshold` default to empty and the engine's defaults (0.05
USD, 100 ms) apply only when they are left empty; in the CLI the flags
carry those engine defaults directly. The judged behaviour is the
same either way.

## CLI: `evalgate post-comment`

```
evalgate post-comment --report REPORT [--repo owner/name] [--pr N] [--token TOKEN]
```

| Flag | Default | What it does |
| --- | --- | --- |
| `--report` | required | Markdown report file to post. |
| `--repo` | from the Actions environment | Repository as `owner/name`. |
| `--pr` | from the Actions environment | Pull request number. |
| `--token` | `GITHUB_TOKEN` env | GitHub token for the API calls. |

Exit codes: `0` when the comment was created, updated, or correctly
skipped outside a pull request context; `1` when posting was attempted
and the GitHub API or token failed. Inside the action, a posting
failure is downgraded to a warning and never changes the gate's
verdict.

## Environment variables

EvalGate reads these, all in the comment-posting path only; the
comparison itself reads no environment at all.

| Variable | Used for |
| --- | --- |
| `GITHUB_TOKEN` | Token for the GitHub API when `--token` is not given. `GH_TOKEN` is accepted as a fallback. |
| `GITHUB_EVENT_NAME` | PR context detection: posting happens only for `pull_request` and `pull_request_target` events. |
| `GITHUB_REPOSITORY` | PR context: the `owner/name` of the repository. |
| `GITHUB_REF` | PR context: the PR number is parsed from `refs/pull/<number>/...` when present. |
| `GITHUB_EVENT_PATH` | PR context fallback: the PR number is read from the event payload when the ref does not carry it. |

## The results file

Both inputs are JSON objects mapping metric names to scores. A metric
value is a number, or an object with a required `score` and optional
`cost_usd` and `latency_ms`. The top-level keys `cost_usd` and
`latency_ms` are reserved for the run totals. The full format, with
examples, is in the README's "Cost and latency" section.
