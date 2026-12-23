# Design

## Context

`convert` writes one split per file and `[trace] start_s` already offsets the replay.

## Goals / Non-Goals

**Goals:** history before the first decision, with the episode and its metrics unchanged.

**Non-Goals:** passing context through the environment API; applying `scale` or `compress` to the context.

## Decisions

- **The split and its context are converted separately and joined.** Service selection, order and forward fill of the split come from the split alone, so the ticks after the context are identical to a conversion without it. A service absent from the context gets zeros.
- **Context is forward-filled from the start of the preceding split**, so it equals the tail of that split's own file.
- **Not enough history is an error.** The rule for the `train` split applies whenever `N` ticks would start before the trace does.
- **`scenario --start-s` sizes services and the default `duration_s` from the ticks at or after `start_s`.** Otherwise the context would change replicas, node counts and metrics.
- **`context` returns whole ticks that end at or before `start_s`.** With an unaligned `start_s` the partially elapsed tick is left out, because its average includes later samples.
- **`context` returns raw trace values**, without the scenario's `scale` and `compress`.

## Risks / Trade-offs

- `wrap = true` with a `duration_s` longer than the split replays the context ticks after the end of the trace. The default duration never wraps.
