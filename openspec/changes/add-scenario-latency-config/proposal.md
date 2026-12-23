# Proposal

## Why

Pod cold-start time is the premise of predictive scaling, and today it is a constant in code. `DefaultLatencies` in `crates/ksim-core/src/lifecycle.rs` has `image_pull = 0`, pod start 1–5 s, node provisioning 60–180 s and termination 30 s. `SimulationBuilder::latencies()` exists, but `Scenario` in `crates/ksim-bench/src/scenario.rs` never calls it and rejects unknown fields.

## What Changes

Priority 1. Not breaking.

- The scenario TOML accepts an optional `[latency]` table.
- `Scenario` builds `DefaultLatencies` from it and passes it to `SimulationBuilder` at the single place where a simulation is created, so `ksim-bench run` and `ksim-env` behave the same.
- The `oracle` policy derives its lookahead from the configured latencies.
- `python -m ksim.datasets scenario` gets an `--image-pull` flag.
- Two new scenarios: `synthetic_step_coldstart.toml` and `synthetic_diurnal_coldstart.toml`, with `image_pull_s` 270 and 60 (see `design.md` for the choice of 270).

```toml
[latency]
image_pull_s = 60             # default 0
pod_start_min_s = 1           # default 1
pod_start_max_s = 5           # default 5
node_provisioning_min_s = 60  # default 60
node_provisioning_max_s = 180 # default 180
termination_s = 30            # default 30
```

## Capabilities

### New Capabilities

- `scenario-latency`: Lets a benchmark scenario configure pod, node and termination latencies, so that cold starts can be long enough for forecasting to matter.

### Modified Capabilities

None.

## Impact

- Code: `crates/ksim-bench/src/scenario.rs`, `crates/ksim-bench/src/policy.rs`, `crates/ksim-autoscalers/src/reference.rs`, `python/ksim/datasets/scenario.py`, `scenarios/`
- Docs: `Simulation-Model.md` (latencies), `Benchmark-Protocol.md` (field table, oracle lookahead)

## Acceptance

On `synthetic_step_coldstart` the `slo_compliance` gap between `oracle` and `k8s` is at least 5 times the gap on `synthetic_step`. If it is not, the scenario is unsuitable for evaluating forecasts and a different `image_pull_s` must be chosen.
