# Design

## Context

The engine evaluates demand per service each tick, but only the performance model's output reaches the observation, through a scrape pipeline that lags by one scrape.

## Goals / Non-Goals

**Goals:** expose offered load with the same timing as `served_rps`, leaving other features untouched.

**Non-Goals:** compatibility with policy networks saved for the old layout.

## Decisions

- **The engine records offered load, not the performance models.** `ServiceObservation` gains `offered_rps`; `ServiceSignals` and the `PerformanceModel` trait stay as they are, so a custom model cannot omit or misreport it.
- **Offered load passes through the scrape pipeline.** It has the lag of the other metrics, so it equals `served_rps` without saturation and gives the policy no fresher view than a real controller would have.
- **The feature is appended after the mask**, so indices 0-9 keep their meaning.

## Risks / Trade-offs

- **Breaking:** `observation_len` grows by one per service slot and saved networks no longer load. Release notes are generated from commits and pull requests, so the commit carries a `BREAKING CHANGE` footer.
- Features are clipped to 10, so offered load saturates at about 22 000 requests/s, as `served_rps` already does.
