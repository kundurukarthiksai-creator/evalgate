import json
import sys

import pytest

from evalgate.cli import main
from evalgate.runner import (
    STATUS_FAIL,
    STATUS_INCONCLUSIVE,
    STATUS_PASS,
    CommandOutcome,
    evaluate,
    render_inconclusive_markdown,
    run_eval_command,
)


def _write(tmp_path, name, data):
    path = tmp_path / name
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def _ok_runner(command, timeout):
    return CommandOutcome("ok", 0, "")


def test_no_eval_command_compares_as_before(tmp_path):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = _write(tmp_path, "cur.json", {"accuracy": 80.0})
    outcome = evaluate(base, cur)
    assert outcome.status == STATUS_FAIL
    assert outcome.comparison is not None

    cur = _write(tmp_path, "cur2.json", {"accuracy": 89.5})
    outcome = evaluate(base, cur)
    assert outcome.status == STATUS_PASS


def test_eval_command_timeout_is_inconclusive_not_fail(tmp_path):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = _write(tmp_path, "cur.json", {"accuracy": 10.0})  # would fail if judged

    def timeout_runner(command, timeout):
        return CommandOutcome("timeout", None, "")

    outcome = evaluate(base, cur, eval_command="run evals",
                       command_runner=timeout_runner)
    assert outcome.status == STATUS_INCONCLUSIVE
    assert outcome.comparison is None
    assert "timed out" in outcome.reason


def test_eval_command_nonzero_exit_is_inconclusive(tmp_path):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = _write(tmp_path, "cur.json", {"accuracy": 10.0})

    def failed_runner(command, timeout):
        return CommandOutcome("failed", 3, "boom")

    outcome = evaluate(base, cur, eval_command="run evals",
                       command_runner=failed_runner)
    assert outcome.status == STATUS_INCONCLUSIVE
    assert "code 3" in outcome.reason


def test_eval_command_ok_but_results_file_missing_is_inconclusive(tmp_path):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    missing = str(tmp_path / "never-written.json")
    outcome = evaluate(base, missing, eval_command="run evals",
                       command_runner=_ok_runner)
    assert outcome.status == STATUS_INCONCLUSIVE
    assert "not produced" in outcome.reason


def test_invalid_current_results_are_inconclusive(tmp_path):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = _write(tmp_path, "cur.json", "this is not json")
    outcome = evaluate(base, cur)
    assert outcome.status == STATUS_INCONCLUSIVE

    cur = _write(tmp_path, "cur2.json", {"accuracy": "not a number"})
    outcome = evaluate(base, cur)
    assert outcome.status == STATUS_INCONCLUSIVE


def test_missing_baseline_is_inconclusive(tmp_path):
    cur = _write(tmp_path, "cur.json", {"accuracy": 90.0})
    outcome = evaluate(str(tmp_path / "nope.json"), cur)
    assert outcome.status == STATUS_INCONCLUSIVE


def test_inconclusive_report_makes_no_pass_fail_claim():
    md = render_inconclusive_markdown("the eval command timed out after 5 seconds")
    assert "INCONCLUSIVE" in md
    assert "Gate: PASS" not in md
    assert "Gate: FAIL" not in md
    assert "timed out" in md


def test_run_eval_command_real_subprocess():
    ok = run_eval_command(f'"{sys.executable}" -c "pass"')
    assert ok.status == "ok" and ok.returncode == 0
    bad = run_eval_command(f'"{sys.executable}" -c "import sys; sys.exit(3)"')
    assert bad.status == "failed" and bad.returncode == 3


def test_run_eval_command_real_timeout():
    outcome = run_eval_command(
        f'"{sys.executable}" -c "import time; time.sleep(30)"', timeout=1
    )
    assert outcome.status == "timeout"
    assert outcome.returncode is None


def test_cli_eval_command_produces_results_then_passes(tmp_path, capsys):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = tmp_path / "cur.json"
    command = (
        f'"{sys.executable}" -c "import json; '
        f"json.dump({{'accuracy': 91.0}}, open(r'{cur}', 'w'))\""
    )
    assert main(["compare", base, str(cur), "--eval-command", command]) == 0
    assert "Gate: PASS" in capsys.readouterr().out


def test_cli_failed_eval_command_exits_2_and_reports_inconclusive(tmp_path, capsys):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = _write(tmp_path, "cur.json", {"accuracy": 10.0})
    out = tmp_path / "comment.md"
    command = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
    code = main(["compare", base, cur, "--eval-command", command,
                 "--out", str(out)])
    assert code == 2  # inconclusive, distinct from pass (0) and fail (1)
    report = out.read_text(encoding="utf-8")
    assert "INCONCLUSIVE" in report
    assert "INCONCLUSIVE" in capsys.readouterr().out


def test_cli_timed_out_eval_command_exits_2(tmp_path):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = _write(tmp_path, "cur.json", {"accuracy": 10.0})
    command = f'"{sys.executable}" -c "import time; time.sleep(30)"'
    code = main(["compare", base, cur, "--eval-command", command,
                 "--eval-timeout", "1"])
    assert code == 2
