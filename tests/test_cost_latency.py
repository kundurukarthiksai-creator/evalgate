import json

import pytest

from evalgate.cli import main
from evalgate.compare import (
    R_FAIL,
    R_NA,
    R_OK,
    R_WARN,
    compare,
    load_results,
    load_results_file,
    render_markdown,
)


def _write(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def by_name(comparison):
    return {r.name: r for r in comparison.results}


# ---------- loader ----------


def test_loader_flat_format_unchanged(tmp_path):
    path = _write(tmp_path, "r.json", {"accuracy": 90.0})
    data = load_results_file(path)
    assert data.scores == {"accuracy": 90.0}
    assert data.per_metric == {}
    assert data.totals.cost_usd is None
    assert load_results(path) == {"accuracy": 90.0}


def test_loader_object_format_and_totals(tmp_path):
    path = _write(
        tmp_path,
        "r.json",
        {
            "cost_usd": 4.20,
            "latency_ms": 18200,
            "accuracy": {"score": 90.0, "cost_usd": 1.5, "latency_ms": 8000},
            "safety": {"score": 97.0},
        },
    )
    data = load_results_file(path)
    assert data.scores == {"accuracy": 90.0, "safety": 97.0}
    assert "cost_usd" not in data.scores  # reserved keys are not metrics
    assert data.totals.cost_usd == 4.20
    assert data.totals.latency_ms == 18200
    assert data.per_metric["accuracy"].cost_usd == 1.5
    assert "safety" not in data.per_metric  # no resource data recorded


def test_loader_rejects_object_without_score(tmp_path):
    path = _write(tmp_path, "r.json", {"accuracy": {"cost_usd": 1.0}})
    with pytest.raises(ValueError):
        load_results_file(path)


def test_loader_rejects_unknown_metric_field(tmp_path):
    path = _write(tmp_path, "r.json", {"accuracy": {"score": 1.0, "tokens": 5}})
    with pytest.raises(ValueError):
        load_results_file(path)


def test_loader_rejects_non_numeric_cost(tmp_path):
    path = _write(tmp_path, "r.json", {"accuracy": {"score": 1.0, "cost_usd": "cheap"}})
    with pytest.raises(ValueError):
        load_results_file(path)


# ---------- comparison and rendering ----------


def _pair(cost_b=1.00, cost_c=1.20, lat_b=1000.0, lat_c=1050.0):
    base = {"accuracy": {"score": 90.0, "cost_usd": cost_b, "latency_ms": lat_b}}
    cur = {"accuracy": {"score": 90.0, "cost_usd": cost_c, "latency_ms": lat_c}}
    from evalgate.compare import ResultsData, MetricStats

    def to_data(d):
        return ResultsData(
            scores={k: v["score"] for k, v in d.items()},
            per_metric={
                k: MetricStats(cost_usd=v["cost_usd"], latency_ms=v["latency_ms"])
                for k, v in d.items()
            },
        )

    return to_data(base), to_data(cur)


def test_no_resource_data_no_columns():
    result = compare({"accuracy": 90.0}, {"accuracy": 89.0})
    md = render_markdown(result)
    assert "Cost Δ" not in md
    assert "Latency Δ" not in md
    assert not result.has_cost_data
    assert by_name(result)["accuracy"].cost_status == R_NA


def test_cost_increase_past_threshold_warns_but_passes():
    base, cur = _pair(cost_c=1.20)  # +$0.20 over the $0.05 default
    result = compare(base, cur)
    assert result.passed
    r = by_name(result)["accuracy"]
    assert r.cost_status == R_WARN
    assert r.cost_delta == pytest.approx(0.20)
    assert result.warnings and "accuracy cost" in result.warnings[0]
    md = render_markdown(result)
    assert "Cost Δ" in md
    assert "+$0.20 (warn)" in md
    assert "**Gate: PASS.**" in md
    assert "Warnings (not gating)" in md


def test_small_increases_within_tolerance_are_ok():
    base, cur = _pair(cost_c=1.03, lat_c=1090.0)  # +$0.03, +90 ms
    result = compare(base, cur)
    r = by_name(result)["accuracy"]
    assert r.cost_status == R_OK
    assert r.latency_status == R_OK
    assert result.warnings == []


def test_latency_increase_warns():
    base, cur = _pair(cost_c=1.00, lat_c=1500.0)  # +500 ms over the 100 default
    result = compare(base, cur)
    r = by_name(result)["accuracy"]
    assert r.latency_status == R_WARN
    assert "+500 ms (warn)" in render_markdown(result)


def test_per_metric_cost_threshold_override():
    base, cur = _pair(cost_c=1.20)
    result = compare(base, cur, cost_thresholds={"accuracy": 0.50})
    assert by_name(result)["accuracy"].cost_status == R_OK
    result = compare(base, cur, cost_thresholds={"accuracy": 0.10})
    assert by_name(result)["accuracy"].cost_status == R_WARN


def test_gating_promotes_resource_regression_to_failure():
    base, cur = _pair(cost_c=1.20)
    result = compare(base, cur, gate_cost_latency=True)
    assert not result.passed
    r = by_name(result)["accuracy"]
    assert r.cost_status == R_FAIL
    assert result.resource_failures
    md = render_markdown(result)
    assert "**Gate: FAIL.**" in md
    assert "Cost/latency regressions past their gating thresholds" in md
    assert "| accuracy | 90.00 | 90.00 | +0.00 | +$0.20 (fail) |" in md


def test_one_sided_resource_data_is_not_judged(tmp_path):
    base = _write(
        tmp_path, "b.json", {"accuracy": {"score": 90.0, "cost_usd": 1.0}}
    )
    cur = _write(tmp_path, "c.json", {"accuracy": 90.0})
    result = compare(load_results_file(base), load_results_file(cur))
    r = by_name(result)["accuracy"]
    assert r.cost_delta is None
    assert r.cost_status == R_NA
    assert not result.has_cost_data
    assert result.passed


def test_totals_warn_and_render(tmp_path):
    base = _write(
        tmp_path,
        "b.json",
        {"cost_usd": 4.00, "latency_ms": 10000, "accuracy": 90.0},
    )
    cur = _write(
        tmp_path,
        "c.json",
        {"cost_usd": 4.40, "latency_ms": 10100, "accuracy": 90.0},
    )
    result = compare(load_results_file(base), load_results_file(cur))
    assert result.total_cost_delta == pytest.approx(0.40)
    assert result.total_cost_status == R_WARN
    assert result.total_latency_status == R_OK  # exactly at threshold is not past it
    assert result.passed
    md = render_markdown(result)
    assert "**Totals:** cost $4.00 → $4.40 (Δ +$0.40, warn)" in md
    assert "total cost +$0.40" in md


def test_totals_gating_fails_the_gate(tmp_path):
    base = _write(tmp_path, "b.json", {"cost_usd": 4.00, "accuracy": 90.0})
    cur = _write(tmp_path, "c.json", {"cost_usd": 4.40, "accuracy": 90.0})
    result = compare(
        load_results_file(base), load_results_file(cur), gate_cost_latency=True
    )
    assert not result.passed
    assert result.totals_failed


def test_negative_cost_threshold_rejected():
    with pytest.raises(ValueError):
        compare({"a": 1.0}, {"a": 1.0}, cost_threshold=-1.0)


# ---------- CLI ----------


def test_cli_gating_flag_changes_exit_code(tmp_path):
    base = _write(
        tmp_path,
        "b.json",
        {"accuracy": {"score": 90.0, "cost_usd": 1.0, "latency_ms": 1000}},
    )
    cur = _write(
        tmp_path,
        "c.json",
        {"accuracy": {"score": 90.0, "cost_usd": 1.4, "latency_ms": 1000}},
    )
    assert main(["compare", str(base), str(cur)]) == 0  # warning only
    assert main(["compare", str(base), str(cur), "--gate-cost-latency"]) == 1


def test_cli_cost_threshold_flag(tmp_path, capsys):
    base = _write(
        tmp_path, "b.json", {"accuracy": {"score": 90.0, "cost_usd": 1.0}}
    )
    cur = _write(
        tmp_path, "c.json", {"accuracy": {"score": 90.0, "cost_usd": 1.4}}
    )
    assert main(["compare", str(base), str(cur), "--cost-threshold", "1.0"]) == 0
    out = capsys.readouterr().out
    assert "(warn)" not in out
