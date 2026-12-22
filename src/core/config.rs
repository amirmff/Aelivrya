//! Persisted settings. Adapters are stored as interface GUIDs, never as names.

use std::path::PathBuf;

use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum SourceMode {
    Vpn,
    Proxy,
}

impl SourceMode {
    pub fn from_config(value: &str) -> Self {
        if value == "proxy" {
            Self::Proxy
        } else {
            Self::Vpn
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Vpn => "vpn",
            Self::Proxy => "proxy",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Vpn => "VPN",
            Self::Proxy => "PROXY",
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct Config {
    /// "vpn" or "proxy"
    pub source_mode: String,
    /// Interface GUID of the adapter whose traffic is shared.
    pub source_adapter_guid: String,
    /// Proxy source (used when source_mode == "proxy").
    pub proxy_host: String,
    pub proxy_port: u16,
    /// Interface GUID of the adapter that broadcasts the hotspot; empty means Auto.
    pub hotspot_adapter_guid: String,

    pub hotspot_ssid: String,
    pub hotspot_password: String,
    pub hotspot_band: String,

    pub relay_port: u16,

    pub max_devices: u32,
    pub whitelist_only: bool,
    pub whitelist_macs: String,
    pub banned_macs: String,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            source_mode: "vpn".into(),
            source_adapter_guid: String::new(),
            proxy_host: "127.0.0.1".into(),
            proxy_port: 20808,
            hotspot_adapter_guid: String::new(),
            hotspot_ssid: "Aelivrya".into(),
            hotspot_password: "ChangeMe123!".into(),
            hotspot_band: "2.4".into(),
            relay_port: 8888,
            max_devices: 0,
            whitelist_only: false,
            whitelist_macs: String::new(),
            banned_macs: String::new(),
        }
    }
}

impl Config {
    pub fn path() -> PathBuf {
        crate::core::app_dir().join("config.json")
    }

    pub fn source_mode(&self) -> SourceMode {
        SourceMode::from_config(&self.source_mode)
    }

    pub fn load() -> Self {
        std::fs::read_to_string(Self::path())
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default()
    }

    pub fn save(&self) -> std::io::Result<()> {
        let text = serde_json::to_string_pretty(self)?;
        std::fs::write(Self::path(), text)
    }
}
