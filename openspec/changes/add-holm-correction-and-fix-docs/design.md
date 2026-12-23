# Design

## Context

The leaderboard stars every raw `p < 0.05`.

## Goals / Non-Goals

**Goals:** opt-in family-wise error control; documentation that matches the code.

**Non-Goals:** other corrections; changing the default.

## Decisions

- **The family is every test run in the scenario**, including metrics hidden by `--metrics`, so choosing columns afterwards does not make a result significant.
- **Placeholders are not tests.** The baseline row and metrics the baseline lacks have `p = 1` by definition and are left out of the family size.

## Risks / Trade-offs

- With 10 seeds the smallest two-sided Wilcoxon p-value is 0.00195, so a family of more than 25 tests can never reach 0.05 under Holm. A corrected leaderboard needs more seeds.
