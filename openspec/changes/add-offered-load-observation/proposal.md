# Proposal

## Why

A forecasting model needs the true demand, and the observation exposes only what was served. `encode_service` in `crates/ksim-env/src/observation.rs` writes `signals.served_rps.ln_1p()`. When there are too few pods, served requests fall below offered requests, so the history a policy collects is understated exactly when the forecast matters most. `ServiceSignals` has no demand field; `ServiceDemand`, passed to the performance model, does.

In a real cluster the offered rate is available from ingress or load-balancer metrics, so this feature gives the policy nothing a production controller would lack.

## What Changes

Priority 3. **Breaking:** `observation_len` changes, so saved policy networks no longer fit.

- `SERVICE_FEATURES` grows from 10 to 11.
- The new feature is `ln(1 + offered_rps)` at index 10, after the mask, so indices 0–9 keep their meaning.
- The value is the demand used by the performance model in that tick, before rejections and timeouts.
- The release notes state the observation layout change.

## Capabilities

### New Capabilities

- `service-observation`: Defines the per-service features an agent observes, including the offered load that a forecasting policy needs.

### Modified Capabilities

None.

## Impact

- Code: `crates/ksim-core` (expose offered demand in the observation), `crates/ksim-env/src/layout.rs`, `crates/ksim-env/src/observation.rs`, `crates/ksim-capi` tests, `python/tests`
- Docs: `Training-Guide.md` (per-service feature list)

## Acceptance

On `synthetic_flash_crowd`, the sum of `expm1(feature 10)` over an episode matches the integral of the demand curve within 1%.
