# Spec Delta

## Purpose

Lets a benchmark scenario configure pod, node and termination latencies, so that cold starts can be long enough for forecasting to matter.

## ADDED Requirements

### Requirement: Optional latency table

The scenario parser SHALL accept an optional `[latency]` table in which every field is optional and defaults to the current `DefaultLatencies::default()` value.

#### Scenario: Table absent

- **WHEN** a scenario has no `[latency]` table
- **THEN** the simulation uses `DefaultLatencies::default()`
- **AND** metrics for `synthetic_step`, policy `k8s`, seed 0 are identical to those before this change

#### Scenario: Empty table

- **WHEN** a scenario has an empty `[latency]` table
- **THEN** the simulation uses `DefaultLatencies::default()`

#### Scenario: Image pull delays readiness

- **WHEN** `image_pull_s = 60` and `pod_start_min_s = pod_start_max_s = 2`
- **THEN** a pod bound at time `t` becomes `Running` at `t + 62 s`

### Requirement: Latency validation

The scenario parser SHALL reject negative values and any pair where `min > max`, with an error that names the `latency` table.

#### Scenario: Inverted pod start range

- **WHEN** `pod_start_min_s = 6` and `pod_start_max_s = 5`
- **THEN** loading the scenario fails with an error mentioning `latency`

#### Scenario: Inverted node provisioning range

- **WHEN** `node_provisioning_min_s = 200` and `node_provisioning_max_s = 180`
- **THEN** loading the scenario fails with an error mentioning `latency`

### Requirement: Oracle lookahead follows latencies

The `oracle` policy SHALL use a lookahead of `2 * tick + image_pull + pod_start_max` instead of the fixed `2 * tick + 5 s`.

#### Scenario: Cold start scenario

- **WHEN** `oracle` runs on a scenario with `image_pull_s = 60`
- **THEN** its `under_provisioning_timeshare` is lower than that of an oracle built with the old fixed lookahead on the same scenario and seed

### Requirement: Scenario generator flag

`python -m ksim.datasets scenario` SHALL accept `--image-pull SECONDS` and write a `[latency]` table only when the flag is given.

#### Scenario: Flag omitted

- **WHEN** the generator runs without `--image-pull`
- **THEN** the output file contains no `[latency]` table
