# Proposal

## Why

A predictive policy keeps state between steps and has a cost worth reporting. Today `Policy` is `Callable[[observation], action]`. `_run_episode` in `python/ksim/evaluate.py` gives no signal at episode start, so a stateful policy has to count steps and compare with `episode_steps`. The report holds only `env.episode_metrics()`, so inference overhead has to be written to a side file and never reaches the leaderboard.

## What Changes

Priority 2. Not breaking.

- `ksim.evaluate` calls an optional `reset(seed)` on the policy before each episode.
- `ksim.evaluate` merges an optional `episode_metrics()` from the policy into the report under a `policy_` prefix.
- `ksim.analysis` renders `policy_*` metrics and tolerates policies that lack them.
- Both hooks are `typing.Protocol`s; no base class. A plain function stays a valid policy.

## Capabilities

### New Capabilities

- `policy-hooks`: Lets a policy evaluated by `ksim.evaluate` reset its state per episode and report its own metrics next to the simulator metrics.

### Modified Capabilities

None.

## Impact

- Code: `python/ksim/evaluate.py`, `python/ksim/analysis/leaderboard.py`
- Docs: `Training-Guide.md` (evaluation parity), `Benchmark-Protocol.md` (`policy_*` metrics)

## Acceptance

The proof-of-concept policy drops its step counter and its `*-inference_ms.json` side file, and inference time appears in the `python -m ksim.analysis` table. A zero-delta policy still reproduces the `ca` policy’s metrics exactly.
