import json

import pytest

from evalgate.cli import main
from evalgate.compare import (
    STATUS_FAIL,
    STATUS_MISSING,
    STATUS_NEW,
    STATUS_PASS,
    compare,
    parse_thresholds,
    render_markdown,
)


def by_name(comparison):
    return {r.name: r for r in comparison.results}


def test_pass_when_scores_hold():
    result = compare({"accuracy": 90.0, "latency_score": 80.0},
                     {"accuracy": 89.0, "latency_score": 80.5})
    assert result.passed
    assert by_name(result)["accuracy"].status == STATUS_PASS


def test_regression_past_threshold_fails():
    result = compare({"accuracy": 90.0}, {"accuracy": 85.0})
    assert not result.passed
    r = by_name(result)["accuracy"]
    assert r.status == STATUS_FAIL
    assert r.delta == -5.0


def test_drop_exactly_at_threshold_passes():
    # Only a drop strictly greater than the threshold fails.
    result = compare({"accuracy": 90.0}, {"accuracy": 88.0})
    assert result.passed


def test_improvement_passes_and_reports_positive_delta():
    result = compare({"accuracy": 80.0}, {"accuracy": 91.5})
    assert result.passed
    assert by_name(result)["accuracy"].delta == 11.5


def test_missing_metric_fails_the_gate():
    result = compare({"accuracy": 90.0, "safety": 70.0}, {"accuracy": 91.0})
    assert not result.passed
    assert by_name(result)["safety"].status == STATUS_MISSING


def test_new_metric_is_reported_and_never_fails():
    result = compare({"accuracy": 90.0}, {"accuracy": 90.0, "speed": 50.0})
    assert result.passed
    assert by_name(result)["speed"].status == STATUS_NEW


def test_per_metric_threshold_override_allows_bigger_drop():
    result = compare({"accuracy": 90.0}, {"accuracy": 84.0},
                     thresholds={"accuracy": 7.0})
    assert result.passed


def test_per_metric_threshold_override_can_be_stricter():
    result = compare({"accuracy": 90.0}, {"accuracy": 89.0},
                     thresholds={"accuracy": 0.5})
    assert not result.passed


def test_default_threshold_override():
    result = compare({"accuracy": 90.0}, {"accuracy": 86.0}, default_threshold=5.0)
    assert result.passed


def test_negative_threshold_rejected():
    with pytest.raises(ValueError):
        compare({"a": 1.0}, {"a": 1.0}, default_threshold=-1.0)


def test_parse_thresholds_forms():
    assert parse_thresholds("") == {}
    assert parse_thresholds('{"accuracy": 5}') == {"accuracy": 5.0}
    assert parse_thresholds("accuracy=5, latency=1.5") == {"accuracy": 5.0, "latency": 1.5}
    with pytest.raises(ValueError):
        parse_thresholds("accuracy")


def test_render_markdown_table_shape():
    result = compare({"accuracy": 90.0}, {"accuracy": 85.0})
    md = render_markdown(result)
    assert "| Metric | Baseline | Current | Delta | Threshold | Result |" in md
    assert "| accuracy | 90.00 | 85.00 | -5.00 | 2.00 | FAIL |" in md
    assert "**Gate: FAIL.**" in md


def _write(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_cli_exit_codes(tmp_path, capsys):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    good = _write(tmp_path, "good.json", {"accuracy": 89.5})
    bad = _write(tmp_path, "bad.json", {"accuracy": 80.0})
    assert main(["compare", base, good]) == 0
    capsys.readouterr()
    assert main(["compare", base, bad]) == 1


def test_cli_writes_report_file(tmp_path):
    base = _write(tmp_path, "base.json", {"accuracy": 90.0})
    cur = _write(tmp_path, "cur.json", {"accuracy": 90.0})
    out = tmp_path / "comment.md"
    assert main(["compare", base, cur, "--out", str(out)]) == 0
    assert "## EvalGate report" in out.read_text(encoding="utf-8")
