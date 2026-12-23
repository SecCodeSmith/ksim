"""Tests for Holm-Bonferroni correction in ksim.analysis (openspec change
add-holm-correction-and-fix-docs)."""

import copy
import json
from pathlib import Path

import ksim.analysis.__main__ as analysis_cli
import pytest
from ksim.analysis import leaderboard, stats


def _summary(p_value: float) -> leaderboard.MetricSummary:
    return leaderboard.MetricSummary(
        interval=stats.Interval(mean=2.0, low=1.0, high=3.0), normalized=0.8, p_value=p_value
    )


def _row(scenario: str, policy: str, p_values: dict[str, float]) -> leaderboard.PolicyRow:
    metrics = {name: _summary(p) for name, p in p_values.items()}
    return leaderboard.PolicyRow(scenario=scenario, policy=policy, seeds=10, metrics=metrics)


def _p_values(rows) -> dict[tuple[str, str, str], float]:
    return {
        (row.scenario, row.policy, metric): summary.p_value
        for row in rows
        for metric, summary in row.metrics.items()
    }


class TestHolmAdjust:
    """holm_adjust: Holm (1979) step-down, multiplying the i-th smallest p by (m - i + 1) and
    taking a running maximum, capped at 1."""

    def test_hand_computed_example_adjusts_in_input_order(self):
        """[0.01, 0.04, 0.03] adjusts to [0.03, 0.06, 0.06]."""
        assert stats.holm_adjust([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])

    def test_returns_a_list(self):
        """holm_adjust returns a list, not a tuple or array."""
        assert isinstance(stats.holm_adjust([0.01, 0.04]), list)

    def test_output_positions_follow_input_positions(self):
        """[0.04, 0.01] adjusts to [0.04, 0.02]: each value stays at its input position."""
        assert stats.holm_adjust([0.04, 0.01]) == pytest.approx([0.04, 0.02])

    def test_adjusted_values_are_capped_at_one(self):
        """[0.6, 0.5] adjusts to [1.0, 1.0] (2 * 0.5 = 1.0 and the running maximum)."""
        assert stats.holm_adjust([0.6, 0.5]) == pytest.approx([1.0, 1.0])

    def test_empty_input_returns_empty_list(self):
        """No p-values give an empty list."""
        assert stats.holm_adjust([]) == []

    def test_single_value_is_unchanged(self):
        """A family of one test keeps its p-value."""
        assert stats.holm_adjust([0.02]) == pytest.approx([0.02])

    def test_tied_values_share_the_running_maximum(self):
        """[0.02, 0.01, 0.02] adjusts to [0.04, 0.03, 0.04]."""
        assert stats.holm_adjust([0.02, 0.01, 0.02]) == pytest.approx([0.04, 0.03, 0.04])


class TestApplyHolmFamily:
    """apply_holm: the family is every non-baseline policy-by-metric test of one scenario."""

    def test_family_is_non_baseline_metrics_the_baseline_has(self):
        """p-values 0.01, 0.04, 0.03 adjust to 0.03, 0.06, 0.06; the baseline row and metric c,
        which the baseline lacks, are not counted."""
        rows = [
            _row("s1", "k8s", {"a": 1.0, "b": 1.0}),
            _row("s1", "p1", {"a": 0.01, "b": 0.04, "c": 1.0}),
            _row("s1", "p2", {"a": 0.03}),
        ]
        adjusted = _p_values(leaderboard.apply_holm(rows, "k8s"))
        assert adjusted[("s1", "p1", "a")] == pytest.approx(0.03)
        assert adjusted[("s1", "p1", "b")] == pytest.approx(0.06)
        assert adjusted[("s1", "p2", "a")] == pytest.approx(0.06)

    def test_baseline_row_is_excluded_from_family(self):
        """Baseline p-values of 1.0 are not counted: [0.01, 0.04] adjusts to [0.02, 0.04]."""
        rows = [
            _row("s1", "k8s", {"a": 1.0, "b": 1.0}),
            _row("s1", "p1", {"a": 0.01, "b": 0.04}),
        ]
        adjusted = _p_values(leaderboard.apply_holm(rows, "k8s"))
        assert adjusted[("s1", "p1", "a")] == pytest.approx(0.02)
        assert adjusted[("s1", "p1", "b")] == pytest.approx(0.04)

    def test_metric_missing_from_baseline_is_excluded_from_family(self):
        """A policy-only metric is neither counted in the family size nor adjusted."""
        rows = [
            _row("s1", "k8s", {"a": 1.0}),
            _row("s1", "p1", {"a": 0.01, "b": 1.0}),
            _row("s1", "p2", {"a": 0.04}),
        ]
        adjusted = _p_values(leaderboard.apply_holm(rows, "k8s"))
        assert adjusted[("s1", "p1", "a")] == pytest.approx(0.02)
        assert adjusted[("s1", "p2", "a")] == pytest.approx(0.04)
        assert adjusted[("s1", "p1", "b")] == pytest.approx(1.0)

    def test_scenarios_form_separate_families(self):
        """A single test in scenario s2 keeps its p-value although s1 has three tests."""
        rows = [
            _row("s1", "k8s", {"a": 1.0, "b": 1.0}),
            _row("s1", "p1", {"a": 0.01, "b": 0.04}),
            _row("s1", "p2", {"a": 0.03}),
            _row("s2", "k8s", {"a": 1.0}),
            _row("s2", "p1", {"a": 0.04}),
        ]
        adjusted = _p_values(leaderboard.apply_holm(rows, "k8s"))
        assert adjusted[("s2", "p1", "a")] == pytest.approx(0.04)
        assert adjusted[("s1", "p1", "a")] == pytest.approx(0.03)

    def test_intervals_and_normalized_values_are_unchanged(self):
        """Only p_value changes; interval and normalized values are copied through."""
        rows = [
            _row("s1", "k8s", {"a": 1.0}),
            _row("s1", "p1", {"a": 0.01}),
        ]
        adjusted = leaderboard.apply_holm(rows, "k8s")
        for before, after in zip(rows, adjusted, strict=True):
            for metric, summary in before.metrics.items():
                assert after.metrics[metric].interval == summary.interval
                assert after.metrics[metric].normalized == summary.normalized

    def test_input_rows_are_not_mutated(self):
        """apply_holm returns new rows and leaves the input p-values as they were."""
        rows = [
            _row("s1", "k8s", {"a": 1.0, "b": 1.0}),
            _row("s1", "p1", {"a": 0.01, "b": 0.04}),
        ]
        snapshot = copy.deepcopy(rows)
        adjusted = leaderboard.apply_holm(rows, "k8s")
        assert rows == snapshot
        assert all(new is not old for new, old in zip(adjusted, rows, strict=True))

    def test_rows_keep_their_order(self):
        """Output rows are in the same (scenario, policy) order as the input."""
        rows = [
            _row("s1", "k8s", {"a": 1.0}),
            _row("s1", "p1", {"a": 0.01}),
            _row("s1", "p2", {"a": 0.04}),
        ]
        adjusted = leaderboard.apply_holm(rows, "k8s")
        assert [(r.scenario, r.policy) for r in adjusted] == [(r.scenario, r.policy) for r in rows]


def _write_consistent_reports(
    directory: Path, policies: list[str], metrics: list[str], seeds: int = 10
) -> None:
    """Baseline k8s is 10.0 on every seed; each policy is above it by 1.0 + 0.1 * seed, so the
    paired Wilcoxon exact two-sided p-value is 2 / 2**10 = 0.001953125 for every metric."""
    lines = []
    for seed in range(seeds):
        lines.append(_report("k8s", seed, {m: 10.0 for m in metrics}))
        for policy in policies:
            lines.append(_report(policy, seed, {m: 11.0 + 0.1 * seed for m in metrics}))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "tiny.jsonl").write_text("\n".join(lines) + "\n")


def _report(policy: str, seed: int, metrics: dict[str, float]) -> str:
    return json.dumps({"scenario": "tiny", "policy": policy, "seed": seed, "metrics": metrics})


def _metric_names(count: int) -> list[str]:
    return [f"m{index:02d}" for index in range(count)]


class TestHolmCli:
    """python -m ksim.analysis --correction {none,holm}."""

    def test_default_output_stars_consistently_positive_cells(self, tmp_path, capsys):
        """Without a correction flag, a p of 0.00195 is starred."""
        _write_consistent_reports(tmp_path, ["p1", "p2"], _metric_names(13))
        assert analysis_cli.main([str(tmp_path), "--baseline", "k8s"]) == 0
        assert "*" in capsys.readouterr().out

    def test_holm_removes_stars_when_family_has_26_tests(self, tmp_path, capsys):
        """26 tests of p = 0.00195 give adjusted 0.0508 >= 0.05, so no cell is starred."""
        _write_consistent_reports(tmp_path, ["p1", "p2"], _metric_names(13))
        exit_code = analysis_cli.main([str(tmp_path), "--baseline", "k8s", "--correction", "holm"])
        assert exit_code == 0
        assert "*" not in capsys.readouterr().out

    def test_holm_keeps_stars_when_family_has_25_tests(self, tmp_path, capsys):
        """25 tests of p = 0.00195 give adjusted 0.0488 < 0.05, so the cells keep their stars."""
        _write_consistent_reports(tmp_path, ["p1"], _metric_names(25))
        exit_code = analysis_cli.main([str(tmp_path), "--baseline", "k8s", "--correction", "holm"])
        assert exit_code == 0
        assert "*" in capsys.readouterr().out

    def test_holm_family_includes_metrics_hidden_by_metrics_flag(self, tmp_path, capsys):
        """The 26-test family still counts when --metrics shows only one column."""
        _write_consistent_reports(tmp_path, ["p1"], _metric_names(26))
        exit_code = analysis_cli.main(
            [str(tmp_path), "--baseline", "k8s", "--metrics", "m00", "--correction", "holm"]
        )
        output = capsys.readouterr().out
        assert exit_code == 0
        assert "m00" in output
        assert "*" not in output

    def test_omitted_correction_output_is_identical_to_none(self, tmp_path, capsys):
        """No --correction flag prints exactly what --correction none prints."""
        _write_consistent_reports(tmp_path, ["p1", "p2"], _metric_names(13))
        analysis_cli.main([str(tmp_path), "--baseline", "k8s"])
        omitted = capsys.readouterr().out
        analysis_cli.main([str(tmp_path), "--baseline", "k8s", "--correction", "none"])
        explicit = capsys.readouterr().out
        assert omitted == explicit

    def test_unknown_correction_value_is_rejected_by_argparse(self, tmp_path, capsys):
        """--correction bonferroni exits with status 2 and argparse's invalid-choice message."""
        _write_consistent_reports(tmp_path, ["p1"], _metric_names(3))
        with pytest.raises(SystemExit) as excinfo:
            analysis_cli.main([str(tmp_path), "--baseline", "k8s", "--correction", "bonferroni"])
        assert excinfo.value.code == 2
        assert "invalid choice: 'bonferroni'" in capsys.readouterr().err


def test_only_the_cell_with_adjusted_p_below_the_level_is_starred():
    """Raw p-values 0.01, 0.04 and 0.03 star three cells; after Holm only the first keeps it."""
    interval = stats.Interval(mean=2.0, low=2.0, high=2.0)

    def row(policy: str, p_values: list[float]) -> leaderboard.PolicyRow:
        metrics = {
            name: leaderboard.MetricSummary(interval=interval, normalized=1.0, p_value=p_value)
            for name, p_value in zip("abc", p_values, strict=True)
        }
        return leaderboard.PolicyRow(scenario="s", policy=policy, seeds=10, metrics=metrics)

    rows = [row("k8s", [1.0, 1.0, 1.0]), row("p", [0.01, 0.04, 0.03])]

    def stars(shown: list[leaderboard.PolicyRow]) -> list[bool]:
        table = leaderboard.render_markdown(shown, ["a", "b", "c"])
        cells = table.splitlines()[-1].split("|")[3:-1]
        return [cell.strip().endswith("*") for cell in cells]

    assert stars(rows) == [True, True, True]
    assert stars(leaderboard.apply_holm(rows, "k8s")) == [True, False, False]
