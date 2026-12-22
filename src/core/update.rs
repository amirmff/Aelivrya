//! Update checking and self-replacement against this project's GitHub releases.
//!
//! HTTP is WinRT's `HttpClient` (no TLS crate to compile), the digest is checked with the local
//! SHA-256, and the swap is done by a tiny `.cmd` helper that waits for this process to exit —
//! no PowerShell anywhere in the path.

use std::path::{Path, PathBuf};

use windows::core::HSTRING;
use windows::Foundation::Uri;
use windows::Web::Http::HttpClient;

use super::sha256;

pub const REPO: &str = "amirmff/Aelivrya";
pub const ASSET_NAME: &str = "Aelivrya.exe";
const USER_AGENT: &str = "Aelivrya-Updater";

#[derive(Clone, Debug)]
pub struct Release {
    pub version: String,
    pub tag: String,
    pub notes: String,
    pub asset_url: String,
    pub size: u64,
    pub digest: String,
    pub page: String,
}

pub fn parse_version(value: &str) -> (u32, u32, u32) {
    let mut parts = value.trim_start_matches(['v', 'V']).split(['.', '-', '+']);
    let mut next = || {
        parts
            .next()
            .and_then(|part| {
                part.chars()
                    .take_while(|c| c.is_ascii_digit())
                    .collect::<String>()
                    .parse()
                    .ok()
            })
            .unwrap_or(0)
    };
    (next(), next(), next())
}

pub fn is_newer(remote: &str, current: &str) -> bool {
    parse_version(remote) > parse_version(current)
}

fn api_url() -> String {
    std::env::var("AELIVRYA_UPDATE_API")
        .unwrap_or_else(|_| format!("https://api.github.com/repos/{REPO}/releases/latest"))
}

fn client() -> Result<HttpClient, String> {
    // WinRT needs an apartment on this thread before any object can be created.
    windows::core::init_mta().map_err(|e| format!("WinRT init: {e}"))?;
    let client = HttpClient::new().map_err(|e| format!("HTTP client: {e}"))?;

    // GitHub rejects requests without a User-Agent (403).
    if let Ok(headers) = client.DefaultRequestHeaders() {
        let _ = headers
            .UserAgent()
            .and_then(|agent| agent.TryParseAdd(&HSTRING::from(USER_AGENT)));
        let _ = headers.Append(
            &HSTRING::from("Accept"),
            &HSTRING::from("application/vnd.github+json"),
        );
    }
    Ok(client)
}

fn get_text(url: &str) -> Result<String, String> {
    let client = client()?;
    let uri = Uri::CreateUri(&HSTRING::from(url)).map_err(|e| format!("bad url: {e}"))?;
    let response = client
        .GetAsync(&uri)
        .map_err(|e| format!("request: {e}"))?
        .join()
        .map_err(|e| format!("request failed: {e}"))?;

    let code = response
        .StatusCode()
        .map(|status| status.0)
        .unwrap_or_default();
    let content = response.Content().map_err(|e| format!("content: {e}"))?;
    let text = content
        .ReadAsStringAsync()
        .map_err(|e| format!("read: {e}"))?
        .join()
        .map_err(|e| format!("read failed: {e}"))?;

    if !(200..300).contains(&code) {
        let detail: String = text.to_string_lossy().chars().take(160).collect();
        return Err(format!("HTTP {code}: {detail}"));
    }
    Ok(text.to_string_lossy())
}

/// Newer release info, or `None` when this build is current (or the check fails — an update
/// check must never be the reason the app misbehaves).
pub fn check(current: &str) -> Option<Release> {
    check_result(current).ok().flatten()
}

/// Same as [`check`] but surfaces why it failed, for diagnostics and `--check-update`.
pub fn check_result(current: &str) -> Result<Option<Release>, String> {
    let body = get_text(&api_url())?;
    let json: serde_json::Value =
        serde_json::from_str(&body).map_err(|e| format!("release json: {e}"))?;

    let tag = json
        .get("tag_name")
        .and_then(|value| value.as_str())
        .ok_or("release has no tag_name")?
        .to_string();
    if !is_newer(&tag, current) {
        return Ok(None);
    }

    let assets = json
        .get("assets")
        .and_then(|value| value.as_array())
        .ok_or("release has no assets")?;
    let asset = assets
        .iter()
        .find(|a| a.get("name").and_then(|n| n.as_str()) == Some(ASSET_NAME))
        .ok_or_else(|| format!("release {tag} has no {ASSET_NAME} asset"))?;

    Ok(Some(Release {
        version: tag.trim_start_matches(['v', 'V']).to_string(),
        tag,
        notes: json
            .get("body")
            .and_then(|b| b.as_str())
            .unwrap_or_default()
            .trim()
            .to_string(),
        asset_url: asset
            .get("browser_download_url")
            .and_then(|u| u.as_str())
            .unwrap_or_default()
            .to_string(),
        size: asset
            .get("size")
            .and_then(|s| s.as_u64())
            .unwrap_or(0),
        digest: asset
            .get("digest")
            .and_then(|d| d.as_str())
            .unwrap_or_default()
            .to_string(),
        page: json
            .get("html_url")
            .and_then(|u| u.as_str())
            .unwrap_or_default()
            .to_string(),
    }))
}

/// Download the release executable into the temp directory.
pub fn download(url: &str) -> Result<PathBuf, String> {
    use windows::Storage::Streams::DataReader;

    let client = client()?;
    let uri = Uri::CreateUri(&HSTRING::from(url)).map_err(|e| format!("bad url: {e}"))?;
    let response = client
        .GetAsync(&uri)
        .map_err(|e| format!("request: {e}"))?
        .join()
        .map_err(|e| format!("download failed: {e}"))?;

    let code = response
        .StatusCode()
        .map(|status| status.0)
        .unwrap_or_default();
    if !(200..300).contains(&code) {
        return Err(format!("download returned HTTP {code}"));
    }

    let content = response.Content().map_err(|e| format!("content: {e}"))?;
    let buffer = content
        .ReadAsBufferAsync()
        .map_err(|e| format!("read: {e}"))?
        .join()
        .map_err(|e| format!("read failed: {e}"))?;

    let length = buffer.Length().map_err(|e| format!("length: {e}"))? as usize;
    let reader = DataReader::FromBuffer(&buffer).map_err(|e| format!("reader: {e}"))?;
    let mut bytes = vec![0u8; length];
    reader
        .ReadBytes(&mut bytes)
        .map_err(|e| format!("read bytes: {e}"))?;

    let path = std::env::temp_dir().join("Aelivrya-update.exe");
    std::fs::write(&path, &bytes).map_err(|e| format!("write: {e}"))?;
    Ok(path)
}

/// Compare the downloaded file against the `sha256:` digest GitHub publishes for the asset.
/// A release without a digest is accepted rather than blocked, but it is logged as such.
pub fn verify(path: &Path, digest: &str) -> Result<bool, String> {
    let Some(expected) = digest.strip_prefix("sha256:") else {
        return Ok(true);
    };
    let bytes = std::fs::read(path).map_err(|e| format!("read: {e}"))?;
    Ok(sha256::hex_of(&bytes) == expected.trim().to_ascii_lowercase())
}

/// Replace `target` with `new_exe` after this process exits, then restart it.
pub fn install(new_exe: &Path, target: &Path) -> Result<(), String> {
    let helper = std::env::temp_dir().join("aelivrya-update.cmd");
    let script = format!(
        "@echo off\r\n\
:wait\r\n\
tasklist /FI \"PID eq {pid}\" 2>nul | find \"{pid}\" >nul\r\n\
if not errorlevel 1 (\r\n\
  timeout /t 1 /nobreak >nul\r\n\
  goto wait\r\n\
)\r\n\
move /y \"{new}\" \"{target}\" >nul\r\n\
start \"\" \"{target}\"\r\n\
del \"%~f0\" >nul 2>&1\r\n",
        pid = std::process::id(),
        new = new_exe.display(),
        target = target.display(),
    );
    std::fs::write(&helper, script).map_err(|e| format!("helper: {e}"))?;

    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;

    std::process::Command::new("cmd.exe")
        .args(["/c", &helper.display().to_string()])
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()
        .map_err(|e| format!("start helper: {e}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn version_ordering() {
        assert!(is_newer("v0.2.0", "0.1.0"));
        assert!(is_newer("1.0.0", "0.9.9"));
        assert!(!is_newer("0.1.0", "0.1.0"));
        assert!(!is_newer("0.1.0", "0.2.0"));
        assert_eq!(parse_version("v1.2.3"), (1, 2, 3));
        assert_eq!(parse_version("0.1.0-beta"), (0, 1, 0));
    }

    #[test]
    fn digest_matches_github_format() {
        // "abc" as GitHub would publish it
        let digest = "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        let path = std::env::temp_dir().join("aelivrya-digest-test.bin");
        std::fs::write(&path, b"abc").unwrap();
        assert!(verify(&path, digest).unwrap());
        assert!(!verify(&path, "sha256:0000").unwrap());
        assert!(verify(&path, "").unwrap());
        let _ = std::fs::remove_file(path);
    }
}
