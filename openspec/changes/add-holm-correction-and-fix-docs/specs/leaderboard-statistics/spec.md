# Spec Delta

## Purpose

Controls false positives when a leaderboard compares many policies and metrics with a baseline.

## ADDED Requirements

### Requirement: Holm correction

`ksim.analysis` SHALL apply the Holm-Bonferroni step-down correction across all policy-by-metric p-values of one scenario when `--correction holm` is given, and SHALL mark a cell with `*` only when its adjusted p-value is below 0.05. The baseline's own row and metrics the baseline did not report are not tests and SHALL NOT count towards the family.

#### Scenario: Hand-computed example

- **WHEN** the raw p-values are `[0.01, 0.04, 0.03]` and the correction is `holm`
- **THEN** the adjusted p-values are `[0.03, 0.06, 0.06]`
- **AND** only the first cell is starred

#### Scenario: Default unchanged

- **WHEN** `--correction` is omitted
- **THEN** the leaderboard output is identical to the one produced before this change
