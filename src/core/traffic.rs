//! Traffic accounting for the hotspot interface.
//!
//! Windows exposes byte counters per **interface**, not per client, so totals and rates are real
//! while per-device figures are not available from the OS. The UI says so instead of inventing
//! numbers.

use std::collections::VecDeque;
use std::time::Instant;

use super::net;

const HISTORY: usize = 90;

#[derive(Clone, Debug, Default)]
pub struct Traffic {
    pub total_in: u64,
    pub total_out: u64,
    pub rate_in: f64,
    pub rate_out: f64,
    pub peak_in: f64,
    pub peak_out: f64,
    pub history_in: VecDeque<f32>,
    pub history_out: VecDeque<f32>,
    pub sampled: bool,
}

pub struct Meter {
    traffic: Traffic,
    last: Option<(u64, u64, Instant)>,
    interface: String,
}

impl Meter {
    pub fn new() -> Self {
        Self {
            traffic: Traffic::default(),
            last: None,
            interface: String::new(),
        }
    }

    pub fn traffic(&self) -> &Traffic {
        &self.traffic
    }

    pub fn reset(&mut self) {
        self.traffic = Traffic::default();
        self.last = None;
        self.interface.clear();
    }

    /// Sample the interface. Returns true when a new rate was produced.
    pub fn sample(&mut self, guid: &str) -> bool {
        if guid.is_empty() {
            self.reset();
            return false;
        }

        let Some(stats) = net::stats_for(guid) else {
            return false;
        };

        if self.interface != stats.guid {
            self.interface = stats.guid.clone();
            self.traffic = Traffic::default();
            self.last = None;
        }

        let now = Instant::now();
        let produced = if let Some((last_in, last_out, at)) = self.last {
            let elapsed = now.duration_since(at).as_secs_f64();
            if elapsed >= 0.25 {
                let in_delta = stats.in_bytes.saturating_sub(last_in) as f64;
                let out_delta = stats.out_bytes.saturating_sub(last_out) as f64;
                self.traffic.rate_in = in_delta / elapsed;
                self.traffic.rate_out = out_delta / elapsed;
                self.traffic.peak_in = self.traffic.peak_in.max(self.traffic.rate_in);
                self.traffic.peak_out = self.traffic.peak_out.max(self.traffic.rate_out);
                push(&mut self.traffic.history_in, self.traffic.rate_in);
                push(&mut self.traffic.history_out, self.traffic.rate_out);
                self.last = Some((stats.in_bytes, stats.out_bytes, now));
                true
            } else {
                false
            }
        } else {
            self.last = Some((stats.in_bytes, stats.out_bytes, now));
            false
        };

        self.traffic.total_in = stats.in_bytes;
        self.traffic.total_out = stats.out_bytes;
        self.traffic.sampled = true;
        produced
    }
}

fn push(history: &mut VecDeque<f32>, value: f64) {
    if history.len() == HISTORY {
        history.pop_front();
    }
    history.push_back(value as f32);
}

/// Human-readable byte count, e.g. `1.24 GB`.
pub fn bytes(value: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KB", "MB", "GB", "TB"];
    let mut size = value as f64;
    let mut unit = 0;
    while size >= 1024.0 && unit < UNITS.len() - 1 {
        size /= 1024.0;
        unit += 1;
    }
    if unit == 0 {
        format!("{}{}", value, UNITS[0])
    } else {
        format!("{size:.2} {}", UNITS[unit])
    }
}

/// Bytes per second, e.g. `842 KB/s`.
pub fn rate(value: f64) -> String {
    if value < 1.0 {
        return "0 B/s".into();
    }
    format!("{}/s", bytes(value as u64))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn formats_sizes_and_rates() {
        assert_eq!(bytes(0), "0B");
        assert_eq!(bytes(999), "999B");
        assert_eq!(bytes(1024), "1.00 KB");
        assert_eq!(bytes(1024 * 1024 * 3 / 2), "1.50 MB");
        assert_eq!(rate(0.0), "0 B/s");
        assert_eq!(rate(2048.0), "2.00 KB/s");
    }
}
