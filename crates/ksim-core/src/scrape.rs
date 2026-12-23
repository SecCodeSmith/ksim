use std::collections::VecDeque;

use crate::{observation::ScrapeConfig, performance::ServiceSignals, time::SimTime};

/// What one scrape records about a service, so both values share the same lag.
#[derive(Debug, Clone, Copy, Default)]
pub(crate) struct ServiceSample {
    pub(crate) signals: ServiceSignals,
    pub(crate) offered_rps: f64,
}

/// Metrics pipeline: snapshots are taken on the scrape grid and consumers read the snapshot
/// `lag_scrapes` scrapes behind the newest one.
#[derive(Debug)]
pub(crate) struct MetricsPipeline {
    config: ScrapeConfig,
    history: VecDeque<Vec<ServiceSample>>,
    published: Vec<ServiceSample>,
}

impl MetricsPipeline {
    pub(crate) fn new(config: ScrapeConfig, services: usize) -> Self {
        Self {
            config,
            history: VecDeque::new(),
            published: vec![ServiceSample::default(); services],
        }
    }

    pub(crate) fn scrape(&mut self, now: SimTime, samples: &[ServiceSample]) {
        if !self.is_scrape_time(now) {
            return;
        }
        let retained = self.lag() + 1;
        let mut snapshot = if self.history.len() >= retained {
            self.history.pop_front().unwrap_or_default()
        } else {
            Vec::new()
        };
        snapshot.clear();
        snapshot.extend_from_slice(samples);
        self.history.push_back(snapshot);
        while self.history.len() > retained {
            self.history.pop_front();
        }
        if self.history.len() == retained {
            self.published.clone_from(&self.history[0]);
        }
    }

    pub(crate) fn published(&self) -> &[ServiceSample] {
        &self.published
    }

    fn lag(&self) -> usize {
        self.config.lag_scrapes as usize
    }

    fn is_scrape_time(&self, now: SimTime) -> bool {
        match self.config.resolution.as_millis() {
            0 => true,
            resolution => now.as_millis().is_multiple_of(resolution),
        }
    }
}
