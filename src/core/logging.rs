//! Logging: a bounded in-memory ring for the UI plus a session file on disk.
//!
//! The ring keeps the last N lines so the log strip can render without touching the disk; the
//! file is the durable copy, written beside the executable in `logs\`.

use std::collections::VecDeque;
use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use windows::Win32::Foundation::SYSTEMTIME;
use windows::Win32::System::SystemInformation::GetLocalTime;

/// Keep this many session logs; older ones are removed at startup.
const KEEP_LOGS: usize = 20;

#[derive(Clone)]
pub struct Log {
    lines: Arc<Mutex<VecDeque<String>>>,
    file: Arc<Mutex<Option<File>>>,
    path: Arc<Mutex<Option<PathBuf>>>,
    started: Instant,
    capacity: usize,
}

fn local_stamp() -> String {
    let now: SYSTEMTIME = unsafe { GetLocalTime() };
    format!(
            "{:04}-{:02}-{:02} {:02}:{:02}:{:02}",
        now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute, now.wSecond
    )
}

fn prune(directory: &Path) {
    let Ok(entries) = std::fs::read_dir(directory) else {
        return;
    };
    let mut logs: Vec<PathBuf> = entries
        .filter_map(|entry| entry.ok())
        .map(|entry| entry.path())
        .filter(|path| {
            path.extension().map(|ext| ext == "log").unwrap_or(false)
                && path
                    .file_name()
                    .and_then(|name| name.to_str())
                    .map(|name| name.starts_with("aelivrya_"))
                    .unwrap_or(false)
        })
        .collect();

    if logs.len() <= KEEP_LOGS {
        return;
    }
    logs.sort();
    for stale in &logs[..logs.len() - KEEP_LOGS] {
        let _ = std::fs::remove_file(stale);
    }
}

impl Log {
    /// In-memory only, used by tests and the probe.
    pub fn new(capacity: usize) -> Self {
        Self {
            lines: Arc::new(Mutex::new(VecDeque::with_capacity(capacity))),
            file: Arc::new(Mutex::new(None)),
            path: Arc::new(Mutex::new(None)),
            started: Instant::now(),
            capacity,
        }
    }

    /// In-memory plus `logs\aelivrya_<timestamp>.log` under `directory`.
    pub fn to_disk(capacity: usize, directory: &Path) -> Self {
        let log = Self::new(capacity);
        let logs_dir = directory.join("logs");
        if std::fs::create_dir_all(&logs_dir).is_err() {
            return log;
        }
        prune(&logs_dir);

        let name = format!(
            "aelivrya_{}.log",
            local_stamp().replace([' ', ':'], "_").replace('-', "")
        );
        let path = logs_dir.join(name);
        if let Ok(file) = OpenOptions::new().create(true).append(true).open(&path) {
            if let Ok(mut slot) = log.file.lock() {
                *slot = Some(file);
            }
            if let Ok(mut slot) = log.path.lock() {
                *slot = Some(path.clone());
            }
        }
        log
    }

    pub fn path(&self) -> Option<PathBuf> {
        self.path.lock().ok().and_then(|slot| slot.clone())
    }

    pub fn push(&self, level: &str, message: impl Into<String>) {
        let message = message.into();
        let elapsed = self.started.elapsed().as_secs();
        let ring_line = format!(
            "[{:02}:{:02}] {:<5} {}",
            elapsed / 60,
            elapsed % 60,
            level,
            message
        );

        if let Ok(mut lines) = self.lines.lock() {
            if lines.len() == self.capacity {
                lines.pop_front();
            }
            lines.push_back(ring_line);
        }

        if let Ok(mut slot) = self.file.lock() {
            if let Some(file) = slot.as_mut() {
                let _ = writeln!(file, "{} {:<5} {}", local_stamp(), level, message);
                let _ = file.flush();
            }
        }
    }

    pub fn info(&self, message: impl Into<String>) {
        self.push("INFO", message);
    }

    pub fn warn(&self, message: impl Into<String>) {
        self.push("WARN", message);
    }

    pub fn error(&self, message: impl Into<String>) {
        self.push("ERROR", message);
    }

    pub fn debug(&self, message: impl Into<String>) {
        self.push("DEBUG", message);
    }

    pub fn snapshot(&self) -> Vec<String> {
        self.lines
            .lock()
            .map(|lines| lines.iter().cloned().collect())
            .unwrap_or_default()
    }

    pub fn last(&self) -> Option<String> {
        self.lines.lock().ok().and_then(|lines| lines.back().cloned())
    }
}
