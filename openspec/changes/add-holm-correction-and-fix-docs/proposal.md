# Proposal

## Why

`ksim.analysis` marks `p < 0.05` from the paired Wilcoxon test with no correction. With 4 policies compared against the baseline on 19 metrics that is 76 tests per scenario, so several stars appear by chance. Three documentation statements also contradict the code.

## What Changes

Priority 5. Not breaking.

- `python -m ksim.analysis` gets `--correction {none,holm}`, default `none`.
- `Training-Guide.md` states that a comparison with `k8s` needs `max_replica_step` at least as large as the biggest HPA step in the scenario. The default of 3 limits a policy to ±3 pods per tick, while HPA can double the replica count in one tick.
- `README.md` status lists Gymnasium and the vector environment as planned (milestones 6–7); `Training-Guide.md` documents them as implemented.
- `Baseline-Autoscalers.md` marks the reference policies (`static-peak`, `static-average`, `oracle`) as planned; `ksim-bench list-policies` provides them.

## Capabilities

### New Capabilities

- `leaderboard-statistics`: Controls false positives when a leaderboard compares many policies and metrics with a baseline.

### Modified Capabilities

None.

## Impact

- Code: `python/ksim/analysis/stats.py`, `python/ksim/analysis/leaderboard.py`
- Docs: `Benchmark-Protocol.md` (statistics), `Training-Guide.md`, `README.md`, `Baseline-Autoscalers.md`
