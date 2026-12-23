# Proposal

## Why

Every episode starts with no history. A TimesFM-class model gets a handful of points instead of hundreds during the first minutes, so the start of each episode measures the fallback rule, not the forecast. `ksim.datasets.ksimtrace.read` already returns per-service series, but nothing links it to a scenario. The converter writes each split (`train`, `validation`, `test`) to its own file, so a test episode cannot see the tail of the previous split.

## What Changes

Priority 4. Not breaking.

- `python -m ksim.datasets convert` gets `--context-ticks N`: the split file starts N ticks before the split boundary. Default 0.
- `python -m ksim.datasets scenario` gets `--start-s`, written to `[trace] start_s`.
- New function `ksim.datasets.context(scenario_path) -> tuple[list[str], NDArray[float32]]` returning service names and a `[services, ticks]` array of `request_rate` from the part of the trace before `start_s`, in the scenario’s service order.
- Context ticks never enter the metrics: the episode still runs for `duration_s` from `start_s`.

## Capabilities

### New Capabilities

- `trace-context`: Gives a policy the trace history that precedes an episode without leaking data from the episode itself.

### Modified Capabilities

None.

## Impact

- Code: `python/ksim/datasets/__main__.py`, `python/ksim/datasets/normalize.py`, `python/ksim/datasets/scenario.py`, new `context` function
- Docs: `Datasets.md` (flags, context description, no-leakage guarantee)

## Acceptance

For an Alibaba 2018 scenario built from the `test` split with `--context-ticks 1024`, the policy has 1024 ticks of history before its first decision, and `k8s` metrics equal those of the same split converted without context.
