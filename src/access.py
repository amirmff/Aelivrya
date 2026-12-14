"""Guest access policy: device limit, whitelist and bans.

Windows Firewall cannot filter by MAC address, so a decision is enforced against the
device's current IP. The policy is re-evaluated on every poll, which re-blocks a banned
device if DHCP hands it a new address.
"""

import logging
from typing import Iterable, List, Set

from src.powershell_util import run_powershell

logger = logging.getLogger("aelivrya")

RULE_PREFIX = "Aelivrya Block"


def _normalise(macs: str) -> Set[str]:
    return {
        part.strip().upper().replace("-", ":")
        for part in (macs or "").split(",")
        if part.strip()
    }


def decide(policy, devices: List[dict]) -> dict:
    """Return {'block': {ip: reason}, 'allow': [ip...]} for the current devices."""
    banned = _normalise(getattr(policy, "banned_macs", ""))
    whitelist = _normalise(getattr(policy, "whitelist_macs", ""))
    whitelist_only = bool(getattr(policy, "whitelist_only", False))
    limit = int(getattr(policy, "max_devices", 0) or 0)

    block: dict[str, str] = {}
    allowed: List[str] = []

    ordered = sorted(devices, key=lambda d: tuple(int(p) for p in d["ip"].split(".")))
    kept = 0

    for device in ordered:
        mac, ip = device["mac"], device["ip"]
        if mac in banned:
            block[ip] = "banned"
            continue
        if whitelist_only and mac not in whitelist:
            block[ip] = "not on whitelist"
            continue
        if limit and kept >= limit:
            block[ip] = "device limit"
            continue
        kept += 1
        allowed.append(ip)

    return {"block": block, "allow": allowed}


def _firewall(script: str, timeout: int = 20) -> bool:
    rc, out, err = run_powershell(script, timeout=timeout)
    if rc != 0:
        logger.warning("firewall rule update failed: %s", (err or out or "").strip()[:200])
        return False
    return True


def apply(block: dict[str, str]) -> bool:
    """Make the firewall match `block` exactly: one rule pair per blocked IP."""
    deletions = "\n".join(
        f"Get-NetFirewallRule -DisplayName '{RULE_PREFIX} {ip}' -ErrorAction SilentlyContinue | "
        "Remove-NetFirewallRule"
        for ip in _existing_rule_ips()
    )
    additions = "\n".join(
        f"New-NetFirewallRule -DisplayName '{RULE_PREFIX} {ip}' -Direction Outbound "
        f"-RemoteAddress {ip} -Action Block -Profile Any | Out-Null\n"
        f"New-NetFirewallRule -DisplayName '{RULE_PREFIX} {ip} in' -Direction Inbound "
        f"-RemoteAddress {ip} -Action Block -Profile Any | Out-Null"
        for ip in block
    )
    script = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"{deletions}\n{additions}\nWrite-Output 'OK'\n"
    )
    return _firewall(script)


def _existing_rule_ips() -> List[str]:
    script = r"""
Get-NetFirewallRule -DisplayName 'Aelivrya Block*' -ErrorAction SilentlyContinue |
    Where-Object { $_.DisplayName -notlike '* in' } |
    ForEach-Object { $_.DisplayName -replace '^Aelivrya Block ', '' }
"""
    rc, out, err = run_powershell(script, timeout=15)
    return [line.strip() for line in (out or "").splitlines() if line.strip()]


def clear() -> bool:
    script = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        "Get-NetFirewallRule -DisplayName 'Aelivrya Block*' -ErrorAction SilentlyContinue | "
        "Remove-NetFirewallRule\nWrite-Output 'OK'\n"
    )
    return _firewall(script, timeout=15)


def summarise(block: dict[str, str]) -> str:
    return ", ".join(f"{ip} ({reason})" for ip, reason in sorted(block.items())) or "none"
