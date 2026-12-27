# Security notes: running evals in CI with EvalGate

Eval suites usually need real credentials (a model provider's API key)
and their gate runs on code from pull requests, so the security
questions are fair ones. This page answers them from the shipped
code, not from intentions: what the action can see, what it never
logs, and how fork pull requests behave.

## What the action can see

EvalGate is a composite action with four steps: set up Python,
install EvalGate, compare, and post the comment.

- The install step runs `pip install` on the action's own source at
  the ref you pinned. The package has zero runtime dependencies
  (`dependencies = []` in `pyproject.toml`), so nothing else is
  downloaded or installed in EvalGate's name.
- The compare step reads exactly two things: the baseline and current
  results files you point it at, and the threshold inputs. The
  comparison code makes no network calls and reads no environment
  variables.
- The token is confined to the last step. The `github-token` input is
  passed only to the post-comment step's environment; the compare
  step never receives it. Posting uses the GitHub REST API for three
  operations only: list the PR's comments, create a comment, or update
  the existing EvalGate comment.

## Your eval command runs with your job's environment

When you set `eval-command`, EvalGate runs it through a shell in the
job, so it inherits whatever environment your workflow gives that
job, including the secrets your suite needs (for example a model
provider key stored as a workflow secret). That access is your
suite's, by design: EvalGate cannot run your evals without it, and it
neither reads those secrets itself nor sends them anywhere. The same
is true of the plain CLI locally.

Choose what the job can see accordingly: scope provider keys to the
job that runs the evals, and do not hand the eval job credentials it
does not need (deployment keys, package publishing tokens).

## What EvalGate never logs

- The token. No code path prints it, and when a comment API call
  fails, the error carries the method, URL, and HTTP status, never
  headers or credentials.
- Your eval command's output. The runner captures the command's
  stdout/stderr in memory (a capped tail) to know how it ended, and
  that capture is never written into the report, the PR comment, or
  EvalGate's own output. An inconclusive report states only that the
  command exited with a given code, or that it timed out.

Two honest boundaries to that promise:

- When the eval command runs as part of the action step, the
  command's own output still appears in that step's workflow log,
  like any program you run in Actions. If your suite prints a key,
  it is in your log; that is your suite's behaviour, not the report's.
- The report and the PR comment do contain your metric names,
  scores, and cost/latency figures, taken from the results files.
  Treat a results file as content you are willing to post on the
  pull request, because that is where it goes. Do not put secrets in
  metric names or results files.

## Fork pull requests

GitHub's own rules for `pull_request` workflows from forks: no access
to the base repository's secrets, and the `GITHUB_TOKEN` is
read-only. With EvalGate that produces honest, degraded behaviour,
not a hole:

- An eval suite that needs a provider key cannot run (the key is
  empty), so its command fails and the gate reports INCONCLUSIVE. It
  does not fail the PR as a regression, and it does not pass it.
- Comment posting will fail against a read-only token. The action
  warns and leaves the gate's verdict exactly as the comparison set
  it; a posting failure never masks or manufactures a result.

Do not "fix" fork PRs by switching to `pull_request_target` and
checking out the PR's code to run evals. That event runs with the
base repository's token and secrets, so an `eval-command` executing
untrusted PR code there hands the PR author your credentials.
EvalGate's comment code accepts the event (posting from it is
legitimate), but the safe shapes are: gate fork PRs on `pull_request`
and accept inconclusive runs, or run evals for forks in a separate,
maintainer-triggered workflow on code a maintainer has reviewed.

## Least privilege and pinning

- Give the workflow only what the gate needs:
  `permissions: contents: read` for checkout and
  `pull-requests: write` for the report comment. The README's example
  workflow shows the comment permission; add nothing broader for
  EvalGate's sake.
- Pin the action to a full commit SHA (`uses:
  kundurukarthiksai-creator/evalgate@<sha>`) if your policy requires
  it. Because the action installs its own source from the ref you
  specify, the pinned ref is exactly the code that runs.
- For caching the baseline results file, see `docs/caching.md`; its
  fork and visibility notes are part of this picture.
