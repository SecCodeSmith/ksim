# Design

## Context

`Policy` is a plain callable. Reports feed `ksim.analysis`, which compares each metric with the baseline policy.

## Goals / Non-Goals

**Goals:** optional hooks found by structure, with byte-identical reports for plain functions.

**Non-Goals:** a policy base class; hooks in the Rust runner.

## Decisions

- **Two single-method runtime-checkable protocols**, so a policy can implement either hook alone.
- **`reset` runs before `env.reset`'s observation reaches the policy**, and `episode_metrics` is read once, after truncation.
- **A metric missing from a policy renders as an empty cell**, replacing the previous `-`, for every metric.
- **A metric missing from the baseline renders without the `x<normalised>` part and without a star.** A ratio to an absent value would otherwise print as `xinf`.

## Risks / Trade-offs

- Reported wall-clock metrics such as inference time make a report non-reproducible between runs; the simulator metrics stay deterministic.
