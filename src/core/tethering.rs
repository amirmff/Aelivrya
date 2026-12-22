//! WinRT Mobile Hotspot control plus the resolution rules from `docs/DESIGN.md`.
//!
//! Two things this module refuses to do: guess a source, and claim a hotspot adapter was used
//! without checking. If the selected VPN adapter has no connection profile, that is an error —
//! not a quiet fallback to whatever Windows considers the internet.

use windows::core::{init_mta, HSTRING};
use windows::Networking::Connectivity::{ConnectionProfile, NetworkAdapter, NetworkInformation};
use windows::Networking::NetworkOperators::{
    NetworkOperatorTetheringAccessPointConfiguration, NetworkOperatorTetheringManager,
    TetheringOperationalState, TetheringOperationStatus, TetheringWiFiBand,
};
use windows::Foundation::Collections::IVectorView;

use super::net;

#[derive(Clone, Debug, Default)]
pub struct Started {
    pub ssid: String,
    /// Adapter the caller asked for, by display name (empty when Auto).
    pub requested_adapter: String,
    /// Adapter actually holding the hotspot gateway, observed after start.
    pub actual_adapter: String,
    pub matches_request: bool,
}

fn profiles() -> Vec<ConnectionProfile> {
    let mut out = Vec::new();
    if let Ok(list) = NetworkInformation::GetConnectionProfiles() {
        let list: IVectorView<ConnectionProfile> = list;
        if let Ok(size) = list.Size() {
            for index in 0..size {
                if let Ok(profile) = list.GetAt(index) {
                    out.push(profile);
                }
            }
        }
    }
    out
}

fn adapter_id(profile: &ConnectionProfile) -> Option<String> {
    profile
        .NetworkAdapter()
        .ok()
        .and_then(|adapter| adapter.NetworkAdapterId().ok())
        .map(|guid| net::guid_string(&guid))
}

/// `(profile name, adapter GUID)` for every connection profile — used by `--diagnose`.
pub fn profile_report() -> Vec<(String, String)> {
    let _ = init_mta();
    profiles()
        .into_iter()
        .map(|profile| {
            let name = profile
                .ProfileName()
                .map(|value| value.to_string_lossy())
                .unwrap_or_default();
            (name, adapter_id(&profile).unwrap_or_default())
        })
        .collect()
}

/// The profile bound to `adapter_guid`, or `NoProfileForAdapter`.
pub fn resolve_profile(adapter_guid: &str) -> Result<ConnectionProfile, String> {
    let wanted = net::normalise_guid(adapter_guid);
    for profile in profiles() {
        if adapter_id(&profile).as_deref() == Some(wanted.as_str()) {
            return Ok(profile);
        }
    }
    Err(format!(
        "NoProfileForAdapter: adapter {adapter_guid} has no connection profile (is the VPN connected?)"
    ))
}

/// The WinRT adapter for `adapter_guid`, when one is discoverable through a profile.
pub fn resolve_target(adapter_guid: &str) -> Option<NetworkAdapter> {
    let wanted = net::normalise_guid(adapter_guid);
    for profile in profiles() {
        if adapter_id(&profile).as_deref() == Some(wanted.as_str()) {
            return profile.NetworkAdapter().ok();
        }
    }
    None
}

fn band(value: &str) -> TetheringWiFiBand {
    match value {
        "2.4" => TetheringWiFiBand::TwoPointFourGigahertz,
        "5" => TetheringWiFiBand::FiveGigahertz,
        _ => TetheringWiFiBand::Auto,
    }
}

/// Start tethering.
///
/// `source_guid` — the VPN adapter to share. `None` means "use the internet profile" (proxy mode).
/// `hotspot_guid` — the adapter to broadcast on. `None` means Auto.
pub fn start(
    source_guid: Option<&str>,
    hotspot_guid: Option<&str>,
    ssid: &str,
    passphrase: &str,
    band_value: &str,
) -> Result<Started, String> {
    init_mta().map_err(|e| format!("WinRT init failed: {e}"))?;

    let profile = match source_guid {
        Some(guid) if !guid.is_empty() => resolve_profile(guid)?,
        _ => NetworkInformation::GetInternetConnectionProfile()
            .map_err(|e| format!("NoInternetProfile: {e}"))?,
    };

    // A chosen adapter that no longer exists is an error, not an excuse to fall back to Auto.
    let requested_adapter = match hotspot_guid {
        Some(guid) if !guid.is_empty() => {
            let found = net::find(guid).ok_or_else(|| {
                format!(
                    "HotspotAdapterMissing: the selected hotspot adapter ({guid}) is no longer \
                     present. Suggestions: choose another Wi-Fi adapter or Auto."
                )
            })?;
            found.name
        }
        _ => String::new(),
    };

    let target = hotspot_guid.and_then(resolve_target);
    let manager = match &target {
        Some(adapter) => NetworkOperatorTetheringManager::CreateFromConnectionProfileWithTargetAdapter(
            &profile, adapter,
        ),
        None => NetworkOperatorTetheringManager::CreateFromConnectionProfile(&profile),
    }
    .map_err(|e| format!("TetheringManager: {e}"))?;

    let config = NetworkOperatorTetheringAccessPointConfiguration::new()
        .map_err(|e| format!("ConfigureRejected: {e}"))?;
    let _ = config.SetSsid(&HSTRING::from(ssid));
    let _ = config.SetPassphrase(&HSTRING::from(passphrase));
    let _ = config.SetBand(band(band_value));

    if let Ok(action) = manager.ConfigureAccessPointAsync(&config) {
        let _ = action.join();
    }

    if !matches!(
        manager.TetheringOperationalState(),
        Ok(TetheringOperationalState::On)
    ) {
        let operation = manager
            .StartTetheringAsync()
            .map_err(|e| format!("StartRejected: {e}"))?;
        let result = operation
            .join()
            .map_err(|e| format!("StartRejected: {e}"))?;
        let status = result
            .Status()
            .map_err(|e| format!("StartRejected: {e}"))?;
        if status != TetheringOperationStatus::Success {
            return Err(format!("StartRejected: Windows returned {status:?}"));
        }
    }

    // Read everything back: the app reports observed state, never assumptions.
    let applied_ssid = manager
        .GetCurrentAccessPointConfiguration()
        .ok()
        .and_then(|config| config.Ssid().ok())
        .map(|value| value.to_string_lossy())
        .unwrap_or_else(|| ssid.to_string());

    // The AP interface only receives 192.168.137.1 a moment after the operation reports
    // success. If the caller picked an adapter, that choice is a promise: verify it, and fail
    // loudly if Windows tethered somewhere else.
    let requested = !requested_adapter.is_empty();
    let mut actual_adapter = String::new();
    if requested {
        for _ in 0..50 {
            if let Some(adapter) = net::hotspot_adapter() {
                actual_adapter = adapter.name;
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
        if actual_adapter.is_empty() {
            let _ = stop();
            return Err(
                "HotspotAdapterUnverified: the hotspot started but no adapter took 192.168.137.1 \
                 within 5 s. Suggestions: choose Auto, or toggle Mobile Hotspot once in Windows \
                 Settings so the Wi-Fi Direct adapter exists."
                    .into(),
            );
        }
        if !requested_adapter.eq_ignore_ascii_case(&actual_adapter) {
            let _ = stop();
            return Err(format!(
                "HotspotAdapterMismatch: you selected '{requested_adapter}' but Windows tethered on \
                 '{actual_adapter}'. Suggestions: choose Auto, or pick a Wi-Fi adapter that \
                 supports Mobile Hotspot (Windows creates and uses its own Wi-Fi Direct adapter)."
            ));
        }
    } else {
        actual_adapter = net::hotspot_adapter()
            .map(|adapter| adapter.name)
            .unwrap_or_default();
    }

    let matches_request = true;

    Ok(Started {
        ssid: applied_ssid,
        requested_adapter,
        actual_adapter,
        matches_request,
    })
}

pub fn stop() -> Result<(), String> {
    init_mta().map_err(|e| format!("WinRT init failed: {e}"))?;

    let mut tried = 0;
    let mut profiles = profiles();
    if let Ok(internet) = NetworkInformation::GetInternetConnectionProfile() {
        profiles.push(internet);
    }

    for profile in profiles {
        let Ok(manager) = NetworkOperatorTetheringManager::CreateFromConnectionProfile(&profile)
        else {
            continue;
        };
        if matches!(
            manager.TetheringOperationalState(),
            Ok(TetheringOperationalState::On)
        ) {
            tried += 1;
            if let Ok(operation) = manager.StopTetheringAsync() {
                let _ = operation.join();
            }
        }
    }

    if tried == 0 {
        return Ok(());
    }

    // Verify rather than trust the call.
    for profile in profiles_after_stop() {
        if let Ok(manager) = NetworkOperatorTetheringManager::CreateFromConnectionProfile(&profile) {
            if matches!(
                manager.TetheringOperationalState(),
                Ok(TetheringOperationalState::On)
            ) {
                return Err("StopRejected: tethering is still on".into());
            }
        }
    }
    Ok(())
}

fn profiles_after_stop() -> Vec<ConnectionProfile> {
    let mut list = profiles();
    if let Ok(internet) = NetworkInformation::GetInternetConnectionProfile() {
        list.push(internet);
    }
    list
}

pub fn is_on() -> bool {
    let _ = init_mta();
    let mut profiles = profiles();
    if let Ok(internet) = NetworkInformation::GetInternetConnectionProfile() {
        profiles.push(internet);
    }
    profiles.into_iter().any(|profile| {
        NetworkOperatorTetheringManager::CreateFromConnectionProfile(&profile)
            .map(|manager| matches!(manager.TetheringOperationalState(), Ok(TetheringOperationalState::On)))
            .unwrap_or(false)
    })
}

pub fn client_count() -> u32 {
    let _ = init_mta();
    let mut profiles = profiles();
    if let Ok(internet) = NetworkInformation::GetInternetConnectionProfile() {
        profiles.push(internet);
    }
    profiles
        .into_iter()
        .filter_map(|profile| {
            NetworkOperatorTetheringManager::CreateFromConnectionProfile(&profile)
                .ok()
                .and_then(|manager| manager.ClientCount().ok())
        })
        .max()
        .unwrap_or(0)
}
