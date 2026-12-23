"""The trace history that precedes a scenario's episode."""

import tomllib
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from ksim.datasets.ksimtrace import read


def context(scenario_path: str | Path) -> tuple[list[str], npt.NDArray[np.float32]]:
    """Service names in scenario order and a `[services, ticks]` array of raw `request_rate`
    (no `scale` or `compress`) from the whole trace ticks ending at or before `[trace]
    start_s`; zero ticks without a `[trace]` table. Raises ValueError when a trace curve names
    a service the trace does not have."""
    path = Path(scenario_path)
    scenario = tomllib.loads(path.read_text(encoding="utf-8"))
    services = scenario["services"]
    names = [service["name"] for service in services]
    trace = scenario.get("trace")
    if trace is None:
        return names, np.zeros((len(names), 0), dtype=np.float32)
    return names, _rates_before_start(path.parent / trace["path"], trace, services)


def _rates_before_start(
    trace_path: Path, trace: dict[str, Any], services: list[dict[str, Any]]
) -> npt.NDArray[np.float32]:
    tick_seconds, series = read(trace_path)
    rates = {item.name: item.request_rate for item in series}
    whole_ticks = trace.get("start_s", 0) // tick_seconds
    return np.stack(
        [_rate_of(service["curve"]["service"], rates)[:whole_ticks] for service in services]
    )


def _rate_of(name: str, rates: dict[str, npt.NDArray[np.float32]]) -> npt.NDArray[np.float32]:
    if name not in rates:
        raise ValueError(f"the trace has no service {name!r}")
    return rates[name]
