"""Enumerate the devices currently attached to the Windows hotspot.

Reads the neighbour table on the hotspot subnet (192.168.137.0/24 by default).
There is no WinRT API for the client MAC list, so ARP/NDP is the source.
"""

import json
import logging
from typing import List

from src.powershell_util import run_powershell

logger = logging.getLogger("aelivrya")

DEFAULT_SUBNET = "192.168.137."
GATEWAY = "192.168.137.1"


def list_clients(subnet: str = DEFAULT_SUBNET, timeout: int = 12) -> List[dict]:
    """Return [{'ip': ..., 'mac': ..., 'state': ...}] for hotspot neighbours."""
    script = rf"""
$ErrorActionPreference = 'SilentlyContinue'
$items = @()
Get-NetNeighbor -AddressFamily IPv4 | Where-Object {{
    $_.IPAddress -like '{subnet}*' -and
    $_.IPAddress -ne '{GATEWAY}' -and
    $_.LinkLayerAddress -and
    $_.LinkLayerAddress -ne '00-00-00-00-00-00' -and
    $_.State -notin @('Incomplete', 'Unreachable', 'Invalid')
}} | ForEach-Object {{
    $items += [ordered]@{{
        ip = $_.IPAddress
        mac = $_.LinkLayerAddress.ToUpper().Replace('-', ':')
        state = $_.State.ToString()
    }}
}}
ConvertTo-Json -InputObject @($items) -Compress
"""
    rc, out, err = run_powershell(script, timeout=timeout)
    text = (out or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        logger.debug("client list unparseable: %s", text[:200])
        return []
    if isinstance(data, dict):
        data = [data]
    clients = []
    for item in data or []:
        mac = str(item.get("mac") or "").upper()
        ip = str(item.get("ip") or "")
        if ip and mac:
            clients.append({"ip": ip, "mac": mac, "state": str(item.get("state") or "")})
    clients.sort(key=lambda c: tuple(int(p) for p in c["ip"].split(".") if p.isdigit()))
    return clients
