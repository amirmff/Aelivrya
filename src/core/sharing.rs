//! Sharing orchestration: resolves the source and sink from config, then drives WinRT.
//!
//! The state machine and failure taxonomy follow `docs/DESIGN.md`.

use std::sync::{Arc, Mutex};

use super::config::{Config, SourceMode};
use super::logging::Log;
use super::tethering;

#[derive(Clone, Debug, PartialEq)]
pub enum ShareState {
    Stopped,
    Starting,
    Running { clients: u32 },
    Stopping,
    Error(String),
}

impl ShareState {
    pub fn word(&self) -> &'static str {
        match self {
            Self::Stopped => "Ready",
            Self::Starting => "Starting",
            Self::Running { .. } => "Sharing",
            Self::Stopping => "Stopping",
            Self::Error(_) => "Error",
        }
    }

    pub fn sub(&self) -> &'static str {
        match self {
            Self::Stopped => "idle",
            Self::Starting => "negotiating",
            Self::Running { .. } => "live",
            Self::Stopping => "tearing down",
            Self::Error(_) => "failed",
        }
    }
}

/// What the last start actually produced — shown in telemetry instead of the requested values.
#[derive(Clone, Debug, Default)]
pub struct Running {
    pub hotspot_adapter: String,
    pub requested_adapter: String,
    pub matches_request: bool,
}

pub struct Sharing {
    state: Arc<Mutex<ShareState>>,
    busy: Arc<Mutex<bool>>,
    running_info: Arc<Mutex<Running>>,
    log: Log,
}

impl Sharing {
    pub fn new(log: Log) -> Self {
        Self {
            state: Arc::new(Mutex::new(ShareState::Stopped)),
            busy: Arc::new(Mutex::new(false)),
            running_info: Arc::new(Mutex::new(Running::default())),
            log,
        }
    }

    pub fn state(&self) -> ShareState {
        self.state
            .lock()
            .map(|s| s.clone())
            .unwrap_or(ShareState::Stopped)
    }

    pub fn running_info(&self) -> Running {
        self.running_info
            .lock()
            .map(|r| r.clone())
            .unwrap_or_default()
    }

    pub fn is_busy(&self) -> bool {
        self.busy.lock().map(|b| *b).unwrap_or(false)
    }

    pub fn is_running(&self) -> bool {
        matches!(self.state(), ShareState::Running { .. })
    }

    fn set(&self, state: ShareState) {
        self.log
            .debug(format!("[state] {}", state.word().to_lowercase()));
        if let Ok(mut slot) = self.state.lock() {
            *slot = state;
        }
    }

    /// Fill in the hotspot adapter once Windows assigns the gateway address (it lags start).
    pub fn refresh_observed_adapter(&self) {
        if let Some(adapter) = crate::core::net::hotspot_adapter() {
            if let Ok(mut info) = self.running_info.lock() {
                if info.hotspot_adapter.is_empty() {
                    info.hotspot_adapter = adapter.name.clone();
                    info.matches_request = info.requested_adapter.is_empty()
                        || info.requested_adapter.eq_ignore_ascii_case(&adapter.name);
                }
            }
        }
    }

    pub fn refresh_state_from_system(&self) {
        if tethering::is_on() && !self.is_busy() {
            self.set(ShareState::Running {
                clients: tethering::client_count(),
            });
        }
    }

    /// Start sharing. `proxy` carries (host, port) when in proxy mode.
    pub fn start(&self, cfg: &Config) {
        if self.is_busy() {
            return;
        }

        let mode = cfg.source_mode();
        let source_guid = match mode {
            SourceMode::Vpn => cfg.source_adapter_guid.clone(),
            SourceMode::Proxy => String::new(),
        };
        let hotspot_guid = cfg.hotspot_adapter_guid.clone();
        let ssid = cfg.hotspot_ssid.clone();
        let password = cfg.hotspot_password.clone();
        let band = cfg.hotspot_band.clone();
        let proxy = (cfg.proxy_host.clone(), cfg.proxy_port);

        let log = self.log.clone();
        let state = Arc::clone(&self.state);
        let busy = Arc::clone(&self.busy);
        let info = Arc::clone(&self.running_info);

        if let Ok(mut b) = busy.lock() {
            *b = true;
        }
        self.set(ShareState::Starting);

        std::thread::spawn(move || {
            let started = std::time::Instant::now();
            log.info(match mode {
                SourceMode::Vpn => "Source: VPN adapter".to_string(),
                SourceMode::Proxy => format!(
                    "Source: proxy {}:{}",
                    if proxy.0.is_empty() { "127.0.0.1" } else { &proxy.0 },
                    proxy.1
                ),
            });

            if mode == SourceMode::Proxy {
                log.info("Proxy mode: clients must set this PC as their HTTP proxy.");
            }

            let source = if source_guid.is_empty() {
                None
            } else {
                Some(source_guid.as_str())
            };
            let hotspot = if hotspot_guid.is_empty() {
                None
            } else {
                Some(hotspot_guid.as_str())
            };

            let result = tethering::start(source, hotspot, &ssid, &password, &band);
            let next = match result {
                Ok(outcome) => {
                    log.info(format!(
                        "Hotspot up: SSID '{}' after {} ms",
                        outcome.ssid,
                        started.elapsed().as_millis()
                    ));
                    if !outcome.actual_adapter.is_empty() {
                        log.info(format!(
                            "Hotspot adapter: '{}' (requested '{}', match: {})",
                            outcome.actual_adapter,
                            if outcome.requested_adapter.is_empty() {
                                "Auto"
                            } else {
                                &outcome.requested_adapter
                            },
                            outcome.matches_request
                        ));
                        if !outcome.matches_request {
                            log.warn(
                                "Windows did not tether on the requested adapter; see the observed one above.",
                            );
                        }
                    }
                    if let Ok(mut slot) = info.lock() {
                        *slot = Running {
                            hotspot_adapter: outcome.actual_adapter.clone(),
                            requested_adapter: outcome.requested_adapter.clone(),
                            matches_request: outcome.matches_request,
                        };
                    }
                    ShareState::Running {
                        clients: tethering::client_count(),
                    }
                }
                Err(message) => {
                    log.error(format!("Start failed: {message}"));
                    ShareState::Error(message)
                }
            };

            if let Ok(mut slot) = state.lock() {
                *slot = next;
            }
            if let Ok(mut b) = busy.lock() {
                *b = false;
            }
        });
    }

    pub fn stop(&self) {
        if self.is_busy() {
            return;
        }

        let log = self.log.clone();
        let state = Arc::clone(&self.state);
        let busy = Arc::clone(&self.busy);
        let info = Arc::clone(&self.running_info);

        if let Ok(mut b) = busy.lock() {
            *b = true;
        }
        self.set(ShareState::Stopping);

        std::thread::spawn(move || {
            match tethering::stop() {
                Ok(()) => log.info("Hotspot stopped (verified off)."),
                Err(message) => log.warn(format!("Stop reported: {message}")),
            }
            if let Ok(mut slot) = info.lock() {
                *slot = Running::default();
            }
            if let Ok(mut slot) = state.lock() {
                *slot = ShareState::Stopped;
            }
            if let Ok(mut b) = busy.lock() {
                *b = false;
            }
        });
    }
}
