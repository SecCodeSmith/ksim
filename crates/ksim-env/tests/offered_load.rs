#![allow(
    clippy::float_cmp,
    reason = "values are copied or computed identically, so equality is exact"
)]

mod common;

use approx::{assert_abs_diff_eq, assert_relative_eq};
use ksim_bench::scenario::Scenario;
use ksim_core::{
    observation::{Observation, PoolObservation, ServiceObservation},
    performance::ServiceSignals,
    resources::Resources,
    time::SimTime,
};
use ksim_env::{
    Env,
    layout::{EnvConfig, Layout},
    observation::encode,
};

const FLASH_CROWD_PATH: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../scenarios/synthetic_flash_crowd.toml"
);

fn service_with(ready: u32, served_rps: f64, offered_rps: f64) -> ServiceObservation {
    ServiceObservation {
        desired: ready,
        ready,
        pending: 0,
        unschedulable: 0,
        outdated: 0,
        requests: Resources {
            cpu_millis: 500,
            memory_bytes: 512 * 1024 * 1024,
        },
        limits: Resources {
            cpu_millis: 1000,
            memory_bytes: 1024 * 1024 * 1024,
        },
        signals: ServiceSignals {
            cpu_usage_millis: 1000.0,
            memory_usage_bytes: 256.0 * 1024.0 * 1024.0,
            served_rps,
            latency_p50_ms: 50.0,
            latency_p95_ms: 150.0,
            latency_p99_ms: 200.0,
            error_rate: 0.01,
            throttled_fraction: 0.0,
            oom: false,
        },
        offered_rps,
    }
}

fn observation_of(services: Vec<ServiceObservation>) -> Observation {
    Observation {
        now: SimTime::from_secs(0),
        services,
        pools: vec![PoolObservation {
            ready: 2,
            provisioning: 0,
            draining: 0,
            allocatable: Resources {
                cpu_millis: 8000,
                memory_bytes: 32768 * 1024 * 1024,
            },
            min_nodes: 1,
            max_nodes: 10,
        }],
        nodes: vec![],
        node_pods: vec![],
    }
}

fn encode_with(services: Vec<ServiceObservation>, service_slots: Option<usize>) -> Vec<f32> {
    let scenario = common::make_scenario();
    let config = EnvConfig {
        service_slots,
        ..Default::default()
    };
    let layout = Layout::new(&scenario, &config).unwrap();
    let mut out = vec![0.0; layout.observation_len()];
    encode(&observation_of(services), &layout, &mut out);
    out
}

#[test]
fn observation_len_is_eleven_per_service_slot_for_flash_crowd() {
    let scenario = Scenario::from_toml_file(FLASH_CROWD_PATH).expect("scenario should load");
    let layout = Layout::new(&scenario, &EnvConfig::default()).unwrap();

    assert_eq!(layout.observation_len(), 3 * 11 + 2 * 5 + 2);
}

#[test]
fn offered_load_feature_matches_served_feature_without_saturation() {
    let out = encode_with(vec![service_with(5, 100.0, 100.0)], None);

    assert_abs_diff_eq!(out[10], out[2], epsilon = 1e-6);
    assert_abs_diff_eq!(out[10], 101.0_f32.ln(), epsilon = 1e-5);
}

#[test]
fn offered_load_feature_exceeds_served_feature_under_saturation() {
    let out = encode_with(vec![service_with(1, 10.0, 100.0)], None);

    assert_abs_diff_eq!(out[2], 11.0_f32.ln(), epsilon = 1e-5);
    assert_abs_diff_eq!(out[10], 101.0_f32.ln(), epsilon = 1e-5);
    assert!(out[10] > out[2]);
}

#[test]
fn offered_load_feature_is_zero_for_padding_slots() {
    let out = encode_with(
        vec![service_with(5, 100.0, 100.0), service_with(2, 20.0, 40.0)],
        Some(5),
    );

    for slot in 2..5 {
        assert_eq!(out[slot * 11 + 10], 0.0, "padding slot {slot}");
    }
}

#[test]
fn features_zero_to_nine_match_hand_computed_values() {
    let out = encode_with(vec![service_with(5, 100.0, 100.0)], None);

    assert_abs_diff_eq!(out[0], 0.4, epsilon = 1e-6);
    assert_abs_diff_eq!(out[1], 0.1, epsilon = 1e-6);
    assert_abs_diff_eq!(out[2], 101.0_f32.ln(), epsilon = 1e-5);
    assert_abs_diff_eq!(out[3], 0.75, epsilon = 1e-6);
    assert_abs_diff_eq!(out[4], 0.01, epsilon = 1e-6);
    assert_abs_diff_eq!(out[5], 0.25, epsilon = 1e-6);
    assert_abs_diff_eq!(out[6], 0.25, epsilon = 1e-6);
    assert_abs_diff_eq!(out[7], 0.0, epsilon = 1e-6);
    assert_abs_diff_eq!(out[8], 0.0, epsilon = 1e-6);
    assert_abs_diff_eq!(out[9], 1.0, epsilon = 1e-6);
}

#[test]
fn features_zero_to_nine_ignore_offered_load() {
    let without = encode_with(vec![service_with(5, 100.0, 0.0)], None);
    let with = encode_with(vec![service_with(5, 100.0, 5000.0)], None);

    assert_eq!(&without[..10], &with[..10]);
}

#[test]
fn offered_load_integral_matches_flash_crowd_demand_within_one_percent() {
    let scenario = Scenario::from_toml_file(FLASH_CROWD_PATH).expect("scenario should load");
    let seed = 42;
    let config = EnvConfig {
        max_replica_step: 3,
        ..Default::default()
    };
    let mut env = Env::new(&scenario, &config).unwrap();
    let action_len = env.layout().action_len();
    let observation_len = env.layout().observation_len();
    let zero_delta = vec![3u32; action_len];
    let mut observation = vec![0.0f32; observation_len];
    env.reset(seed, &mut observation).unwrap();

    let mut observed = vec![0.0f64; scenario.services.len()];
    while !env.is_over() {
        env.step(&zero_delta, &mut observation).unwrap();
        for (slot, total) in observed.iter_mut().enumerate() {
            let feature = observation[slot * 11 + 10];
            *total += f64::from(feature).exp_m1();
        }
    }

    let workload = scenario.workload(seed);
    let tick_ms = scenario.tick().as_millis();
    for (service, total) in scenario.service_ids().zip(observed) {
        let demanded: f64 = (1..=scenario.steps())
            .map(|step| {
                let now = SimTime::from_millis(step * tick_ms);
                workload.demand(service, now).request_rate
            })
            .sum();
        assert_relative_eq!(total, demanded, max_relative = 0.01);
    }
}
