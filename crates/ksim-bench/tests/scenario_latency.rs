use std::{collections::BTreeMap, path::PathBuf};

use ksim_autoscalers::{reference::Oracle, stack::KubernetesStack};
use ksim_bench::{
    policy::{Policy, cluster_autoscaler},
    runner::run_episode,
    scenario::Scenario,
};
use ksim_core::{
    actions::Actions,
    autoscaler::Autoscaler,
    time::{SimDuration, SimTime},
    workload::ServiceDemand,
};
use ksim_metrics::{metric::standard_metrics, report::evaluate, trace::TraceRecorder};

const TINY_TOML: &str = include_str!("fixtures/tiny.toml");
const SYNTHETIC_STEP_TOML: &str = include_str!("../../../scenarios/synthetic_step.toml");
const LATENCY_FIELDS: [&str; 6] = [
    "image_pull_s",
    "pod_start_min_s",
    "pod_start_max_s",
    "node_provisioning_min_s",
    "node_provisioning_max_s",
    "termination_s",
];

fn with_latency(base: &str, latency_table: &str) -> String {
    format!("{base}\n[latency]\n{latency_table}\n")
}

fn scenario_file(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../scenarios")
        .join(name)
}

fn load_scenario_file(name: &str) -> Scenario {
    Scenario::from_toml_file(scenario_file(name))
        .unwrap_or_else(|error| panic!("failed to load {name}: {error}"))
}

fn episode_metrics(text: &str, policy: Policy, seed: u64) -> BTreeMap<String, f64> {
    let scenario = Scenario::from_toml_str(text).expect("failed to parse scenario");
    run_episode(&scenario, policy, seed)
        .expect("failed to run episode")
        .metrics
}

fn metric(metrics: &BTreeMap<String, f64>, name: &str) -> f64 {
    metrics
        .get(name)
        .copied()
        .unwrap_or_else(|| panic!("metric {name} missing"))
}

fn assert_close(actual: f64, expected: f64, name: &str) {
    assert!(
        (actual - expected).abs() <= 1e-12,
        "{name}: expected {expected}, got {actual}"
    );
}

fn load_error(text: &str) -> String {
    Scenario::from_toml_str(text)
        .expect_err("scenario should be rejected")
        .to_string()
}

fn metrics_under_autoscaler(
    scenario: &Scenario,
    seed: u64,
    autoscaler: &mut dyn Autoscaler,
) -> BTreeMap<String, f64> {
    let mut simulation = scenario
        .build_simulation(seed)
        .expect("failed to build simulation");
    let workload = scenario.workload(seed);
    let prices = scenario
        .pools
        .iter()
        .map(|pool| pool.price_per_hour)
        .collect();
    let mut recorder = TraceRecorder::new(scenario.tick(), prices);
    for _ in 0..scenario.steps() {
        let observation = simulation.observation().clone();
        let actions = autoscaler.act(&observation);
        let demands: Vec<ServiceDemand> = scenario
            .service_ids()
            .map(|service| workload.demand(service, observation.now))
            .collect();
        recorder.record(&observation, &actions, &demands);
        simulation.step(&actions);
    }
    evaluate(&recorder.finish(), &standard_metrics(scenario.slo))
}

fn oracle_with_fixed_lookahead(scenario: &Scenario, seed: u64) -> KubernetesStack {
    let replicas = Oracle::new(
        scenario.workload(seed),
        scenario
            .services
            .iter()
            .map(|service| service.requests_cpu_millis)
            .collect(),
        scenario.services[0].hpa.target_cpu_utilization,
        SimDuration::from_millis(2 * scenario.tick().as_millis() + 5_000),
        scenario.tick(),
    );
    KubernetesStack::new()
        .with_replicas(Box::new(replicas))
        .with_nodes(cluster_autoscaler(seed))
}

fn slo_gap_oracle_minus_k8s(scenario: &Scenario, seeds: u32) -> f64 {
    let total: f64 = (0..u64::from(seeds))
        .map(|seed| {
            let oracle = episode_metrics_with_policy(scenario, Policy::Oracle, seed);
            let k8s = episode_metrics_with_policy(scenario, Policy::K8s, seed);
            metric(&oracle, "slo_compliance") - metric(&k8s, "slo_compliance")
        })
        .sum();
    total / f64::from(seeds)
}

fn episode_metrics_with_policy(
    scenario: &Scenario,
    policy: Policy,
    seed: u64,
) -> BTreeMap<String, f64> {
    run_episode(scenario, policy, seed)
        .expect("failed to run episode")
        .metrics
}

#[test]
fn absent_latency_table_matches_pre_change_k8s_metrics_on_synthetic_step() {
    let scenario = Scenario::from_toml_str(SYNTHETIC_STEP_TOML).expect("failed to parse");
    let metrics = episode_metrics_with_policy(&scenario, Policy::K8s, 0);

    assert_close(
        metric(&metrics, "slo_compliance"),
        0.995_138_888_888_888_9,
        "slo_compliance",
    );
    assert_close(
        metric(&metrics, "under_provisioning_timeshare"),
        1.388_888_888_888_888_6,
        "under_provisioning_timeshare",
    );
    assert_close(metric(&metrics, "cost"), 10.062_291_666_666_518, "cost");
}

#[test]
fn empty_latency_table_gives_same_metrics_as_absent_table() {
    let empty = with_latency(TINY_TOML, "");
    assert_eq!(
        episode_metrics(TINY_TOML, Policy::K8s, 1),
        episode_metrics(&empty, Policy::K8s, 1)
    );
}

#[test]
fn partial_latency_table_keeps_default_values_of_other_fields() {
    let partial = with_latency(TINY_TOML, "image_pull_s = 60");
    let explicit = with_latency(
        TINY_TOML,
        "image_pull_s = 60\npod_start_min_s = 1\npod_start_max_s = 5\n\
         node_provisioning_min_s = 60\nnode_provisioning_max_s = 180\ntermination_s = 30",
    );
    assert_eq!(
        episode_metrics(&partial, Policy::K8s, 1),
        episode_metrics(&explicit, Policy::K8s, 1)
    );
}

#[test]
fn pod_bound_at_action_time_plus_tick_is_running_after_image_pull_plus_pod_start() {
    let fast_tick = TINY_TOML.replace("tick_s = 15", "tick_s = 1");
    let text = with_latency(
        &fast_tick,
        "image_pull_s = 60\npod_start_min_s = 2\npod_start_max_s = 2",
    );
    let scenario = Scenario::from_toml_str(&text).expect("failed to parse scenario");
    let mut simulation = scenario
        .build_simulation(0)
        .expect("failed to build simulation");
    assert_eq!(simulation.observation().services[0].ready, 2);

    let scale_up = Actions {
        replicas: vec![Some(3)],
        ..Actions::none()
    };
    let after_scale_up = simulation.step(&scale_up).clone();
    assert_eq!(after_scale_up.services[0].pending, 1);
    assert_eq!(after_scale_up.services[0].ready, 2);

    while simulation.now() < SimTime::from_secs(62) {
        simulation.step(&Actions::none());
    }
    assert_eq!(simulation.now(), SimTime::from_secs(62));
    assert_eq!(simulation.observation().services[0].ready, 2);

    let ready_observation = simulation.step(&Actions::none()).clone();
    assert_eq!(ready_observation.now, SimTime::from_secs(63));
    assert_eq!(ready_observation.services[0].ready, 3);
}

#[test]
fn inverted_pod_start_range_is_rejected_naming_latency() {
    let text = with_latency(TINY_TOML, "pod_start_min_s = 6\npod_start_max_s = 5");
    let message = load_error(&text);
    assert!(message.contains("latency"), "got {message}");
    assert!(message.contains("pod_start"), "got {message}");
}

#[test]
fn inverted_node_provisioning_range_is_rejected_naming_latency() {
    let text = with_latency(
        TINY_TOML,
        "node_provisioning_min_s = 200\nnode_provisioning_max_s = 180",
    );
    let message = load_error(&text);
    assert!(message.contains("latency"), "got {message}");
    assert!(message.contains("node_provisioning"), "got {message}");
}

#[test]
fn negative_latency_value_is_rejected_naming_latency_and_sign_for_every_field() {
    for field in LATENCY_FIELDS {
        let text = with_latency(TINY_TOML, &format!("{field} = -1"));
        let message = load_error(&text);
        assert!(
            message.contains("latency"),
            "{field}: message should name latency, got {message}"
        );
        assert!(
            message.contains("negative"),
            "{field}: message should say negative, got {message}"
        );
    }
}

#[test]
fn unknown_field_in_latency_table_is_rejected() {
    let text = with_latency(TINY_TOML, "bogus_s = 1");
    let message = load_error(&text);
    assert!(message.contains("bogus_s"), "got {message}");
}

#[test]
fn equal_min_and_max_latency_ranges_are_accepted() {
    let text = with_latency(
        TINY_TOML,
        "pod_start_min_s = 3\npod_start_max_s = 3\n\
         node_provisioning_min_s = 120\nnode_provisioning_max_s = 120",
    );
    assert!(Scenario::from_toml_str(&text).is_ok());
}

#[test]
fn oracle_with_image_pull_has_lower_under_provisioning_than_fixed_lookahead() {
    let text = with_latency(SYNTHETIC_STEP_TOML, "image_pull_s = 60");
    let scenario = Scenario::from_toml_str(&text).expect("failed to parse scenario");

    let derived = episode_metrics_with_policy(&scenario, Policy::Oracle, 0);
    let mut fixed = oracle_with_fixed_lookahead(&scenario, 0);
    let fixed_metrics = metrics_under_autoscaler(&scenario, 0, &mut fixed);

    assert!(
        metric(&derived, "under_provisioning_timeshare")
            < metric(&fixed_metrics, "under_provisioning_timeshare"),
        "derived lookahead {} should beat fixed lookahead {}",
        metric(&derived, "under_provisioning_timeshare"),
        metric(&fixed_metrics, "under_provisioning_timeshare"),
    );
}

#[test]
fn coldstart_step_widens_oracle_k8s_slo_gap_at_least_fivefold() {
    let base = load_scenario_file("synthetic_step.toml");
    let coldstart = load_scenario_file("synthetic_step_coldstart.toml");

    let base_gap = slo_gap_oracle_minus_k8s(&base, 10);
    let coldstart_gap = slo_gap_oracle_minus_k8s(&coldstart, 10);

    assert!(
        coldstart_gap >= 5.0 * base_gap,
        "coldstart gap {coldstart_gap} should be at least 5 x base gap {base_gap}"
    );
}

#[test]
fn coldstart_scenarios_load_and_differ_from_base_only_in_name_and_latency() {
    let pairs = [
        ("synthetic_step.toml", "synthetic_step_coldstart.toml", 270),
        (
            "synthetic_diurnal.toml",
            "synthetic_diurnal_coldstart.toml",
            60,
        ),
    ];
    for (base_name, coldstart_name, image_pull_s) in pairs {
        load_scenario_file(coldstart_name);
        let mut base = read_table(base_name);
        let mut coldstart = read_table(coldstart_name);

        assert_eq!(
            coldstart["latency"]["image_pull_s"].as_integer(),
            Some(image_pull_s),
            "{coldstart_name} image_pull_s"
        );
        coldstart.remove("name");
        coldstart.remove("latency");
        base.remove("name");
        base.remove("latency");
        assert_eq!(base, coldstart, "{coldstart_name} vs {base_name}");
    }
}

fn read_table(name: &str) -> toml::Table {
    let text = std::fs::read_to_string(scenario_file(name))
        .unwrap_or_else(|error| panic!("cannot read {name}: {error}"));
    text.parse::<toml::Table>()
        .unwrap_or_else(|error| panic!("cannot parse {name}: {error}"))
}
