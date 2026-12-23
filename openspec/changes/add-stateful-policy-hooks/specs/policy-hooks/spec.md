# Spec Delta

## Purpose

Lets a policy evaluated by `ksim.evaluate` reset its state per episode and report its own metrics next to the simulator metrics.

## ADDED Requirements

### Requirement: Episode reset hook

`ksim.evaluate` SHALL call `policy.reset(seed: int) -> None`, when the policy object has that method, exactly once per episode, before the first observation is passed to the policy.

#### Scenario: Stateful policy

- **WHEN** `evaluate` runs a policy with a `reset` method over seeds `[3, 4, 5]`
- **THEN** `reset` is called three times, with 3, 4 and 5 in that order
- **AND** each call happens before the first policy call of that episode

#### Scenario: Plain function

- **WHEN** `evaluate` runs a plain function as the policy
- **THEN** the reports are byte-identical to those produced before this change

### Requirement: Policy-reported metrics

`ksim.evaluate` SHALL add the result of `policy.episode_metrics() -> dict[str, float]`, when present, to the report’s `metrics`, with each key prefixed by `policy_`.

#### Scenario: Inference time reported

- **WHEN** the policy returns `{"inference_ms_mean": 4.2}`
- **THEN** the report contains `metrics["policy_inference_ms_mean"] == 4.2`

#### Scenario: Name collision

- **WHEN** a prefixed policy metric has the same name as a simulator metric
- **THEN** `evaluate` raises `ValueError`

### Requirement: Leaderboard tolerates missing policy metrics

`ksim.analysis` SHALL render `policy_*` metrics like any other metric and leave the cell empty for a policy that did not report one.

#### Scenario: Mixed policies

- **WHEN** the results directory holds one policy with `policy_inference_ms_mean` and the baseline without it
- **THEN** `python -m ksim.analysis` exits with code 0 and the baseline’s cell for that metric is empty
