# Spec Delta

## Purpose

Defines the per-service features an agent observes, including the offered load that a forecasting policy needs.

## ADDED Requirements

### Requirement: Offered load feature

The service observation SHALL contain, at index 10, `ln(1 + offered_rps)` for real services and 0 for padding slots.

#### Scenario: Layout length

- **WHEN** an environment is created with `S` service slots and `P` pools
- **THEN** `observation_len == S * 11 + P * 5 + 2`

#### Scenario: No saturation

- **WHEN** a service has enough ready pods to serve all demand
- **THEN** feature 10 equals feature 2 within `f32` precision

#### Scenario: Saturation

- **WHEN** a service has 1 ready pod and demand is 10 times its capacity
- **THEN** feature 10 is greater than feature 2

#### Scenario: Padding slot

- **WHEN** `service_slots` exceeds the scenario’s service count
- **THEN** feature 10 of every padding slot is 0

### Requirement: Existing features unchanged

Features 0–9 of every service, all pool features and both time features SHALL keep their current values and order.

#### Scenario: Benchmark parity

- **WHEN** a zero-delta policy runs with `control="replicas"`
- **THEN** its metrics equal the `ca` policy’s metrics exactly

#### Scenario: C ABI

- **WHEN** the C smoke test calls `ksim_env_observation_len`
- **THEN** it returns the new length
