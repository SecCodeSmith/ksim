"""Tests for the `--image-pull` flag of the scenario generator (`[latency]` table)."""

import tomllib
import typing

import numpy as np
from ksim.datasets.__main__ import main
from ksim.datasets.ksimtrace import ServiceSeries, write
from ksim.datasets.scenario import ScenarioOptions


def _write_trace(tmp_path):
    trace_path = tmp_path / "data" / "test.ksimtrace"
    series = [
        ServiceSeries(
            name="svc1",
            request_rate=np.array([100.0] * 5, dtype=np.float32),
            cpu_millis=np.array([500.0] * 5, dtype=np.float32),
            memory_bytes=np.array([512 * 1024 * 1024] * 5, dtype=np.float32),
        )
    ]
    write(trace_path, 15, series)
    return trace_path


def _generate(tmp_path, *extra_args):
    trace_path = _write_trace(tmp_path)
    output_path = tmp_path / "scenarios" / "test.toml"
    result = main(
        ["scenario", "--trace", str(trace_path), "--output", str(output_path), *extra_args]
    )
    return result, output_path


class TestImagePullFlag:
    """Test the scenario subcommand's `--image-pull` flag."""

    def test_image_pull_flag_writes_latency_table_with_image_pull_only(self, tmp_path):
        """scenario --image-pull 60 writes [latency] with image_pull_s = 60 and no other key."""
        result, output_path = _generate(tmp_path, "--image-pull", "60")

        assert result == 0
        parsed = tomllib.loads(output_path.read_text(encoding="utf-8"))
        assert parsed["latency"] == {"image_pull_s": 60}

    def test_omitted_image_pull_flag_writes_no_latency_table(self, tmp_path):
        """scenario without --image-pull writes no [latency] table."""
        result, output_path = _generate(tmp_path)

        assert result == 0
        parsed = tomllib.loads(output_path.read_text(encoding="utf-8"))
        assert "latency" not in parsed

    def test_image_pull_zero_is_accepted_and_written(self, tmp_path):
        """scenario --image-pull 0 succeeds and writes image_pull_s = 0."""
        result, output_path = _generate(tmp_path, "--image-pull", "0")

        assert result == 0
        parsed = tomllib.loads(output_path.read_text(encoding="utf-8"))
        assert parsed["latency"] == {"image_pull_s": 0}

    def test_negative_image_pull_returns_usage_error(self, tmp_path):
        """scenario --image-pull -1 returns exit code 2 with no latency table written."""
        result, output_path = _generate(tmp_path, "--image-pull", "-1")

        assert result == 2
        assert not output_path.exists()


class TestImagePullOption:
    """Test the ScenarioOptions field that backs the flag."""

    def test_image_pull_field_is_optional_int_defaulting_to_none(self):
        """ScenarioOptions.image_pull_s is `int | None` and defaults to None."""
        hints = typing.get_type_hints(ScenarioOptions)

        assert hints["image_pull_s"] == int | None
        assert ScenarioOptions().image_pull_s is None
