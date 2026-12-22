//! Platform-facing core: configuration, logging, networking and sharing.

pub mod access;
pub mod config;
pub mod ics;
pub mod logging;
pub mod net;
pub mod overlay;
pub mod relay;
pub mod sha256;
pub mod sharing;
pub mod update;
pub mod tethering;
pub mod traffic;

use std::path::PathBuf;

/// Directory the app writes `config.json` and `logs\` into — next to the executable, so a
/// portable folder keeps its state when moved.
pub fn app_dir() -> PathBuf {
    std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(|dir| dir.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."))
}
