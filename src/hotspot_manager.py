import json
import logging

from src.powershell_util import run_powershell

logger = logging.getLogger("aelivrya")

# ConfigureAccessPointAsync cannot be marshalled by PowerShell 5.1, so the
# SSID/password are best-effort and the real value is read back from Windows.
HOTSPOT_BAND_MAP = {
    "auto": 0,
    "2.4": 1,
    "2.4ghz": 1,
    "5": 2,
    "5ghz": 2,
}


def _run_powershell(script: str, timeout: int = 60) -> tuple[int, str, str]:
    return run_powershell(script, timeout=timeout)


def _ps_escape(value: str) -> str:
    return value.replace("'", "''")


def _count_hotspot_clients_arp() -> int:
    """Fallback: count neighbor entries on the Windows hotspot subnet (192.168.137.0/24)."""
    script = r"""
$neighbors = Get-NetNeighbor -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
    $_.IPAddress -match '^192\.168\.137\.\d+$' -and
    $_.IPAddress -ne '192.168.137.1' -and
    $_.LinkLayerAddress -and
    $_.LinkLayerAddress -ne '00-00-00-00-00-00' -and
    $_.State -notin @('Incomplete', 'Unreachable', 'Invalid')
}
Write-Output @($neighbors).Count
"""
    rc, out, err = _run_powershell(script, timeout=10)
    if not out:
        return 0
    try:
        return max(0, int(out.strip().splitlines()[-1]))
    except ValueError:
        return 0


def ensure_wifi_radio_on() -> None:
    """Enable Wi-Fi adapters — hotspot cannot broadcast if radio is powered down."""
    script = r"""
$ErrorActionPreference = 'Continue'
$changed = @()
Get-NetAdapter | Where-Object {
    $_.InterfaceDescription -match 'Wi-Fi|WiFi|Wireless|802.11|WLAN'
} | ForEach-Object {
    if ($_.AdminStatus -ne 'Up') {
        try {
            Enable-NetAdapter -Name $_.Name -Confirm:$false -ErrorAction Stop
            $changed += $_.Name
        } catch {
            Write-Output "ENABLE_FAIL:$($_.Name):$($_.Exception.Message)"
        }
    }
}
if ($changed.Count -gt 0) {
    Write-Output ("ENABLED:" + ($changed -join ';'))
} else {
    Write-Output 'ALREADY_UP'
}
Start-Sleep -Seconds 2
"""
    rc, out, err = _run_powershell(script, timeout=30)
    for line in (out or "").splitlines():
        if line.startswith("ENABLED:"):
            logger.info("Wi-Fi radio enabled: %s", line.split(":", 1)[1])
        elif line.startswith("ENABLE_FAIL:"):
            logger.warning("Could not enable Wi-Fi adapter: %s", line.split(":", 1)[1])
    if rc != 0 and "ALREADY_UP" not in (out or "") and "ENABLED:" not in (out or ""):
        logger.warning("Wi-Fi enable script issue: %s", err or out)


def _current_ap_config() -> dict:
    """Read the hotspot's saved SSID/band via the synchronous WinRT getter."""
    script = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
try {
    $profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    if (-not $profile) { @{ ssid = ''; band = '' } | ConvertTo-Json -Compress; exit 0 }
    $mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
    $ap = $mgr.GetCurrentAccessPointConfiguration()
    @{ ssid = [string]$ap.Ssid; band = [string]$ap.Band } | ConvertTo-Json -Compress
} catch {
    @{ ssid = ''; band = '' } | ConvertTo-Json -Compress
}
"""
    rc, out, err = _run_powershell(script, timeout=20)
    if not out:
        return {"ssid": "", "band": ""}
    try:
        data = json.loads(out.strip().splitlines()[-1])
        return {"ssid": str(data.get("ssid") or ""), "band": str(data.get("band") or "")}
    except (json.JSONDecodeError, IndexError):
        return {"ssid": "", "band": ""}


def configure_hotspot_settings(ssid: str, password: str, band: str = "2.4") -> None:
    """Apply Mobile Hotspot SSID/password/band (best effort).

    Windows only exposes this as an async WinRT call that PowerShell 5.1 cannot
    marshal (the IAsyncOperation comes back as a bare __ComObject), so this is
    attempted and gracefully skipped. When it cannot be applied, the hotspot
    keeps whatever name/password are already saved in Windows Settings - the
    actual SSID is read back and logged so you know what to connect to.
    """
    if len(password) < 8:
        raise ValueError("Hotspot password must be at least 8 characters")

    ssid_safe = _ps_escape(ssid)
    pass_safe = _ps_escape(password)
    band_value = HOTSPOT_BAND_MAP.get(band.lower().strip(), 1)

    script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringAccessPointConfiguration,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]

function Await($WinRtTask, $ResultType) {{
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    }})[0]
    $netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}

$profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
if ($null -eq $profile) {{ throw 'No active internet connection profile' }}
$mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)

$config = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringAccessPointConfiguration]::new()
$config.Ssid = '{ssid_safe}'
$config.Passphrase = '{pass_safe}'
$config.Band = [Windows.Networking.NetworkOperators.TetheringWiFiBand]{band_value}

$cfgResult = Await ($mgr.ConfigureAccessPointAsync($config)) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
if ($cfgResult.Status -ne [Windows.Networking.NetworkOperators.TetheringOperationStatus]::Success) {{
    throw "ConfigureAccessPoint failed: $($cfgResult.Status)"
}}
Write-Output 'CONFIGURED'
"""
    rc, out, err = _run_powershell(script, timeout=45)
    if rc == 0 and "CONFIGURED" in (out or ""):
        logger.info("Hotspot configured via WinRT — SSID: %s, band: %s", ssid, band)
        return

    # PowerShell 5.1 cannot await ConfigureAccessPointAsync (the IAsyncOperation
    # comes back as a bare __ComObject and the wait throws), but Windows still
    # applies the request. So verify by reading the settings back instead of
    # trusting the return code.
    current = _current_ap_config()
    actual_ssid = current.get("ssid") or ""
    if actual_ssid and actual_ssid == ssid:
        logger.info(
            "Hotspot settings applied — SSID: %s, band: %s (verified by read-back)",
            actual_ssid,
            current.get("band") or band,
        )
        return

    logger.warning(
        "Could not apply the SSID/password from this app — Windows rejects that call "
        "for scripts on this system."
    )
    if actual_ssid:
        logger.warning("The hotspot will broadcast Windows' saved settings: SSID '%s'", actual_ssid)
        logger.warning(
            "Requested SSID '%s' was NOT applied — connect your phone to '%s' instead.",
            ssid,
            actual_ssid,
        )
        logger.warning(
            "To change the name/password: Settings > Network & internet > Mobile hotspot."
        )
    else:
        logger.warning(
            "Hotspot name/password unknown — check Settings > Network & internet > Mobile hotspot."
        )


def get_hotspot_status() -> dict:
    """Query Mobile Hotspot state via WinRT (Windows 10+)."""
    script = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]

function Await($WinRtTask, $ResultType) {
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

try {
    $profiles = @([Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles())
    $internetProfile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    if ($internetProfile) { $profiles += $internetProfile }
    if ($profiles.Count -eq 0) {
        @{ available = $false; enabled = $false; clients = 0; ssid = ''; error = 'No internet connection profile' } | ConvertTo-Json -Compress
        exit 0
    }
    $mgr = $null
    $profile = $null
    foreach ($candidateProfile in $profiles) {
        try {
            $candidateManager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($candidateProfile)
            if ($candidateManager.TetheringOperationalState -eq [Windows.Networking.NetworkOperators.TetheringOperationalState]::On) {
                $profile = $candidateProfile
                $mgr = $candidateManager
                break
            }
        } catch { }
    }
    if (-not $mgr) {
        $profile = $internetProfile
        if (-not $profile) { $profile = $profiles[0] }
        $mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
    }
    $state = $mgr.TetheringOperationalState.ToString()
    $clients = 0
    $ssid = ''
    if ($mgr.TetheringOperationalState -eq [Windows.Networking.NetworkOperators.TetheringOperationalState]::On) {
        try {
            $clients = [int]$mgr.ClientCount
        } catch {
            $clients = 0
        }
        if ($clients -eq 0) {
            try {
                $tethered = $mgr.GetTetheringClients()
                if ($null -ne $tethered) {
                    $clients = [int]$tethered.Count
                }
            } catch { }
        }
    }
    try {
        $ap = $mgr.GetCurrentAccessPointConfiguration()
        if ($ap -and $ap.Ssid) { $ssid = $ap.Ssid }
    } catch { }
    @{
        available = $true
        enabled = ($mgr.TetheringOperationalState -eq [Windows.Networking.NetworkOperators.TetheringOperationalState]::On)
        state = $state
        clients = [int]$clients
        max_clients = [int]$mgr.MaxClientCount
        ssid = $ssid
        profile = $profile.ProfileName
    } | ConvertTo-Json -Compress
} catch {
    @{ available = $false; enabled = $false; clients = 0; ssid = ''; error = $_.Exception.Message } | ConvertTo-Json -Compress
}
"""
    rc, out, err = _run_powershell(script, timeout=15)
    if not out:
        return {"available": False, "enabled": False, "clients": 0, "ssid": "", "error": err or "empty response"}
    try:
        status = json.loads(out)
    except json.JSONDecodeError:
        return {"available": False, "enabled": False, "clients": 0, "ssid": "", "error": out}

    if status.get("enabled") and not status.get("clients"):
        arp_count = _count_hotspot_clients_arp()
        if arp_count:
            status["clients"] = arp_count
            logger.debug("Hotspot client count from ARP fallback: %d", arp_count)

    return status


def start_hotspot() -> None:
    ensure_wifi_radio_on()

    script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]

function Await($WinRtTask, $ResultType) {
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
if ($null -eq $profile) { throw 'No active internet connection profile — connect Ethernet/Wi-Fi first' }
$mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)

if ($mgr.TetheringOperationalState -eq [Windows.Networking.NetworkOperators.TetheringOperationalState]::On) {
    $ssid = ''
    try {
        $ap = $mgr.GetCurrentAccessPointConfiguration()
        if ($ap -and $ap.Ssid) { $ssid = $ap.Ssid }
    } catch { }
    @{ result = 'ALREADY_ON'; ssid = $ssid; state = $mgr.TetheringOperationalState.ToString() } | ConvertTo-Json -Compress
    exit 0
}

$result = Await ($mgr.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
if ($result.Status -ne [Windows.Networking.NetworkOperators.TetheringOperationStatus]::Success) {
    throw "StartTethering failed: $($result.Status)"
}
Start-Sleep -Seconds 3
$ssid = ''
try {
    $ap = $mgr.GetCurrentAccessPointConfiguration()
    if ($ap -and $ap.Ssid) { $ssid = $ap.Ssid }
} catch { }
@{ result = 'STARTED'; ssid = $ssid; state = $mgr.TetheringOperationalState.ToString() } | ConvertTo-Json -Compress
"""
    rc, out, err = _run_powershell(script, timeout=60)
    if rc != 0:
        raise RuntimeError(f"Failed to start hotspot: {err or out}")

    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise RuntimeError(f"Failed to start hotspot: {err or out}")

    if data.get("state") != "On":
        raise RuntimeError(
            f"Hotspot did not turn on (state={data.get('state')}). "
            "Enable Wi-Fi in Windows Settings → Network → Wi-Fi, then retry."
        )

    ssid = data.get("ssid") or "(unknown SSID)"
    logger.info("Mobile hotspot broadcasting — SSID: %s (%s)", ssid, data.get("result"))


def start_hotspot_from_adapter(
    interface_guid: str,
    ssid: str,
    password: str,
    band: str = "2.4",
) -> dict:
    """Start Mobile Hotspot using a specific VPN adapter connection profile."""
    if len(password) < 8:
        raise ValueError("Hotspot password must be at least 8 characters")

    ensure_wifi_radio_on()
    guid = interface_guid.strip("{}")
    ssid_safe = _ps_escape(ssid)
    pass_safe = _ps_escape(password)
    band_value = HOTSPOT_BAND_MAP.get(band.lower().strip(), 1)

    script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]

function AwaitOperation($WinRtTask, $ResultType) {{
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    }})[0]
    $netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}

function AwaitAction($WinRtTask) {{
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
    }})[0]
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
}}

$targetGuid = [guid]'{guid}'
$profiles = @([Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles())
$profile = $profiles | Where-Object {{
    $_.NetworkAdapter -and $_.NetworkAdapter.NetworkAdapterId -eq $targetGuid
}} | Select-Object -First 1

if (-not $profile) {{
    $available = @($profiles | ForEach-Object {{
        if ($_.NetworkAdapter) {{
            "$($_.ProfileName)=$($_.NetworkAdapter.NetworkAdapterId)"
        }}
    }}) -join '; '
    throw "The selected VPN has no Windows connection profile and cannot be shared transparently. Available profiles: [$available]"
}}

$mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
$config = New-Object Windows.Networking.NetworkOperators.NetworkOperatorTetheringAccessPointConfiguration
$config.Ssid = '{ssid_safe}'
$config.Passphrase = '{pass_safe}'
$config.Band = [Windows.Networking.NetworkOperators.TetheringWiFiBand]{band_value}
# PowerShell 5.1 cannot marshal this async call, so a failure here must not
# abort the start — the hotspot still comes up with Windows' saved SSID.
try {{ AwaitAction ($mgr.ConfigureAccessPointAsync($config)) }}
catch {{ Write-Output "CONFIG_SKIP:$($_.Exception.Message)" }}

$resultName = 'ALREADY_ON'
if ($mgr.TetheringOperationalState -ne [Windows.Networking.NetworkOperators.TetheringOperationalState]::On) {{
    $result = AwaitOperation ($mgr.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
    if ($result.Status -ne [Windows.Networking.NetworkOperators.TetheringOperationStatus]::Success) {{
        throw "StartTethering failed for VPN profile '$($profile.ProfileName)': $($result.Status)"
    }}
    $resultName = 'STARTED'
}}

Start-Sleep -Seconds 3
$actualSsid = '{ssid_safe}'
try {{
    $ap = $mgr.GetCurrentAccessPointConfiguration()
    if ($ap -and $ap.Ssid) {{ $actualSsid = $ap.Ssid }}
}} catch {{ }}
@{{
    result = $resultName
    state = $mgr.TetheringOperationalState.ToString()
    profile = $profile.ProfileName
    profileGuid = $profile.NetworkAdapter.NetworkAdapterId.ToString()
    ssid = $actualSsid
}} | ConvertTo-Json -Compress
"""
    rc, out, err = _run_powershell(script, timeout=75)
    if rc != 0:
        raise RuntimeError(f"Transparent VPN hotspot failed: {err or out}")

    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise RuntimeError(f"Transparent VPN hotspot failed: {err or out}")

    if data.get("state") != "On":
        raise RuntimeError(
            f"VPN hotspot did not turn on (state={data.get('state', 'unknown')})"
        )

    logger.info(
        "Transparent VPN hotspot ON — profile: %s, SSID: %s",
        data.get("profile"),
        data.get("ssid"),
    )
    return data


def stop_hotspot() -> bool:
    """Turn the Mobile Hotspot off.

    Returns True when the hotspot is confirmed off (or was already off), False when
    it could not be stopped. Windows tears tethering down asynchronously, so the
    result is verified with retries instead of trusted from the call's return code.
    """
    script = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]

function Await($WinRtTask, $ResultType) {
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

function Get-TetheringManagers {
    $list = @()
    $profiles = @([Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles())
    $internet = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    if ($internet) { $profiles += $internet }
    foreach ($profile in $profiles) {
        if ($null -eq $profile) { continue }
        try {
            $m = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
            $list += [pscustomobject]@{ Manager = $m; Name = $profile.ProfileName }
        } catch { }
    }
    return $list
}

function Get-TetheringOn($managers) {
    return @($managers | Where-Object {
        try { $_.Manager.TetheringOperationalState -eq [Windows.Networking.NetworkOperators.TetheringOperationalState]::On }
        catch { $false }
    })
}

$managers = @(Get-TetheringManagers)
$on = @(Get-TetheringOn $managers)

if ($on.Count -eq 0) { Write-Output 'ALREADY_OFF'; exit 0 }

# Tethering state is machine-wide, so every profile's manager reports On and a
# single StopTetheringAsync is enough. Stop once, then verify.
$entry = $on[0]
try {
    $result = Await ($entry.Manager.StopTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
    Write-Output "STOPPED:$($entry.Name):$($result.Status)"
} catch {
    Write-Output "STOP_FAILED:$($entry.Name):$($_.Exception.Message)"
}

# Tethering teardown finishes asynchronously on Windows' side - poll until Off.
for ($i = 0; $i -lt 10; $i++) {
    Start-Sleep -Milliseconds 700
    if (@(Get-TetheringOn $managers).Count -eq 0) { Write-Output 'OFF_CONFIRMED'; exit 0 }
}
Write-Output 'STILL_ON'
"""
    rc, out, err = _run_powershell(script, timeout=90)
    text = ((out or "") + "\n" + (err or "")).strip()

    for line in text.splitlines():
        if line.startswith("STOPPED:"):
            logger.info("Hotspot stop: %s", line.split(":", 1)[1])
        elif line.startswith("STOP_FAILED:"):
            logger.warning("Hotspot stop call failed: %s", line.split(":", 1)[1])

    if "ALREADY_OFF" in text:
        logger.info("Hotspot was already off")
        return True
    if "OFF_CONFIRMED" in text:
        return True

    logger.warning("Hotspot did not stop: %s", text[:300])
    return False


def check_wifi_radio() -> dict:
    script = r"""
$wifi = Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Wi-Fi|WiFi|Wireless|802.11|WLAN' }
$items = @()
foreach ($w in $wifi) {
    $items += [ordered]@{
        name = $w.Name
        status = $w.Status
        admin = $w.AdminStatus
        description = $w.InterfaceDescription
    }
}
@{ adapters = $items; any_up = [bool]($wifi | Where-Object { $_.AdminStatus -eq 'Up' }) } | ConvertTo-Json -Compress
"""
    rc, out, err = _run_powershell(script, timeout=15)
    if not out:
        return {"adapters": [], "any_up": False, "error": err}
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {"adapters": [], "any_up": False, "error": out}
