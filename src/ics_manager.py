import base64
import json
import logging

from src.powershell_util import run_powershell

logger = logging.getLogger("aelivrya")

SHARING_PUBLIC = 0
SHARING_PRIVATE = 1


def _run_powershell(script: str) -> tuple[int, str, str]:
    return run_powershell(script, timeout=60)


def _adapter_payload(name: str, ifindex: int, guid: str) -> str:
    raw = json.dumps({"name": name, "ifIndex": ifindex, "guid": guid.strip("{}")}, ensure_ascii=False)
    return base64.b64encode(raw.encode("utf-8")).decode("ascii")


def prepare_ics_service() -> None:
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
sc.exe config SharedAccess start= auto | Out-Null
Restart-Service SharedAccess -Force
Start-Sleep -Seconds 2
if ((Get-Service SharedAccess).Status -ne 'Running') { Start-Service SharedAccess }
Write-Output 'OK'
"""
    rc, out, err = _run_powershell(script, timeout=30)
    if rc == 0:
        logger.info("SharedAccess (ICS) service restarted")
    else:
        logger.warning("SharedAccess restart issue: %s", err or out)


def disable_all_sharing() -> None:
    script = r"""
$ErrorActionPreference = 'Stop'
regsvr32 /s hnetcfg.dll | Out-Null
$m = New-Object -ComObject HNetCfg.HNetShare
foreach ($conn in @($m.EnumEveryConnection)) {
    $props = $m.NetConnectionProps($conn)
    $cfg = $m.INetSharingConfigurationForINetConnection($conn)
    if ($cfg.SharingEnabled) {
        Write-Output "DISABLED:$($props.Name)"
        $cfg.DisableSharing()
    }
}
Write-Output 'OK'
"""
    rc, out, err = _run_powershell(script)
    if rc != 0:
        raise RuntimeError(f"Failed to disable ICS: {err or out}")
    for line in out.splitlines():
        if line.startswith("DISABLED:"):
            logger.info("Disabling ICS on adapter: %s", line.split(":", 1)[1])


def enable_sharing(
    public_guid: str,
    private_guid: str,
    *,
    public_name: str = "",
    private_name: str = "",
    public_ifindex: int = 0,
    private_ifindex: int = 0,
) -> None:
    """
    Enable ICS via PowerShell so adapter names stay in the system locale.
    Resolves adapters by ifIndex, name, then GUID (in that order).
    """
    pub_b64 = _adapter_payload(public_name, public_ifindex, public_guid)
    priv_b64 = _adapter_payload(private_name, private_ifindex, private_guid)

    script = f"""
$ErrorActionPreference = 'Stop'
regsvr32 /s hnetcfg.dll | Out-Null
sc.exe config SharedAccess start= auto | Out-Null
Restart-Service SharedAccess -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
if ((Get-Service SharedAccess -ErrorAction SilentlyContinue).Status -ne 'Running') {{
    Start-Service SharedAccess
}}

function Decode-AdapterInfo($b64) {{
    [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)) | ConvertFrom-Json
}}

function Resolve-Adapter($info) {{
    if ($info.ifIndex) {{
        $adapter = Get-NetAdapter | Where-Object {{ $_.ifIndex -eq [int]$info.ifIndex }} | Select-Object -First 1
        if ($adapter) {{ return $adapter }}
    }}
    if ($info.name) {{
        $adapter = Get-NetAdapter | Where-Object {{ $_.Name -eq [string]$info.name }} | Select-Object -First 1
        if ($adapter) {{ return $adapter }}
    }}
    if ($info.guid) {{
        $guidText = [string]$info.guid
        $guid = [guid]$guidText
        $adapter = Get-NetAdapter | Where-Object {{
            $_.InterfaceGuid -eq $guid -or
            ($_.InterfaceGuid -and $_.InterfaceGuid.ToString() -ieq $guidText)
        }} | Select-Object -First 1
        if ($adapter) {{ return $adapter }}
    }}
    throw "Network adapter not found (ifIndex=$($info.ifIndex) name=$($info.name) guid=$($info.guid))"
}}

$pub = Resolve-Adapter (Decode-AdapterInfo '{pub_b64}')
$priv = Resolve-Adapter (Decode-AdapterInfo '{priv_b64}')

function Find-IcsConnection($manager, $adapter) {{
    foreach ($conn in @($manager.EnumEveryConnection)) {{
        $props = $manager.NetConnectionProps($conn)
        if ($props.Name -eq $adapter.Name) {{ return $conn, $props.Name, 'exact' }}
    }}
    $baseName = $adapter.Name -replace '\s+\d+$', ''
    if ($baseName -and $baseName -ne $adapter.Name) {{
        foreach ($conn in @($manager.EnumEveryConnection)) {{
            $props = $manager.NetConnectionProps($conn)
            if ($props.Name -eq $baseName) {{ return $conn, $props.Name, 'base' }}
        }}
    }}
    foreach ($conn in @($manager.EnumEveryConnection)) {{
        $props = $manager.NetConnectionProps($conn)
        if ($props.DeviceName -and $props.DeviceName -eq $adapter.InterfaceDescription) {{
            return $conn, $props.Name, 'device'
        }}
    }}
    return $null, $null, $null
}}

$m = New-Object -ComObject HNetCfg.HNetShare
foreach ($conn in @($m.EnumEveryConnection)) {{
    $cfg = $m.INetSharingConfigurationForINetConnection($conn)
    if ($cfg.SharingEnabled) {{ $cfg.DisableSharing() }}
}}

$pubConn, $pubIcsName, $pubMatch = Find-IcsConnection $m $pub
$privConn, $privIcsName, $privMatch = Find-IcsConnection $m $priv

$allNames = @($m.EnumEveryConnection | ForEach-Object {{ $m.NetConnectionProps($_).Name }})

if (-not $pubConn) {{
    throw "Public adapter not found in ICS. NetAdapter='$($pub.Name)' ICS=[$($allNames -join '; ')]"
}}
if (-not $privConn) {{
    throw "Private adapter not found in ICS. NetAdapter='$($priv.Name)' ICS=[$($allNames -join '; ')]"
}}

Write-Output "ICS_MATCH:public:${{pubMatch}}:${{pubIcsName}}"
Write-Output "ICS_MATCH:private:${{privMatch}}:${{privIcsName}}"

Get-NetIPInterface -InterfaceIndex $pub.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Set-NetIPInterface -Forwarding Enabled -ErrorAction SilentlyContinue
Get-NetIPInterface -InterfaceIndex $priv.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Set-NetIPInterface -Forwarding Enabled -ErrorAction SilentlyContinue

$pubCfg = $m.INetSharingConfigurationForINetConnection($pubConn)
$privCfg = $m.INetSharingConfigurationForINetConnection($privConn)

try {{
    $privCfg.EnableSharing(1)
    Start-Sleep -Milliseconds 500
    $pubCfg.EnableSharing(0)
}} catch {{
    $privCfg.DisableSharing()
    $pubCfg.DisableSharing()
    Start-Sleep -Milliseconds 500
    $pubCfg.EnableSharing(0)
    Start-Sleep -Milliseconds 500
    $privCfg.EnableSharing(1)
}}

if (-not $pubCfg.SharingEnabled -or -not $privCfg.SharingEnabled) {{
    throw 'ICS EnableSharing failed — check adapter states and admin rights'
}}

@{{
    ok = $true
    public = $pubIcsName
    private = $privIcsName
    publicNet = $pub.Name
    privateNet = $priv.Name
    publicGuid = $pub.InterfaceGuid.Guid
    privateGuid = $priv.InterfaceGuid.Guid
}} | ConvertTo-Json -Compress
"""
    rc, out, err = _run_powershell(script)
    if rc != 0:
        raise RuntimeError(f"ICS configuration failed: {err or out}")

    for line in out.splitlines():
        if line.startswith("ICS_MATCH:"):
            logger.info("ICS name mapping: %s", line.split(":", 1)[1])

    json_line = ""
    for line in out.splitlines():
        if line.strip().startswith("{"):
            json_line = line.strip()
            break

    try:
        result = json.loads(json_line) if json_line else json.loads(out)
    except json.JSONDecodeError:
        raise RuntimeError(f"ICS configuration failed: {err or out}")

    if not result.get("ok"):
        raise RuntimeError(f"ICS configuration failed: {out or err}")

    logger.info(
        "ICS active — %s (public) -> %s (private)",
        result.get("public"),
        result.get("private"),
    )


def get_sharing_status() -> list[dict]:
    script = r"""
$m = New-Object -ComObject HNetCfg.HNetShare
$items = @()
foreach ($conn in @($m.EnumEveryConnection)) {
    $props = $m.NetConnectionProps($conn)
    $cfg = $m.INetSharingConfigurationForINetConnection($conn)
    if ($cfg.SharingEnabled) {
        $role = if ($cfg.SharingConnectionType -eq 0) { 'public' } else { 'private' }
        $adapter = Get-NetAdapter | Where-Object { $_.Name -eq $props.Name } | Select-Object -First 1
        $items += [ordered]@{
            name = $props.Name
            role = $role
            guid = if ($adapter) { $adapter.InterfaceGuid.Guid } else { $null }
        }
    }
}
$items | ConvertTo-Json -Compress
"""
    rc, out, err = _run_powershell(script)
    if rc != 0 or not out:
        logger.debug("ICS status query failed: %s", err or out)
        return []
    try:
        raw = json.loads(out)
    except json.JSONDecodeError:
        return []
    if isinstance(raw, dict):
        return [raw]
    return raw


def is_ics_active_for(public_guid: str, private_guid: str) -> bool:
    public_guid = public_guid.strip("{}").lower()
    private_guid = private_guid.strip("{}").lower()
    status = get_sharing_status()
    guids = {s.get("guid", "").lower(): s["role"] for s in status if s.get("guid")}
    return guids.get(public_guid) == "public" and guids.get(private_guid) == "private"
