use ksim_core::{
    cluster::{NodePoolSpec, ServiceSpec},
    engine::{Simulation, SimulationBuilder},
    ids::ServiceId,
    lifecycle::DefaultLatencies,
    performance::PerformanceModel,
    resources::{MIB, Resources},
    time::{SimDuration, SimTime},
    workload::WorkloadSource,
};
use ksim_metrics::metric::Slo;
use ksim_perf::{queueing::QueueingModel, utilization::UtilizationModel};
use ksim_workload::synthetic::{
    Constant, CurveWorkload, DemandCurve, DemandProfile, FlashCrowd, Ramp, Sinusoid, Step,
};
use ksim_workload::trace::{Interpolation, TraceError, TraceFile, TraceOptions, TraceWorkload};
use serde::{Deserialize, Deserializer, de::Error as _};
use std::{path::Path, sync::Arc};

#[derive(Debug, thiserror::Error)]
pub enum ScenarioError {
    #[error("invalid scenario TOML: {0}")]
    Parse(#[from] toml::de::Error),
    #[error("scenario is inconsistent: {0}")]
    Invalid(String),
    #[error("cannot read scenario: {0}")]
    Io(#[from] std::io::Error),
    #[error(transparent)]
    Trace(#[from] TraceError),
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PoolScenario {
    pub name: String,
    pub cpu_millis: u64,
    pub memory_mib: u64,
    pub min_nodes: u32,
    pub max_nodes: u32,
    pub initial_nodes: u32,
    pub price_per_hour: f64,
}

/// Demand curve, mirroring `ksim_workload::synthetic` (times in seconds).
#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum CurveScenario {
    Constant {
        rate: f64,
    },
    Step {
        before: f64,
        after: f64,
        at_s: u64,
    },
    Ramp {
        from: f64,
        to: f64,
        start_s: u64,
        end_s: u64,
    },
    Sinusoid {
        mean: f64,
        amplitude: f64,
        period_s: u64,
        noise_sd: f64,
    },
    FlashCrowd {
        base: f64,
        peak: f64,
        start_s: u64,
        decay_s: u64,
    },
    /// Replays the named service of the scenario's `[trace]` file.
    Trace {
        service: String,
    },
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum PerformanceScenario {
    Queueing {
        cpu_millis_per_request: f64,
        timeout_ms: f64,
        ca2: f64,
        cs2: f64,
    },
    Utilization {
        base_latency_ms: f64,
    },
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct HpaScenario {
    pub min_replicas: u32,
    pub max_replicas: u32,
    pub target_cpu_utilization: f64,
}

#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ServiceScenario {
    pub name: String,
    pub requests_cpu_millis: u64,
    pub requests_memory_mib: u64,
    pub limits_cpu_millis: u64,
    pub limits_memory_mib: u64,
    pub initial_replicas: u32,
    pub cpu_millis_per_request: f64,
    pub memory_base_mib: f64,
    pub memory_mib_per_rps: f64,
    pub curve: CurveScenario,
    pub performance: PerformanceScenario,
    pub hpa: HpaScenario,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum InterpolationScenario {
    #[default]
    Step,
    Linear,
}

/// Trace replay settings, mirroring `ksim_workload::trace::TraceOptions`; `path` is relative
/// to the scenario file (or the working directory for [`Scenario::from_toml_str`]).
#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TraceScenario {
    pub path: String,
    #[serde(default)]
    pub start_s: u64,
    #[serde(default = "one")]
    pub compress: f64,
    #[serde(default = "one")]
    pub scale: f64,
    #[serde(default)]
    pub interpolation: InterpolationScenario,
    #[serde(default)]
    pub wrap: bool,
}

fn one() -> f64 {
    1.0
}

impl TraceScenario {
    fn validate(&self) -> Result<(), ScenarioError> {
        require(self.compress > 0.0, "trace", "compress must be positive")?;
        require(self.scale > 0.0, "trace", "scale must be positive")
    }

    fn options(&self, services: Vec<String>) -> TraceOptions {
        TraceOptions {
            services: Some(services),
            start: SimDuration::from_secs(self.start_s),
            compress: self.compress,
            scale: self.scale,
            interpolation: match self.interpolation {
                InterpolationScenario::Step => Interpolation::Step,
                InterpolationScenario::Linear => Interpolation::Linear,
            },
            wrap: self.wrap,
        }
    }
}

/// The `[latency]` table, mirroring `ksim_core::lifecycle::DefaultLatencies` in whole seconds.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct LatencyScenario {
    #[serde(deserialize_with = "latency_seconds")]
    pub image_pull_s: u64,
    #[serde(deserialize_with = "latency_seconds")]
    pub pod_start_min_s: u64,
    #[serde(deserialize_with = "latency_seconds")]
    pub pod_start_max_s: u64,
    #[serde(deserialize_with = "latency_seconds")]
    pub node_provisioning_min_s: u64,
    #[serde(deserialize_with = "latency_seconds")]
    pub node_provisioning_max_s: u64,
    #[serde(deserialize_with = "latency_seconds")]
    pub termination_s: u64,
}

impl Default for LatencyScenario {
    fn default() -> Self {
        let defaults = DefaultLatencies::default();
        let seconds = |duration: SimDuration| duration.as_millis() / 1000;
        Self {
            image_pull_s: seconds(defaults.image_pull),
            pod_start_min_s: seconds(defaults.pod_start_min),
            pod_start_max_s: seconds(defaults.pod_start_max),
            node_provisioning_min_s: seconds(defaults.node_provisioning_min),
            node_provisioning_max_s: seconds(defaults.node_provisioning_max),
            termination_s: seconds(defaults.termination),
        }
    }
}

fn latency_seconds<'de, D: Deserializer<'de>>(deserializer: D) -> Result<u64, D::Error> {
    let seconds = i64::deserialize(deserializer)?;
    u64::try_from(seconds)
        .map_err(|_| D::Error::custom(format!("latency: negative value {seconds} is not allowed")))
}

impl LatencyScenario {
    /// Longest time from a pod being bound to it running.
    #[must_use]
    pub fn max_pod_startup(&self) -> SimDuration {
        SimDuration::from_secs(self.image_pull_s.saturating_add(self.pod_start_max_s))
    }

    fn validate(&self) -> Result<(), ScenarioError> {
        require(
            self.pod_start_min_s <= self.pod_start_max_s,
            "latency",
            "pod_start_min_s exceeds pod_start_max_s",
        )?;
        require(
            self.node_provisioning_min_s <= self.node_provisioning_max_s,
            "latency",
            "node_provisioning_min_s exceeds node_provisioning_max_s",
        )
    }

    fn model(&self) -> DefaultLatencies {
        DefaultLatencies {
            image_pull: SimDuration::from_secs(self.image_pull_s),
            pod_start_min: SimDuration::from_secs(self.pod_start_min_s),
            pod_start_max: SimDuration::from_secs(self.pod_start_max_s),
            node_provisioning_min: SimDuration::from_secs(self.node_provisioning_min_s),
            node_provisioning_max: SimDuration::from_secs(self.node_provisioning_max_s),
            termination: SimDuration::from_secs(self.termination_s),
        }
    }
}

/// A benchmark scenario file. Durations are seconds; the workload seed of noisy curves is the
/// episode seed so every seed is a different but reproducible realisation.
#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Scenario {
    pub name: String,
    pub duration_s: u64,
    pub tick_s: u64,
    pub slo: Slo,
    #[serde(default)]
    pub latency: LatencyScenario,
    pub pools: Vec<PoolScenario>,
    pub services: Vec<ServiceScenario>,
    #[serde(default)]
    pub trace: Option<TraceScenario>,
    #[serde(skip)]
    loaded_trace: Option<Arc<TraceFile>>,
}

impl Scenario {
    /// # Errors
    /// Malformed TOML, or an inconsistent scenario:
    /// - no pools, no services, a zero tick, or a duration shorter than a tick;
    /// - pool: `cpu_millis` and `memory_mib` positive, `min_nodes <= max_nodes`,
    ///   `initial_nodes <= max_nodes`;
    /// - service: requests positive, limits at least the requests, `cpu_millis_per_request`
    ///   positive;
    /// - performance: queueing `cpu_millis_per_request` and `timeout_ms` positive, utilization
    ///   `base_latency_ms` positive;
    /// - HPA: `0 < target_cpu_utilization <= 1`, `1 <= min_replicas <= max_replicas`;
    /// - SLO: `latency_ms > 0`, `0 <= max_error_rate < 1`, `0 < availability_target < 1`;
    /// - latency: no negative values, `pod_start_min_s <= pod_start_max_s`,
    ///   `node_provisioning_min_s <= node_provisioning_max_s`;
    /// - trace: services use `kind = "trace"` curves if and only if a `[trace]` table exists,
    ///   every named service exists in the file, `compress` and `scale` are positive; the file
    ///   is read and validated here, so a missing or corrupt file is reported immediately.
    pub fn from_toml_str(text: &str) -> Result<Self, ScenarioError> {
        Self::parse(text, Path::new("."))
    }

    /// Like [`Scenario::from_toml_str`], resolving the trace path against the file's directory.
    ///
    /// # Errors
    /// I/O errors reading the scenario and every error of [`Scenario::from_toml_str`].
    pub fn from_toml_file(path: impl AsRef<Path>) -> Result<Self, ScenarioError> {
        let path = path.as_ref();
        let text = std::fs::read_to_string(path)?;
        Self::parse(&text, path.parent().unwrap_or_else(|| Path::new(".")))
    }

    fn parse(text: &str, base: &Path) -> Result<Self, ScenarioError> {
        let mut scenario: Self = toml::from_str(text)?;
        scenario.validate()?;
        scenario.attach_trace(base)?;
        Ok(scenario)
    }

    fn attach_trace(&mut self, base: &Path) -> Result<(), ScenarioError> {
        let Some(trace) = &self.trace else {
            return Ok(());
        };
        let file = Arc::new(TraceFile::open(base.join(&trace.path))?);
        let names = self.trace_service_names();
        TraceWorkload::new(Arc::clone(&file), trace.options(names))?;
        self.loaded_trace = Some(file);
        Ok(())
    }

    fn trace_service_names(&self) -> Vec<String> {
        self.services
            .iter()
            .filter_map(|service| service.curve.trace_service())
            .map(str::to_owned)
            .collect()
    }

    fn validate(&self) -> Result<(), ScenarioError> {
        self.validate_shape()?;
        validate_slo(&self.slo)?;
        self.latency.validate()?;
        self.pools.iter().try_for_each(PoolScenario::validate)?;
        self.services
            .iter()
            .try_for_each(ServiceScenario::validate)?;
        self.validate_trace()
    }

    fn validate_trace(&self) -> Result<(), ScenarioError> {
        let trace_curves = self
            .services
            .iter()
            .filter(|service| service.curve.trace_service().is_some())
            .count();
        match &self.trace {
            Some(trace) if trace_curves == self.services.len() => trace.validate(),
            Some(_) => Err(ScenarioError::Invalid(
                "trace: every service must use a `trace` curve when a [trace] table exists"
                    .to_owned(),
            )),
            None if trace_curves > 0 => Err(ScenarioError::Invalid(
                "trace: `trace` curves need a [trace] table".to_owned(),
            )),
            None => Ok(()),
        }
    }

    fn validate_shape(&self) -> Result<(), ScenarioError> {
        let problem = if self.pools.is_empty() {
            Some("no pools")
        } else if self.services.is_empty() {
            Some("no services")
        } else if self.tick_s == 0 {
            Some("tick_s must be positive")
        } else if self.duration_s < self.tick_s {
            Some("duration_s is shorter than one tick")
        } else {
            None
        };
        problem.map_or(Ok(()), |reason| {
            Err(ScenarioError::Invalid(reason.to_owned()))
        })
    }

    #[must_use]
    pub fn steps(&self) -> u64 {
        self.duration_s / self.tick_s
    }

    #[must_use]
    pub fn tick(&self) -> SimDuration {
        SimDuration::from_secs(self.tick_s)
    }

    /// The scenario's true demand for `seed`, also used to drive the simulation; trace
    /// scenarios replay their trace (a `TraceWorkload` over the services' trace names, in
    /// scenario order) and ignore the seed.
    ///
    /// # Panics
    /// Never for a scenario built by the loaders, which validate the trace up front.
    #[must_use]
    pub fn workload(&self, seed: u64) -> Box<dyn WorkloadSource> {
        match (&self.trace, &self.loaded_trace) {
            (Some(trace), Some(file)) => {
                let options = trace.options(self.trace_service_names());
                Box::new(
                    TraceWorkload::new(Arc::clone(file), options)
                        .expect("trace options were validated when the scenario was loaded"),
                )
            }
            _ => self.synthetic_workload(seed),
        }
    }

    fn synthetic_workload(&self, seed: u64) -> Box<dyn WorkloadSource> {
        let services = self
            .services
            .iter()
            .filter_map(|service| Some((service.curve.synthetic(seed)?, service.demand_profile())))
            .collect();
        Box::new(CurveWorkload::new(services))
    }

    pub fn service_ids(&self) -> impl Iterator<Item = ServiceId> {
        (0..).map(ServiceId).take(self.services.len())
    }

    /// # Errors
    /// Propagates engine build errors as [`ScenarioError::Invalid`].
    pub fn build_simulation(&self, seed: u64) -> Result<Simulation, ScenarioError> {
        let builder = SimulationBuilder::new(seed)
            .tick(self.tick())
            .latencies(Box::new(self.latency.model()))
            .workload(self.workload(seed));
        let builder = self
            .pools
            .iter()
            .fold(builder, |builder, pool| builder.pool(pool.spec()));
        let builder =
            self.services
                .iter()
                .zip(self.service_ids())
                .fold(builder, |builder, (service, id)| {
                    builder
                        .service(service.spec())
                        .performance_for(id, service.performance.build())
                });
        builder
            .build()
            .map_err(|error| ScenarioError::Invalid(format!("{error:?}")))
    }
}

fn require(holds: bool, owner: &str, rule: &str) -> Result<(), ScenarioError> {
    if holds {
        Ok(())
    } else {
        Err(ScenarioError::Invalid(format!("{owner}: {rule}")))
    }
}

fn validate_slo(slo: &Slo) -> Result<(), ScenarioError> {
    require(slo.latency_ms > 0.0, "slo", "latency_ms must be positive")?;
    require(
        (0.0..1.0).contains(&slo.max_error_rate),
        "slo",
        "max_error_rate must be in [0, 1)",
    )?;
    require(
        slo.availability_target > 0.0 && slo.availability_target < 1.0,
        "slo",
        "availability_target must be in (0, 1)",
    )
}

impl PoolScenario {
    fn validate(&self) -> Result<(), ScenarioError> {
        let owner = format!("pool `{}`", self.name);
        require(self.cpu_millis > 0, &owner, "cpu_millis must be positive")?;
        require(self.memory_mib > 0, &owner, "memory_mib must be positive")?;
        require(
            self.min_nodes <= self.max_nodes,
            &owner,
            "min_nodes exceeds max_nodes",
        )?;
        require(
            self.initial_nodes <= self.max_nodes,
            &owner,
            "initial_nodes exceeds max_nodes",
        )
    }
}

impl ServiceScenario {
    fn validate(&self) -> Result<(), ScenarioError> {
        let owner = format!("service `{}`", self.name);
        require(
            self.requests_cpu_millis > 0,
            &owner,
            "requests_cpu_millis must be positive",
        )?;
        require(
            self.requests_memory_mib > 0,
            &owner,
            "requests_memory_mib must be positive",
        )?;
        require(
            self.limits_cpu_millis >= self.requests_cpu_millis,
            &owner,
            "limits_cpu_millis is below requests_cpu_millis",
        )?;
        require(
            self.limits_memory_mib >= self.requests_memory_mib,
            &owner,
            "limits_memory_mib is below requests_memory_mib",
        )?;
        require(
            self.cpu_millis_per_request > 0.0,
            &owner,
            "cpu_millis_per_request must be positive",
        )?;
        self.performance.validate(&owner)?;
        self.hpa.validate(&owner)
    }
}

impl PerformanceScenario {
    fn validate(&self, owner: &str) -> Result<(), ScenarioError> {
        match *self {
            Self::Queueing {
                cpu_millis_per_request,
                timeout_ms,
                ..
            } => {
                require(
                    cpu_millis_per_request > 0.0,
                    owner,
                    "queueing cpu_millis_per_request must be positive",
                )?;
                require(
                    timeout_ms > 0.0,
                    owner,
                    "queueing timeout_ms must be positive",
                )
            }
            Self::Utilization { base_latency_ms } => require(
                base_latency_ms > 0.0,
                owner,
                "utilization base_latency_ms must be positive",
            ),
        }
    }
}

impl HpaScenario {
    fn validate(&self, owner: &str) -> Result<(), ScenarioError> {
        require(
            self.target_cpu_utilization > 0.0 && self.target_cpu_utilization <= 1.0,
            owner,
            "hpa target_cpu_utilization must be in (0, 1]",
        )?;
        require(
            self.min_replicas >= 1,
            owner,
            "hpa min_replicas must be at least 1",
        )?;
        require(
            self.min_replicas <= self.max_replicas,
            owner,
            "hpa min_replicas exceeds max_replicas",
        )
    }
}

fn mib_to_bytes(mib: u64) -> u64 {
    mib.saturating_mul(MIB)
}

#[allow(clippy::cast_precision_loss)]
fn mib_to_bytes_f64(mib: f64) -> f64 {
    mib * MIB as f64
}

impl PoolScenario {
    fn spec(&self) -> NodePoolSpec {
        NodePoolSpec {
            name: self.name.clone(),
            allocatable: Resources::new(self.cpu_millis, mib_to_bytes(self.memory_mib)),
            min_nodes: self.min_nodes,
            max_nodes: self.max_nodes,
            initial_nodes: self.initial_nodes,
            price_per_hour: self.price_per_hour,
        }
    }
}

impl ServiceScenario {
    fn spec(&self) -> ServiceSpec {
        ServiceSpec {
            name: self.name.clone(),
            requests: Resources::new(
                self.requests_cpu_millis,
                mib_to_bytes(self.requests_memory_mib),
            ),
            limits: Resources::new(self.limits_cpu_millis, mib_to_bytes(self.limits_memory_mib)),
            initial_replicas: self.initial_replicas,
        }
    }

    fn demand_profile(&self) -> DemandProfile {
        DemandProfile {
            cpu_millis_per_request: self.cpu_millis_per_request,
            memory_base_bytes: mib_to_bytes_f64(self.memory_base_mib),
            memory_bytes_per_rps: mib_to_bytes_f64(self.memory_mib_per_rps),
        }
    }
}

impl CurveScenario {
    fn trace_service(&self) -> Option<&str> {
        match self {
            Self::Trace { service } => Some(service),
            _ => None,
        }
    }

    /// `None` for trace curves, which are replayed by a `TraceWorkload` instead.
    fn synthetic(&self, seed: u64) -> Option<Box<dyn DemandCurve>> {
        Some(match *self {
            Self::Constant { rate } => Box::new(Constant { rate }),
            Self::Step {
                before,
                after,
                at_s,
            } => Box::new(Step {
                before,
                after,
                at: SimTime::from_secs(at_s),
            }),
            Self::Ramp {
                from,
                to,
                start_s,
                end_s,
            } => Box::new(Ramp {
                from,
                to,
                start: SimTime::from_secs(start_s),
                end: SimTime::from_secs(end_s),
            }),
            Self::Sinusoid {
                mean,
                amplitude,
                period_s,
                noise_sd,
            } => Box::new(Sinusoid {
                mean,
                amplitude,
                period: SimDuration::from_secs(period_s),
                noise_sd,
                seed,
            }),
            Self::FlashCrowd {
                base,
                peak,
                start_s,
                decay_s,
            } => Box::new(FlashCrowd {
                base,
                peak,
                start: SimTime::from_secs(start_s),
                decay: SimDuration::from_secs(decay_s),
            }),
            Self::Trace { .. } => return None,
        })
    }
}

impl PerformanceScenario {
    fn build(&self) -> Box<dyn PerformanceModel> {
        match *self {
            Self::Queueing {
                cpu_millis_per_request,
                timeout_ms,
                ca2,
                cs2,
            } => Box::new(QueueingModel::allen_cunneen(
                cpu_millis_per_request,
                timeout_ms,
                ca2,
                cs2,
            )),
            Self::Utilization { base_latency_ms } => Box::new(UtilizationModel { base_latency_ms }),
        }
    }
}
