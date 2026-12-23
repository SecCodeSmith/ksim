# Tasks

## 1. add-scenario-latency-config

- [ ] 1.1 Test: `[latency]` parsing, defaults, validation and readiness delay
- [ ] 1.2 Test: oracle lookahead and coldstart acceptance gap
- [ ] 1.3 Test: `--image-pull` generator flag
- [ ] 1.4 Implement the `[latency]` table and pass it to `SimulationBuilder`
- [ ] 1.5 Derive the oracle lookahead from the scenario
- [ ] 1.6 Implement `--image-pull`
- [ ] 1.7 Add the two coldstart scenarios
- [ ] 1.8 Update `Simulation-Model.md`, `Benchmark-Protocol.md` and `Datasets.md`
- [ ] 1.9 Verify `k8s` metrics for seeds 0-9 equal `v0.1.0-dev.20261031` on scenarios without `[latency]`
