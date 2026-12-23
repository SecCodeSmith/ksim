# Spec Delta

## Purpose

Gives a policy the trace history that precedes an episode without leaking data from the episode itself.

## ADDED Requirements

### Requirement: Context ticks in converted traces

`convert` SHALL prepend `N` ticks from immediately before the split boundary when `--context-ticks N` is given, and SHALL produce today’s output when it is omitted.

#### Scenario: Four context ticks

- **WHEN** `convert --split test --context-ticks 4` runs on the fixture trace
- **THEN** the output has 4 more ticks than without the flag
- **AND** its first 4 ticks equal the last 4 ticks of the preceding split

#### Scenario: Flag omitted

- **WHEN** `convert` runs without `--context-ticks`
- **THEN** the output file is byte-identical to the one produced before this change

#### Scenario: First split

- **WHEN** `--context-ticks 4` is given for the `train` split, which has no preceding data
- **THEN** `convert` exits with code 2 and a message naming the flag

### Requirement: Context accessor

`ksim.datasets.context` SHALL return only samples from ticks strictly before the scenario’s `start_s`.

#### Scenario: Trace scenario with start offset

- **WHEN** the scenario has `tick_s = 15` and `[trace] start_s = 60`
- **THEN** `context` returns exactly 4 ticks per service, equal to the file’s first 4 ticks

#### Scenario: Synthetic scenario

- **WHEN** the scenario has no `[trace]` table
- **THEN** `context` returns an array of shape `(services, 0)`

#### Scenario: No leakage

- **WHEN** `context` is called for any trace scenario
- **THEN** no returned sample comes from a tick at time `>= start_s`
