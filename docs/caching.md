# Caching: keeping the baseline run cheap

EvalGate itself is cheap: it compares two JSON files. The expensive
part of an eval gate is producing those files, and one of them is
produced over and over for no benefit: the baseline. If your workflow
runs the eval suite against the base branch on every pull request,
you pay for the same base commit's scores again and again until the
base moves.

EvalGate deliberately has no cache of its own. It never produces the
baseline (there is no baseline command input; the baseline file is
yours), so there is nothing inside the action to cache with. The
honest equivalent is a pattern in your workflow: cache the baseline
results file with `actions/cache`, keyed on the base commit, and only
regenerate it on a miss. This page is that pattern, complete.

## The pattern

Key the cache on the base branch's commit SHA
(`github.event.pull_request.base.sha`). That key is the whole design:

- Same base commit, new cache entry never needed: the scores cannot
  have changed, because the code they were measured on did not.
- Base moves: the key changes, the cache misses, the baseline is
  regenerated exactly once, and every later PR against that base
  reuses it.
- Never key on something coarser, like the branch name. A stale
  baseline compares your PR against scores from older code and does
  it silently; the gate would still look green or red for the wrong
  reason.

```yaml
name: evals
on: [pull_request]
permissions:
  contents: read
  pull-requests: write
jobs:
  evalgate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      # Restore the baseline results for this exact base commit.
      - name: Restore cached baseline
        id: baseline-cache
        uses: actions/cache@v4
        with:
          path: baseline.json
          key: evalgate-baseline-${{ github.event.pull_request.base.sha }}

      # Only on a miss: measure the base branch and produce the file
      # the cache will then save for the next PR.
      - name: Generate baseline on cache miss
        if: steps.baseline-cache.outputs.cache-hit != 'true'
        run: |
          git fetch origin ${{ github.event.pull_request.base.sha }}
          git worktree add /tmp/base-tree ${{ github.event.pull_request.base.sha }}
          (cd /tmp/base-tree && python run_evals.py --out "$GITHUB_WORKSPACE/baseline.json")

      - uses: kundurukarthiksai-creator/evalgate@v0.1.0
        with:
          baseline-file: baseline.json
          current-file: current.json
          eval-command: "python run_evals.py --out current.json"
```

Notes on the shape:

- The current side is never cached. It must be measured on the PR's
  code on every run; that measurement is the point of the gate.
- `actions/cache` saves at the end of the job, and only when the key
  was not already present, which is exactly the generate-once
  behaviour wanted here.
- GitHub evicts caches that go unused for 7 days and caps a
  repository's total cache (10 GB by default). A baseline results file
  is kilobytes, so eviction just means an occasional regeneration,
  never a wrong answer: a miss always falls back to measuring.

## What not to cache

- Anything containing secrets. Treat a cache entry as visible to the
  repository's collaborators: cache the results JSON (scores), never
  raw model transcripts, prompts with credentials in them, or config
  files your suite reads keys from.
- The eval suite's dependencies are a separate, ordinary problem:
  `actions/setup-python`'s `cache: pip` option covers them, and it is
  your suite's setup, not EvalGate's.

## Fork pull requests

Cache access is branch-scoped. A workflow running for a pull request
can restore caches created on the PR's base branch, and a cache
written by an unmerged PR is not served to other branches. So a fork
PR can reuse your default branch's baseline cache (read-only benefit,
faster runs) but cannot poison it: its writes stay in its own scope
until a merge makes them part of a branch you control. The remaining
fork caveats are about secrets and tokens, and live in
`docs/security.md`.
