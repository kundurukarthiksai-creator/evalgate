"""A stand-in eval suite that crashes, on purpose.

Real suites fail like this all the time: an API key expires, a model
endpoint goes down, a dataset file moves. The point of this example is
what EvalGate does with that failure: because the suite exited non-zero
and produced no results file, the run is INCONCLUSIVE (exit code 2),
never a regression failure and never a pass.
"""

import sys


def main() -> int:
    print("run_evals: loading tasks...", file=sys.stderr)
    print("run_evals: error: model endpoint returned 503, aborting", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
