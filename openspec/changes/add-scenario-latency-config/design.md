# Design

## Context

`Scenario::build_simulation` is the only place that creates a simulation for `ksim-bench`, `ksim-env`, `ksim-py` and `ksim-capi`.

## Goals / Non-Goals

**Goals:** configurable latencies with unchanged defaults, and an oracle that stays an upper reference under them.

**Non-Goals:** a per-node image cache; a lookahead that covers node provisioning.

## Decisions

- **`image_pull_s = 270` in `synthetic_step_coldstart`, 60 in `synthetic_diurnal_coldstart`.** The proposal first set 60 for both, and its acceptance rule asks for another value when the oracle-k8s gap is below 5 times the gap on `synthetic_step`. Measured over seeds 0-9 (gap ratio): 60 s 1.93, 180 s 3.79, 240 s 4.72, 255 s 4.95, 270 s 5.19, 300 s 5.65. At 60 s `k8s` loses only 0.0096 of compliance in total while the rule needs a gap of 0.0150, so no oracle can pass. The rule covers only the step scenario, so the diurnal one keeps 60.
- **Negative values fail during deserialisation** with a message that names `latency`, so the stored fields can stay unsigned.
- **`Oracle` in `ksim-autoscalers` is unchanged.** It already takes the lookahead as an argument; only the caller in `policy.rs` computes a new one.
- **`--image-pull 0` is valid** and writes a table: the flag was given.

## Risks / Trade-offs

- A 270 s pull represents a multi-gigabyte image on a cold node, not a typical web service. Conclusions drawn from the step scenario should say so.
- The oracle does not anticipate node provisioning (60-180 s), so it is not a strict upper bound when new nodes are needed.
