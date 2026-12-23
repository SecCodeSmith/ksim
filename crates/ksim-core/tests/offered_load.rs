#![allow(
    clippy::float_cmp,
    reason = "values are copied or computed identically, so equality is exact"
)]

mod common;

use common::{ConstantLatencyModel, FixedDemand, ReadyPodsModel};
use ksim_core::{
    actions::Actions,
    cluster::{NodePoolSpec, ServiceSpec},
    engine::{Simulation, SimulationBuilder},
    ids::ServiceId,
    lifecycle::FixedLatencies,
    performance::PerformanceModel,
    resources::Resources,
    time::{SimDuration, SimTime},
    workload::{ServiceDemand, WorkloadSource},
};

const TICK_SECS: u64 = 15;

/// Demand that is `before` until `switch_at` and `after` from `switch_at` onwards.
#[derive(Debug, Clone)]
struct SteppedDemand {
    switch_at: SimTime,
    before: f64,
    after: f64,
}

impl WorkloadSource for SteppedDemand {
    fn services(&self) -> usize {
        1
    }

    fn demand(&self, _service: ServiceId, now: SimTime) -> ServiceDemand {
        let request_rate = if now.as_millis() < self.switch_at.as_millis() {
            self.before
        } else {
            self.after
        };
        ServiceDemand {
            request_rate,
            cpu_millis: 100.0,
            memory_bytes: 128.0,
        }
    }
}

fn build(
    workload: Box<dyn WorkloadSource>,
    performance: Box<dyn PerformanceModel>,
    initial_replicas: u32,
) -> Simulation {
    SimulationBuilder::new(42)
        .tick(SimDuration::from_secs(TICK_SECS))
        .pool(NodePoolSpec {
            name: "pool".to_string(),
            allocatable: Resources::new(10000, 10 * 1024 * 1024 * 1024),
            min_nodes: 1,
            max_nodes: 10,
            initial_nodes: 1,
            price_per_hour: 0.1,
        })
        .service(ServiceSpec {
            name: "svc".to_string(),
            requests: Resources::new(100, 128 * 1024 * 1024),
            limits: Resources::new(500, 512 * 1024 * 1024),
            initial_replicas,
        })
        .workload(workload)
        .performance(performance)
        .latencies(Box::new(FixedLatencies {
            pod_startup: SimDuration::from_secs(5),
            node_provisioning: SimDuration::from_secs(60),
            termination: SimDuration::from_secs(30),
        }))
        .build()
        .expect("build should succeed")
}

fn constant_demand(request_rate: f64) -> Box<dyn WorkloadSource> {
    Box::new(FixedDemand::new(vec![ServiceDemand {
        request_rate,
        cpu_millis: 100.0,
        memory_bytes: 128.0,
    }]))
}

#[test]
fn offered_load_is_zero_before_first_published_scrape() {
    let mut sim = build(
        constant_demand(10.0),
        Box::new(ReadyPodsModel::new(false)),
        2,
    );

    sim.step(&Actions::none());

    assert_eq!(sim.observation().services[0].offered_rps, 0.0);
}

#[test]
fn offered_load_equals_demand_after_scrape_lag_is_filled() {
    let mut sim = build(
        constant_demand(10.0),
        Box::new(ReadyPodsModel::new(false)),
        2,
    );

    sim.step(&Actions::none());
    sim.step(&Actions::none());
    sim.step(&Actions::none());

    assert_eq!(sim.observation().services[0].offered_rps, 10.0);
}

#[test]
fn offered_load_is_full_demand_when_performance_model_serves_nothing() {
    let mut sim = build(
        constant_demand(10.0),
        Box::new(ConstantLatencyModel(50.0)),
        2,
    );

    sim.step(&Actions::none());
    sim.step(&Actions::none());

    let service = &sim.observation().services[0];
    assert_eq!(service.signals.served_rps, 0.0);
    assert_eq!(service.offered_rps, 10.0);
}

#[test]
fn offered_load_is_full_demand_without_ready_pods() {
    let mut sim = build(
        constant_demand(10.0),
        Box::new(ReadyPodsModel::new(false)),
        0,
    );

    sim.step(&Actions::none());
    sim.step(&Actions::none());

    let service = &sim.observation().services[0];
    assert_eq!(service.ready, 0);
    assert_eq!(service.signals.served_rps, 0.0);
    assert_eq!(service.offered_rps, 10.0);
}

/// Same lag as `signals` (`ScrapeConfig::default().lag_scrapes == 1`): a demand change at t
/// first reaches the observation one scrape later, as in `observation_signals_lag_by_one_scrape`.
#[test]
fn offered_load_follows_changing_demand_with_one_scrape_lag() {
    let demand = SteppedDemand {
        switch_at: SimTime::from_secs(30),
        before: 10.0,
        after: 40.0,
    };
    let mut sim = build(Box::new(demand), Box::new(ReadyPodsModel::new(false)), 2);

    sim.step(&Actions::none());
    assert_eq!(sim.observation().services[0].offered_rps, 0.0);

    sim.step(&Actions::none());
    assert_eq!(sim.observation().services[0].offered_rps, 10.0);

    sim.step(&Actions::none());
    assert_eq!(sim.observation().services[0].offered_rps, 40.0);

    sim.step(&Actions::none());
    assert_eq!(sim.observation().services[0].offered_rps, 40.0);
}
