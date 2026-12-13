import logging

from src.powershell_util import run_powershell

logger = logging.getLogger("aelivrya")

RULE_NAME = "Aelivrya Proxy Relay"
# Rules created by older builds (before the rename) must not be left behind.
LEGACY_RULE_NAMES = ("VPNShare Proxy Relay",)
DEFAULT_SUBNET = "192.168.137.0/24"


def _legacy_rule_cleanup() -> str:
    return "\n".join(
        f"Get-NetFirewallRule -DisplayName '{name}' -ErrorAction SilentlyContinue | "
        "Remove-NetFirewallRule"
        for name in LEGACY_RULE_NAMES
    )


def open_relay_port(port: int, subnet: str = DEFAULT_SUBNET) -> None:
    """Allow inbound TCP on the relay port from hotspot clients only."""
    script = f"""
$ErrorActionPreference = 'SilentlyContinue'
Get-NetFirewallRule -DisplayName '{RULE_NAME}' | Remove-NetFirewallRule
{_legacy_rule_cleanup()}
New-NetFirewallRule -DisplayName '{RULE_NAME}' -Direction Inbound -Action Allow `
    -Protocol TCP -LocalPort {port} -RemoteAddress '{subnet}' -Profile Any | Out-Null
if (-not (Get-NetFirewallRule -DisplayName '{RULE_NAME}' -ErrorAction SilentlyContinue)) {{
    netsh advfirewall firewall add rule name="{RULE_NAME}" dir=in action=allow protocol=TCP localport={port} remoteip={subnet}
}}
Write-Output 'OK'
"""
    rc, out, err = run_powershell(script, timeout=20)
    if rc == 0 and "OK" in (out or ""):
        logger.info("Firewall opened for hotspot clients → TCP %s from %s", port, subnet)
    else:
        logger.warning("Could not add firewall rule (port %s): %s", port, err or out)


def close_relay_port(port: int) -> None:
    script = f"""
$ErrorActionPreference = 'SilentlyContinue'
Get-NetFirewallRule -DisplayName '{RULE_NAME}' | Remove-NetFirewallRule
{_legacy_rule_cleanup()}
netsh advfirewall firewall delete rule name="{RULE_NAME}" 2>$null | Out-Null
Write-Output 'OK'
"""
    rc, out, err = run_powershell(script, timeout=15)
    if rc == 0:
        logger.info("Firewall rule removed for port %s", port)
