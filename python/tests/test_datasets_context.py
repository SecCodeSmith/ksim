"""Tests for `convert --context-ticks`, `scenario --start-s` and `ksim.datasets.context`."""

import json
import tempfile
import tomllib
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from ksim.datasets import alibaba2018
from ksim.datasets.__main__ import main
from ksim.datasets.ksimtrace import ServiceSeries, read, write
from ksim.datasets.normalize import SPLITS, to_series, top_services
from ksim.datasets.scenario import ScenarioOptions, render

DAY = 86_400
TICK = 3_600
VALIDATION_START = 5 * DAY
TEST_START = 6 * DAY
COLUMNS = ("request_rate", "cpu_millis", "memory_bytes")
MEMORY_BYTES = float(2**30)
SYNTHETIC_SCENARIO = Path(__file__).resolve().parents[2] / "scenarios" / "synthetic_step.toml"


def _context(scenario: str | Path) -> tuple[list[str], np.ndarray]:
    # Imported at call time so each test fails on its own until `context` exists.
    from ksim.datasets import context  # noqa: PLC0415

    return context(scenario)


def _at(split_start: int, hour: int) -> int:
    return split_start + hour * TICK


def _mixed_samples() -> dict[str, list[tuple[int, int]]]:
    return {
        "steady": [(_at(VALIDATION_START, h), 10 + h) for h in range(24)]
        + [(_at(TEST_START, h), 40) for h in range(48)],
        "newcomer": [(_at(TEST_START, h), 5) for h in range(2, 48)],
        "ctxonly": [(_at(VALIDATION_START, h), 95) for h in range(24)],
    }


def _stale_samples() -> dict[str, list[tuple[int, int]]]:
    return {
        "steady": [(_at(VALIDATION_START, 2), 30)] + [(_at(TEST_START, h), 40) for h in range(48)],
    }


def _late_test_samples() -> dict[str, list[tuple[int, int]]]:
    return {
        "steady": [(_at(VALIDATION_START, h), 10 + h) for h in range(24)]
        + [(_at(TEST_START, h), 40) for h in range(5, 48)],
    }


def _write_alibaba_inputs(directory: Path, samples: dict[str, list[tuple[int, int]]]) -> Path:
    """One container per service; samples are (time_s, cpu_util_percent) with memory utilisation
    at half the CPU utilisation."""
    directory.mkdir(parents=True, exist_ok=True)
    meta_rows = []
    usage_rows = []
    for service, rows in samples.items():
        container = f"c-{service}"
        meta_rows.append(f"{container},m-{service},0,{service},ok,100,100,100")
        for time_s, cpu_util in rows:
            usage_rows.append(
                f"{container},m-{service},{time_s},{cpu_util},{cpu_util / 2},0,0,0,0,0,0"
            )
    (directory / "container_meta.csv").write_text("\n".join(meta_rows) + "\n")
    (directory / "container_usage.csv").write_text("\n".join(usage_rows) + "\n")
    return directory


def _convert(inputs: Path, output: Path, split: str, *extra: str) -> int:
    return main(
        [
            "convert",
            "--source",
            "alibaba2018",
            "--input",
            str(inputs),
            "--output",
            str(output),
            "--tick",
            str(TICK),
            "--split",
            split,
            *extra,
        ]
    )


def _exit_code(argv: list[str]) -> int:
    try:
        return main(argv)
    except SystemExit as error:
        return int(error.code or 0)


def _by_name(path: Path) -> dict[str, ServiceSeries]:
    return {item.name: item for item in read(path)[1]}


def _names(path: Path) -> list[str]:
    return [item.name for item in read(path)[1]]


def _columns(item: ServiceSeries, window: slice) -> list[np.ndarray]:
    return [getattr(item, column)[window] for column in COLUMNS]


def _assert_columns_match(actual: list[np.ndarray], expected: list[np.ndarray]) -> None:
    for got, want in zip(actual, expected, strict=True):
        np.testing.assert_array_equal(got, want)


def _service(name: str, rate: list[float], cpu: list[float], memory: list[float]) -> ServiceSeries:
    return ServiceSeries(
        name=name,
        request_rate=np.asarray(rate, dtype=np.float32),
        cpu_millis=np.asarray(cpu, dtype=np.float32),
        memory_bytes=np.asarray(memory, dtype=np.float32),
    )


def _rate_service(name: str, rates: list[float]) -> ServiceSeries:
    return _service(name, rates, [10.0 * rate for rate in rates], [100.0 * rate for rate in rates])


class TestConvertContextTicks:
    """Test convert --context-ticks."""

    def test_context_adds_requested_ticks_before_test_split(self, tmp_path):
        """Four context ticks turn the 48-tick test split into a 52-tick file."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        plain = tmp_path / "plain.ksimtrace"
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, plain, "test") == 0
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        assert len(_by_name(plain)["steady"].cpu_millis) == 48
        assert len(_by_name(flagged)["steady"].cpu_millis) == 52

    def test_context_prefix_equals_last_ticks_of_validation_file(self, tmp_path):
        """The first four ticks equal the last four ticks of the validation file, all columns."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        validation = tmp_path / "validation.ksimtrace"
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, validation, "validation") == 0
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        _assert_columns_match(
            _columns(_by_name(flagged)["steady"], slice(0, 4)),
            _columns(_by_name(validation)["steady"], slice(-4, None)),
        )

    def test_context_cpu_matches_hand_computed_utilisation(self, tmp_path):
        """Validation hours 20 to 23 have CPU utilisation 30 to 33; cpu_millis = util * 10
        (cpu_util / 100 * cpu_request 100 * 10, alibaba2018.py)."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        np.testing.assert_allclose(
            _by_name(flagged)["steady"].cpu_millis[:4], [300.0, 310.0, 320.0, 330.0]
        )

    def test_context_suffix_equals_split_without_context(self, tmp_path):
        """Every tick after the context equals the file converted without the flag, all columns."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        plain = tmp_path / "plain.ksimtrace"
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, plain, "test") == 0
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        for name in ("steady", "newcomer"):
            _assert_columns_match(
                _columns(_by_name(flagged)[name], slice(4, None)),
                _columns(_by_name(plain)[name], slice(None)),
            )

    def test_context_forward_fills_from_before_the_context_window(self, tmp_path):
        """A validation sample at hour 2 is forward-filled over the whole validation tail, so
        the four context ticks are all 300 (utilisation 30)."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _stale_samples())
        validation = tmp_path / "validation.ksimtrace"
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, validation, "validation") == 0
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        np.testing.assert_array_equal(
            _by_name(flagged)["steady"].cpu_millis[:4], np.full(4, 300.0, dtype=np.float32)
        )
        _assert_columns_match(
            _columns(_by_name(flagged)["steady"], slice(0, 4)),
            _columns(_by_name(validation)["steady"], slice(-4, None)),
        )

    def test_context_keeps_leading_test_ticks_without_samples_at_zero(self, tmp_path):
        """Test ticks 0 to 4 have no samples, so they stay zero after the context instead of
        taking the context values."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _late_test_samples())
        plain = tmp_path / "plain.ksimtrace"
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, plain, "test") == 0
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        _assert_columns_match(
            _columns(_by_name(flagged)["steady"], slice(4, 9)),
            [np.zeros(5)] * len(COLUMNS),
        )
        _assert_columns_match(
            _columns(_by_name(flagged)["steady"], slice(4, None)),
            _columns(_by_name(plain)["steady"], slice(None)),
        )

    def test_top_services_are_chosen_from_the_split_alone(self, tmp_path):
        """With --top 1 the context-only service (dominant in validation) is not picked."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        plain = tmp_path / "plain.ksimtrace"
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, plain, "test", "--top", "1") == 0
        assert _convert(inputs, flagged, "test", "--top", "1", "--context-ticks", "4") == 0

        assert _names(plain) == ["steady"]
        assert _names(flagged) == ["steady"]
        _assert_columns_match(
            _columns(_by_name(flagged)["steady"], slice(4, None)),
            _columns(_by_name(plain)["steady"], slice(None)),
        )

    def test_service_absent_from_context_has_zeros_there(self, tmp_path):
        """The newcomer has no validation samples, so its context ticks are zero."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        _assert_columns_match(
            _columns(_by_name(flagged)["newcomer"], slice(0, 4)),
            [np.zeros(4)] * len(COLUMNS),
        )

    def test_service_present_only_in_context_is_not_emitted(self, tmp_path):
        """A service with samples only in the context period does not appear, and the service
        order matches the file converted without the flag."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        plain = tmp_path / "plain.ksimtrace"
        flagged = tmp_path / "flagged.ksimtrace"
        assert _convert(inputs, plain, "test") == 0
        assert _convert(inputs, flagged, "test", "--context-ticks", "4") == 0

        assert "ctxonly" not in _names(flagged)
        assert _names(flagged) == _names(plain)

    def test_omitted_and_zero_context_match_the_library_pipeline(self, tmp_path):
        """Without context, and with --context-ticks 0, the file is byte-identical to one built
        from normalize.to_series, top_services and ksimtrace.write."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        omitted = tmp_path / "omitted.ksimtrace"
        zero = tmp_path / "zero.ksimtrace"
        library = tmp_path / "library.ksimtrace"
        assert _convert(inputs, omitted, "test") == 0
        assert _convert(inputs, zero, "test", "--context-ticks", "0") == 0

        frame = alibaba2018.load(inputs / "container_meta.csv", inputs / "container_usage.csv")
        series = top_services(to_series(frame, TICK, SPLITS["alibaba2018"]["test"]), 50)
        write(library, TICK, series)

        assert omitted.read_bytes() == zero.read_bytes() == library.read_bytes()

    def test_context_on_train_split_returns_2_and_names_the_flag(self, tmp_path, capsys):
        """The train split has no preceding data, so the flag is rejected."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        result = _convert(inputs, tmp_path / "out.ksimtrace", "train", "--context-ticks", "4")

        assert result == 2
        assert "--context-ticks" in capsys.readouterr().err

    def test_context_reaching_the_trace_start_is_accepted(self, tmp_path):
        """The validation split starts after 120 hourly ticks, so 120 context ticks begin at the
        trace start and the file has 24 + 120 ticks."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        output = tmp_path / "out.ksimtrace"

        assert _convert(inputs, output, "validation", "--context-ticks", "120") == 0
        assert len(_by_name(output)["steady"].cpu_millis) == 144

    def test_context_beyond_the_trace_start_returns_2(self, tmp_path, capsys):
        """121 context ticks would start before the trace does, so the validation split rejects
        them with exit code 2."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        result = _convert(
            inputs, tmp_path / "out.ksimtrace", "validation", "--context-ticks", "121"
        )

        assert result == 2
        assert "--context-ticks" in capsys.readouterr().err

    def test_negative_context_ticks_exit_with_usage_error(self, tmp_path):
        """Zero context ticks is accepted, while a negative count exits with usage error 2."""
        inputs = _write_alibaba_inputs(tmp_path / "in", _mixed_samples())
        assert _convert(inputs, tmp_path / "zero.ksimtrace", "test", "--context-ticks", "0") == 0
        argv = [
            "convert",
            "--source",
            "alibaba2018",
            "--input",
            str(inputs),
            "--output",
            str(tmp_path / "out.ksimtrace"),
            "--tick",
            str(TICK),
            "--split",
            "test",
            "--context-ticks=-1",
        ]

        assert _exit_code(argv) == 2


def _write_scenario(
    path: Path,
    trace_ref: str,
    services: list[tuple[str, str]],
    start_s: int | None = None,
) -> Path:
    trace_lines = [f"path = {json.dumps(trace_ref)}", "wrap = true"]
    if start_s is not None:
        trace_lines.append(f"start_s = {start_s}")
    service_blocks = [
        f"[[services]]\nname = {json.dumps(name)}\n"
        f'curve = {{ kind = "trace", service = {json.dumps(curve)} }}\n'
        for name, curve in services
    ]
    text = "\n".join(
        [
            'name = "ctx"',
            "duration_s = 120",
            "tick_s = 15",
            "",
            "[trace]",
            *trace_lines,
            "",
            *service_blocks,
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _context_of(
    root: Path, rates: dict[str, list[float]], start_s: int
) -> tuple[list[str], np.ndarray]:

    root.mkdir(parents=True, exist_ok=True)
    write(
        root / "trace.ksimtrace",
        15,
        [_rate_service(name, values) for name, values in rates.items()],
    )
    scenario = _write_scenario(
        root / "scenario.toml",
        "trace.ksimtrace",
        [(name, name) for name in rates],
        start_s=start_s,
    )
    return _context(scenario)


class TestScenarioStartS:
    """Test scenario --start-s and ScenarioOptions.start_s."""

    def test_start_s_is_written_to_the_trace_table(self, tmp_path):
        """The CLI writes start_s into [trace]."""
        trace = tmp_path / "trace.ksimtrace"
        write(trace, 15, [_service("alpha", [1.0] * 20, [10.0] * 20, [MEMORY_BYTES] * 20)])
        output = tmp_path / "scenario.toml"

        assert (
            main(
                [
                    "scenario",
                    "--trace",
                    str(trace),
                    "--output",
                    str(output),
                    "--start-s",
                    "60",
                ]
            )
            == 0
        )
        assert tomllib.loads(output.read_text(encoding="utf-8"))["trace"]["start_s"] == 60

    def test_start_s_line_is_absent_when_not_given(self, tmp_path):
        """Without --start-s the [trace] table has no start_s key."""
        trace = tmp_path / "trace.ksimtrace"
        write(trace, 15, [_service("alpha", [1.0] * 20, [10.0] * 20, [MEMORY_BYTES] * 20)])

        text = render(trace, tmp_path / "scenario.toml", ScenarioOptions())

        assert "start_s" not in tomllib.loads(text)["trace"]

    def test_default_duration_is_trace_length_minus_start(self, tmp_path):
        """A 300 s trace with start_s 60 defaults to duration_s 240."""
        trace = tmp_path / "trace.ksimtrace"
        write(trace, 15, [_service("alpha", [1.0] * 20, [10.0] * 20, [MEMORY_BYTES] * 20)])

        text = render(trace, tmp_path / "scenario.toml", ScenarioOptions(start_s=60))

        assert tomllib.loads(text)["duration_s"] == 240

    def test_explicit_duration_is_kept_with_start_s(self, tmp_path):
        """An explicit duration_s overrides the default when start_s is set."""
        trace = tmp_path / "trace.ksimtrace"
        write(trace, 15, [_service("alpha", [1.0] * 20, [10.0] * 20, [MEMORY_BYTES] * 20)])

        text = render(
            trace, tmp_path / "scenario.toml", ScenarioOptions(start_s=60, duration_s=100)
        )

        assert tomllib.loads(text)["duration_s"] == 100

    def test_sizing_ignores_ticks_before_start(self, tmp_path):
        """Four huge context ticks before start_s 60 leave the generated TOML unchanged apart
        from name, trace path and start_s."""
        huge = 1e9
        normal = [
            _service("alpha", [20.0] * 8, [300.0] * 8, [MEMORY_BYTES] * 8),
            _service("beta", [10.0] * 8, [150.0] * 8, [MEMORY_BYTES / 2] * 8),
        ]
        with_context = [
            _service(
                "alpha",
                [huge] * 4 + [20.0] * 8,
                [huge] * 4 + [300.0] * 8,
                [huge * 1000] * 4 + [MEMORY_BYTES] * 8,
            ),
            _service(
                "beta",
                [huge] * 4 + [10.0] * 8,
                [huge] * 4 + [150.0] * 8,
                [huge * 1000] * 4 + [MEMORY_BYTES / 2] * 8,
            ),
        ]
        trace_with = tmp_path / "with_context.ksimtrace"
        trace_without = tmp_path / "without_context.ksimtrace"
        write(trace_with, 15, with_context)
        write(trace_without, 15, normal)

        started = tomllib.loads(
            render(trace_with, tmp_path / "a.toml", ScenarioOptions(start_s=60))
        )
        plain = tomllib.loads(render(trace_without, tmp_path / "b.toml", ScenarioOptions()))
        for parsed in (started, plain):
            del parsed["name"]
            del parsed["trace"]["path"]
            parsed["trace"].pop("start_s", None)

        assert started == plain

    def test_start_outside_the_trace_returns_2(self, tmp_path):
        """Negative start_s, or start_s at or after the 300 s trace end, is a usage error."""
        trace = tmp_path / "trace.ksimtrace"
        write(trace, 15, [_service("alpha", [1.0] * 20, [10.0] * 20, [MEMORY_BYTES] * 20)])

        for start in ("-1", "300", "600"):
            result = main(
                [
                    "scenario",
                    "--trace",
                    str(trace),
                    "--output",
                    str(tmp_path / f"scenario-{start}.toml"),
                    f"--start-s={start}",
                ]
            )
            assert result == 2, start


class TestContextAccessor:
    """Test ksim.datasets.context."""

    def test_returns_ticks_before_start_for_each_service(self, tmp_path):
        """Tick 15 and start_s 60 give the first four request_rate values per service."""
        context_names, rates = _context_of(
            tmp_path,
            {"alpha": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0], "beta": [11.0] * 8},
            start_s=60,
        )

        assert context_names == ["alpha", "beta"]
        assert rates.shape == (2, 4)
        np.testing.assert_array_equal(rates[0], [1.0, 2.0, 3.0, 4.0])
        np.testing.assert_array_equal(rates[1], [11.0] * 4)

    def test_result_is_float32(self, tmp_path):
        """The array dtype is float32."""
        _, rates = _context_of(tmp_path, {"alpha": [1.0] * 8}, start_s=60)

        assert rates.dtype == np.float32

    def test_rows_follow_scenario_service_order(self, tmp_path):
        """The trace stores beta before alpha, but the scenario lists alpha first."""

        write(
            tmp_path / "trace.ksimtrace",
            15,
            [_rate_service("beta", [9.0] * 8), _rate_service("alpha", [1.0, 2.0, 3.0, 4.0] * 2)],
        )
        scenario = _write_scenario(
            tmp_path / "scenario.toml",
            "trace.ksimtrace",
            [("alpha", "alpha"), ("beta", "beta")],
            start_s=60,
        )

        names, rates = _context(scenario)

        assert names == ["alpha", "beta"]
        np.testing.assert_array_equal(rates[0], [1.0, 2.0, 3.0, 4.0])
        np.testing.assert_array_equal(rates[1], [9.0] * 4)

    def test_names_are_scenario_names_when_curve_service_differs(self, tmp_path):
        """The scenario service 'web' reads the trace column named by its curve, 'alpha'."""

        write(tmp_path / "trace.ksimtrace", 15, [_rate_service("alpha", [1.0, 2.0, 3.0, 4.0] * 2)])
        scenario = _write_scenario(
            tmp_path / "scenario.toml",
            "trace.ksimtrace",
            [("web", "alpha")],
            start_s=60,
        )

        names, rates = _context(scenario)

        assert names == ["web"]
        np.testing.assert_array_equal(rates[0], [1.0, 2.0, 3.0, 4.0])

    def test_start_zero_or_absent_gives_no_ticks(self, tmp_path):
        """start_s of 0 or no start_s gives shape (services, 0)."""

        write(tmp_path / "trace.ksimtrace", 15, [_rate_service("alpha", [1.0] * 8)])
        for start in (0, None):
            scenario = _write_scenario(
                tmp_path / f"scenario-{start}.toml",
                "trace.ksimtrace",
                [("alpha", "alpha")],
                start_s=start,
            )

            names, rates = _context(scenario)

            assert names == ["alpha"]
            assert rates.shape == (1, 0)

    def test_synthetic_scenario_has_no_context_ticks(self):
        """The synthetic scenario has no [trace] table, so every service has zero ticks."""

        names, rates = _context(SYNTHETIC_SCENARIO)

        assert names == ["api", "worker", "cache"]
        assert rates.shape == (3, 0)

    def test_trace_path_resolves_relative_to_scenario_file(self, tmp_path, monkeypatch):
        """A trace path in the scenario's own directory resolves even from another cwd."""

        write(
            tmp_path / "data" / "trace.ksimtrace",
            15,
            [_rate_service("alpha", [1.0, 2.0, 3.0, 4.0] * 2)],
        )
        scenario = _write_scenario(
            tmp_path / "scenarios" / "ctx.toml",
            "../data/trace.ksimtrace",
            [("alpha", "alpha")],
            start_s=60,
        )
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)

        names, rates = _context(scenario)

        assert names == ["alpha"]
        np.testing.assert_array_equal(rates[0], [1.0, 2.0, 3.0, 4.0])

    def test_partial_tick_before_unaligned_start_is_excluded(self, tmp_path):
        """start_s 65 with tick 15 returns four whole ticks; the tick spanning 60 to 75 is out."""

        write(
            tmp_path / "trace.ksimtrace",
            15,
            [_rate_service("alpha", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0])],
        )
        scenario = _write_scenario(
            tmp_path / "scenario.toml", "trace.ksimtrace", [("alpha", "alpha")], start_s=65
        )

        _, rates = _context(scenario)

        assert rates.shape == (1, 4)
        np.testing.assert_array_equal(rates[0], [1.0, 2.0, 3.0, 4.0])

    def test_start_beyond_trace_returns_all_ticks(self, tmp_path):
        """A start_s past the 120 s trace returns every tick without an indexing error."""

        write(
            tmp_path / "trace.ksimtrace",
            15,
            [_rate_service("alpha", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0])],
        )
        scenario = _write_scenario(
            tmp_path / "scenario.toml", "trace.ksimtrace", [("alpha", "alpha")], start_s=10_000
        )

        names, rates = _context(scenario)

        assert names == ["alpha"]
        np.testing.assert_array_equal(rates[0], [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0])

    def test_curve_naming_a_missing_service_raises_value_error(self, tmp_path):
        """A curve whose service is absent from the trace raises ValueError naming it."""

        write(tmp_path / "trace.ksimtrace", 15, [_rate_service("alpha", [1.0] * 8)])
        scenario = _write_scenario(
            tmp_path / "scenario.toml", "trace.ksimtrace", [("ghost", "ghost")], start_s=60
        )

        with pytest.raises(ValueError, match="ghost"):
            _context(scenario)

    def test_accepts_str_and_path(self, tmp_path):
        """The scenario may be given as a str or a Path with the same result."""

        write(tmp_path / "trace.ksimtrace", 15, [_rate_service("alpha", [1.0, 2.0, 3.0, 4.0] * 2)])
        scenario = _write_scenario(
            tmp_path / "scenario.toml", "trace.ksimtrace", [("alpha", "alpha")], start_s=60
        )

        from_path = _context(scenario)
        from_str = _context(str(scenario))

        assert from_str[0] == from_path[0]
        np.testing.assert_array_equal(from_str[1], from_path[1])

    @settings(deadline=None, max_examples=40)
    @given(
        index=st.integers(min_value=4, max_value=7),
        value=st.floats(min_value=0.0, max_value=1e6, allow_nan=False, width=32),
    )
    def test_samples_at_or_after_start_never_change_context(self, index, value):
        """Replacing any sample at time >= 60 s leaves the context unchanged."""
        base = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
        mutated = [*base[:index], value, *base[index + 1 :]]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline_names, baseline = _context_of(root / "base", {"alpha": base}, 60)
            names, rates = _context_of(root / "mutated", {"alpha": mutated}, 60)

        assert names == baseline_names
        np.testing.assert_array_equal(rates, baseline)
