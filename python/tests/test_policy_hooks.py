"""Tests for the policy hooks (`reset(seed)`, `episode_metrics()`) in ksim.evaluate and their
rendering in ksim.analysis (openspec change add-stateful-policy-hooks)."""

import json
import re
from pathlib import Path

import ksim._native as native
import ksim.evaluate as evaluate_module
import numpy as np
import pytest
from ksim.analysis.__main__ import main
from ksim.evaluate import evaluate, write_reports
from ksim.gym import EnvOptions

FIXTURES_DIR = Path(__file__).parent / "fixtures"
TINY_SCENARIO = FIXTURES_DIR / "scenarios" / "tiny.toml"
SEEDS = [3, 4, 5]

Event = tuple[str, int | None]


def _zero_delta(observation: np.ndarray) -> np.ndarray:
    return np.full(2, 3, dtype=np.uint32)


class RecordingPolicy:
    """Policy with both hooks that logs each hook call in order."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def reset(self, seed: int) -> None:
        self.events.append(("reset", seed))

    def __call__(self, observation: np.ndarray) -> np.ndarray:
        self.events.append(("call", None))
        return _zero_delta(observation)

    def episode_metrics(self) -> dict[str, float]:
        self.events.append(("metrics", None))
        return {"inference_ms_mean": 4.2}


class CallOnlyPolicy:
    def __call__(self, observation: np.ndarray) -> np.ndarray:
        return _zero_delta(observation)


class ResetOnlyPolicy:
    def __init__(self) -> None:
        self.reset_seeds: list[int] = []

    def reset(self, seed: int) -> None:
        self.reset_seeds.append(seed)

    def __call__(self, observation: np.ndarray) -> np.ndarray:
        return _zero_delta(observation)


class MetricsOnlyPolicy:
    def __call__(self, observation: np.ndarray) -> np.ndarray:
        return _zero_delta(observation)

    def episode_metrics(self) -> dict[str, float]:
        return {"inference_ms_mean": 4.2}


class CollidingPolicy:
    def __call__(self, observation: np.ndarray) -> np.ndarray:
        return _zero_delta(observation)

    def episode_metrics(self) -> dict[str, float]:
        return {"x": 2.0}


class _CollidingEnv:
    """Stand-in native env whose simulator metrics already hold `policy_x`."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def reset(self, seed: int) -> np.ndarray:
        return np.zeros(2, dtype=np.float32)

    def step(self, action: np.ndarray) -> tuple[np.ndarray, float, bool, bool]:
        return np.zeros(2, dtype=np.float32), 0.0, False, True

    def episode_metrics(self) -> dict[str, float]:
        return {"policy_x": 1.0}


def _native_zero_delta_metrics(seed: int) -> dict[str, float]:
    env = native.KsimEnv(str(TINY_SCENARIO), **EnvOptions.kwargs(None))
    env.reset(seed)
    truncated = False
    while not truncated:
        _observation, _, _, truncated = env.step(np.full(2, 3, dtype=np.uint32))
    return env.episode_metrics()


def _split_episodes(events: list[Event]) -> list[list[Event]]:
    """Each episode ends at its metrics read; reset events are not part of the episode body."""
    episodes: list[list[Event]] = []
    current: list[Event] = []
    for event in events:
        if event[0] == "reset":
            continue
        current.append(event)
        if event[0] == "metrics":
            episodes.append(current)
            current = []
    return episodes


class TestResetHook:
    """evaluate calls policy.reset(seed) once per episode, before the first policy call."""

    def test_reset_called_with_each_seed_in_order(self):
        """Seeds [3, 4, 5] reset the policy as 3, 4, 5."""
        policy = RecordingPolicy()
        evaluate(TINY_SCENARIO, policy, "recording", seeds=SEEDS)
        resets = [event for event in policy.events if event[0] == "reset"]
        assert resets == [("reset", 3), ("reset", 4), ("reset", 5)]

    def test_each_reset_is_immediately_followed_by_a_policy_call(self):
        """Every reset is followed by a policy call, and no call precedes the first reset."""
        policy = RecordingPolicy()
        evaluate(TINY_SCENARIO, policy, "recording", seeds=SEEDS)
        assert policy.events[0] == ("reset", 3)
        for index, event in enumerate(policy.events):
            if event[0] == "reset":
                assert policy.events[index + 1] == ("call", None)

    def test_policy_with_only_reset_is_evaluated_for_each_seed(self):
        """A policy with only reset(seed) runs and sees each seed once."""
        policy = ResetOnlyPolicy()
        reports = evaluate(TINY_SCENARIO, policy, "reset_only", seeds=SEEDS)
        assert policy.reset_seeds == SEEDS
        assert len(reports) == len(SEEDS)


class TestEpisodeMetricsHook:
    """evaluate adds policy.episode_metrics() under the policy_ prefix."""

    def test_policy_metric_reported_with_prefix(self):
        """{"inference_ms_mean": 4.2} appears as metrics["policy_inference_ms_mean"]."""
        reports = evaluate(TINY_SCENARIO, MetricsOnlyPolicy(), "reporting", seeds=[1])
        assert reports[0]["metrics"]["policy_inference_ms_mean"] == 4.2

    def test_simulator_metrics_unchanged_by_policy_metrics(self):
        """Removing policy_ keys leaves exactly the native simulator metrics."""
        reports = evaluate(TINY_SCENARIO, MetricsOnlyPolicy(), "reporting", seeds=[1])
        simulator_metrics = {
            key: value
            for key, value in reports[0]["metrics"].items()
            if not key.startswith("policy_")
        }
        assert simulator_metrics == _native_zero_delta_metrics(1)

    def test_episode_metrics_read_once_after_last_policy_call_per_episode(self):
        """Each episode is policy calls followed by exactly one metrics read."""
        policy = RecordingPolicy()
        evaluate(TINY_SCENARIO, policy, "recording", seeds=SEEDS)
        episodes = _split_episodes(policy.events)
        assert len(episodes) == len(SEEDS)
        for episode in episodes:
            assert episode[-1] == ("metrics", None)
            assert episode[1:-1]
            assert all(event == ("call", None) for event in episode[1:-1])

    def test_policy_with_only_episode_metrics_is_evaluated(self):
        """A policy with only episode_metrics() reports its metric."""
        reports = evaluate(TINY_SCENARIO, MetricsOnlyPolicy(), "metrics_only", seeds=[1])
        assert reports[0]["metrics"]["policy_inference_ms_mean"] == 4.2

    def test_policy_without_hooks_adds_no_policy_keys(self):
        """A policy object without hooks adds no policy_ keys."""
        reports = evaluate(TINY_SCENARIO, CallOnlyPolicy(), "call_only", seeds=[1])
        assert not any(key.startswith("policy_") for key in reports[0]["metrics"])

    def test_policy_metric_colliding_with_simulator_metric_raises(self, monkeypatch):
        """Policy metric x collides with the simulator metric policy_x and raises ValueError."""
        monkeypatch.setattr(native, "KsimEnv", _CollidingEnv)
        with pytest.raises(ValueError, match="policy_x"):
            evaluate(TINY_SCENARIO, CollidingPolicy(), "colliding", seeds=[1])


class TestPlainFunctionParity:
    """A plain function is a policy with no hooks and reproduces the pre-change reports."""

    def test_plain_function_reports_equal_policy_object_without_hooks(self):
        """Plain function and hook-free policy object give identical reports."""
        as_function = evaluate(TINY_SCENARIO, _zero_delta, "same", seeds=[1, 2])
        as_object = evaluate(TINY_SCENARIO, CallOnlyPolicy(), "same", seeds=[1, 2])
        assert as_function == as_object

    def test_plain_function_jsonl_contains_exactly_simulator_metric_keys(self, tmp_path):
        """write_reports for a plain function writes the simulator keys and no policy_ key."""
        reports = evaluate(TINY_SCENARIO, _zero_delta, "plain", seeds=[1])
        path = write_reports(reports, tmp_path)
        line = json.loads(path.read_text().splitlines()[0])
        assert set(line["metrics"]) == set(_native_zero_delta_metrics(1))
        assert not any(key.startswith("policy_") for key in line["metrics"])

    def test_zero_delta_plain_function_matches_native_env_byte_for_byte(self):
        """Zero-delta actions reproduce native KsimEnv episode metrics byte for byte."""
        reports = evaluate(TINY_SCENARIO, _zero_delta, "ca", seeds=[1])
        evaluated = json.dumps(reports[0]["metrics"], sort_keys=True)
        native_metrics = json.dumps(_native_zero_delta_metrics(1), sort_keys=True)
        assert evaluated == native_metrics


class TestHookProtocols:
    """ResettablePolicy and MetricReportingPolicy are runtime-checkable single-method protocols."""

    def test_resettable_policy_matches_objects_with_reset(self):
        """isinstance is True for objects with reset and False without it."""
        resettable = evaluate_module.ResettablePolicy
        assert isinstance(RecordingPolicy(), resettable)
        assert isinstance(ResetOnlyPolicy(), resettable)
        assert not isinstance(CallOnlyPolicy(), resettable)
        assert not isinstance(MetricsOnlyPolicy(), resettable)

    def test_metric_reporting_policy_matches_objects_with_episode_metrics(self):
        """isinstance is True for objects with episode_metrics and False without it."""
        reporting = evaluate_module.MetricReportingPolicy
        assert isinstance(MetricsOnlyPolicy(), reporting)
        assert isinstance(RecordingPolicy(), reporting)
        assert not isinstance(CallOnlyPolicy(), reporting)
        assert not isinstance(ResetOnlyPolicy(), reporting)

    def test_plain_function_is_neither_protocol(self):
        """A plain function is an instance of neither protocol."""
        assert not isinstance(_zero_delta, evaluate_module.ResettablePolicy)
        assert not isinstance(_zero_delta, evaluate_module.MetricReportingPolicy)


class TestLeaderboardRendersPolicyMetrics:
    """The leaderboard shows policy_ metrics, leaves the cell blank for a policy without
    one, and drops the normalised part and stars for a metric the baseline lacks."""

    def _render(self, tmp_path, capsys) -> tuple[int, str]:
        write_reports(evaluate(TINY_SCENARIO, _zero_delta, "k8s", seeds=range(3)), tmp_path)
        write_reports(evaluate(TINY_SCENARIO, MetricsOnlyPolicy(), "ksp", seeds=range(3)), tmp_path)
        exit_code = main([str(tmp_path), "--baseline", "k8s"])
        return exit_code, capsys.readouterr().out

    @staticmethod
    def _cells_by_policy(output: str) -> dict[str, dict[str, str]]:
        table = [line for line in output.splitlines() if line.startswith("|")]
        header = [cell.strip() for cell in table[0].split("|")[1:-1]]
        rows = {}
        for line in table[2:]:
            cells = [cell.strip() for cell in line.split("|")[1:-1]]
            rows[cells[0]] = dict(zip(header[2:], cells[2:], strict=True))
        return rows

    def test_main_exits_zero_when_baseline_lacks_a_policy_metric(self, tmp_path, capsys):
        """A policy_ metric only one policy reports does not fail the leaderboard."""
        exit_code, _ = self._render(tmp_path, capsys)
        assert exit_code == 0

    def test_baseline_cell_for_policy_metric_is_blank(self, tmp_path, capsys):
        """The baseline cell for policy_inference_ms_mean is empty, not '-'."""
        _, output = self._render(tmp_path, capsys)
        assert self._cells_by_policy(output)["k8s"]["policy_inference_ms_mean"] == ""

    def test_policy_cell_for_policy_metric_has_no_ratio_star_inf_or_nan(self, tmp_path, capsys):
        """The reporting policy's cell is `mean [low, high]` with no x-ratio, inf, nan or star."""
        _, output = self._render(tmp_path, capsys)
        cell = self._cells_by_policy(output)["ksp"]["policy_inference_ms_mean"]
        assert re.fullmatch(r"4\.2 \[4\.2, 4\.2\]", cell)
        assert "*" not in output
        assert "xinf" not in output
        assert "xnan" not in output
