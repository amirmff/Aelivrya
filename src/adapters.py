import logging
import re
from dataclasses import dataclass
from typing import List, Optional

from src.powershell_util import run_powershell_stdout

logger = logging.getLogger("aelivrya")


@dataclass
class NetworkAdapter:
    name: str
    description: str
    status: str
    mac_address: str
    interface_index: int
    interface_guid: str
    adapter_type: str

    @property
    def display_name(self) -> str:
        status_icon = "●" if self.status.lower() == "up" else "○"
        return f"{status_icon} {self.name} — {self.description} [{self.status}]"

    @property
    def is_up(self) -> bool:
        return self.status.lower() == "up"


def _run_powershell(script: str) -> str:
    return run_powershell_stdout(script, timeout=30)


def list_adapters() -> List[NetworkAdapter]:
    """Enumerate network adapters via Get-NetAdapter."""
    script = (
        "Get-NetAdapter | Select-Object Name, InterfaceDescription, Status, "
        "MacAddress, ifIndex, InterfaceGuid, MediaType | ConvertTo-Json -Compress"
    )
    output = _run_powershell(script)
    if not output:
        logger.warning("No adapters returned from PowerShell")
        return []

    import json

    try:
        raw = json.loads(output)
    except json.JSONDecodeError:
        logger.error("Failed to parse adapter JSON: %s", output[:200])
        return []

    if isinstance(raw, dict):
        raw = [raw]

    adapters: List[NetworkAdapter] = []
    for item in raw:
        media = item.get("MediaType", "")
        desc = item.get("InterfaceDescription", "")
        adapter_type = _guess_adapter_type(item.get("Name", ""), desc, media)
        guid_raw = item.get("InterfaceGuid", "")
        guid = str(guid_raw).strip("{}") if guid_raw else ""
        adapters.append(
            NetworkAdapter(
                name=item.get("Name", ""),
                description=desc,
                status=item.get("Status", "Unknown"),
                mac_address=item.get("MacAddress", ""),
                interface_index=int(item.get("ifIndex", 0)),
                interface_guid=guid,
                adapter_type=adapter_type,
            )
        )

    adapters.sort(key=lambda a: (a.status != "Up", a.name.lower()))
    logger.debug("Found %d network adapters", len(adapters))
    return adapters


def _guess_adapter_type(name: str, description: str, media: str) -> str:
    combined = f"{name} {description} {media}".lower()
    if any(k in combined for k in ("wi-fi direct", "microsoft wi-fi direct", "hosted network")):
        return "hotspot"
    if any(k in combined for k in ("wireguard", "wintun", "tap", "tun", "vpn", "openvpn", "nordlynx", "proton", "sing-tun")):
        return "vpn"
    if "*" in name or "virtual" in combined:
        return "virtual"
    if any(k in combined for k in ("wi-fi", "wifi", "wlan", "802.11")):
        return "wlan"
    if "ethernet" in combined or media == "802.3":
        return "ethernet"
    if "loopback" in combined:
        return "loopback"
    return "other"


def _is_hotspot_ip(ip: str) -> bool:
    """Windows Mobile Hotspot / ICS typically uses 192.168.137.0/24."""
    return ip.startswith("192.168.137.")


def _is_virtual_adapter_name(name: str) -> bool:
    return "*" in name or re.search(r"\s+\d+$", name) is not None


def log_adapter_snapshot(adapters: List[NetworkAdapter], label: str = "adapters") -> None:
    logger.info("--- %s (%d) ---", label, len(adapters))
    for adapter in adapters:
        ip = get_adapter_ip(adapter) or "no-ipv4"
        logger.info(
            "  %s | %s | %s | ip=%s | guid=%s | type=%s",
            adapter.name,
            adapter.description,
            adapter.status,
            ip,
            adapter.interface_guid,
            adapter.adapter_type,
        )


def find_hotspot_adapter(
    adapters: Optional[List[NetworkAdapter]] = None,
    exclude_names: Optional[set[str]] = None,
    before_adapters: Optional[List[NetworkAdapter]] = None,
) -> Optional[NetworkAdapter]:
    """
    Locate the Mobile Hotspot / ICS private adapter.

    Uses several heuristics because on many drivers (e.g. Realtek) the hotspot
    interface keeps the same InterfaceDescription as the main Wi-Fi adapter.
    """
    adapters = adapters or list_adapters()
    exclude = exclude_names or set()
    exclude_guids: set[str] = set()
    for name in exclude:
        match = find_adapter_by_name(name, adapters)
        if match and match.interface_guid:
            exclude_guids.add(match.interface_guid.lower())
    candidates = [
        a for a in adapters
        if a.name not in exclude and a.interface_guid.lower() not in exclude_guids
    ]

    # 1) Classic Microsoft Wi-Fi Direct naming
    for adapter in candidates:
        combined = f"{adapter.name} {adapter.description}".lower()
        if any(k in combined for k in ("wi-fi direct", "hosted network")):
            logger.info("Hotspot adapter matched (direct): %s", adapter.name)
            return adapter

    # 2) ICS / Mobile Hotspot default subnet 192.168.137.x
    for adapter in candidates:
        ip = get_adapter_ip(adapter)
        if ip and _is_hotspot_ip(ip):
            logger.info("Hotspot adapter matched (ip %s): %s", ip, adapter.name)
            return adapter

    # 3) Adapter that became Up (or newly appeared) after hotspot start
    if before_adapters is not None:
        before_by_name = {a.name: a for a in before_adapters}
        for adapter in candidates:
            prev = before_by_name.get(adapter.name)
            if prev is None and adapter.is_up:
                logger.info("Hotspot adapter matched (new Up): %s", adapter.name)
                return adapter
            if prev is not None and not prev.is_up and adapter.is_up:
                logger.info("Hotspot adapter matched (became Up): %s", adapter.name)
                return adapter

    # 4) Virtual numbered Wi-Fi sibling (same chip, not the excluded main WLAN)
    wifi_descriptions: dict[str, list[NetworkAdapter]] = {}
    for adapter in candidates:
        desc = adapter.description.lower()
        if "wi-fi" in desc or "wifi" in desc or "802.11" in desc or "wireless" in desc:
            wifi_descriptions.setdefault(adapter.description, []).append(adapter)

    for desc, group in wifi_descriptions.items():
        if len(group) < 2:
            continue
        up_virtual = [
            a for a in group
            if a.is_up and (_is_virtual_adapter_name(a.name) or a.adapter_type == "virtual")
        ]
        if up_virtual:
            chosen = up_virtual[0]
            logger.info("Hotspot adapter matched (virtual wifi sibling): %s", chosen.name)
            return chosen

    # 5) Any Up adapter with a virtual-style name and hotspot IP range or no prior snapshot conflict
    for adapter in candidates:
        if adapter.is_up and _is_virtual_adapter_name(adapter.name):
            logger.info("Hotspot adapter matched (virtual name): %s", adapter.name)
            return adapter

    return None


def find_wifi_ics_adapter(
    exclude_names: Optional[set[str]] = None,
    adapters: Optional[List[NetworkAdapter]] = None,
) -> Optional[NetworkAdapter]:
    """Main Wi-Fi adapter for ICS private side (before/without active hotspot virtual IF)."""
    adapters = adapters or list_adapters()
    exclude = exclude_names or set()
    exclude_guids: set[str] = set()
    for name in exclude:
        match = find_adapter_by_name(name, adapters)
        if match and match.interface_guid:
            exclude_guids.add(match.interface_guid.lower())

    wifi_adapters = []
    for adapter in adapters:
        if adapter.name in exclude or adapter.interface_guid.lower() in exclude_guids:
            continue
        desc = f"{adapter.name} {adapter.description}".lower()
        if any(k in desc for k in ("wi-fi", "wifi", "802.11", "wireless", "wlan")):
            wifi_adapters.append(adapter)

    if not wifi_adapters:
        return None

    base_adapters = [a for a in wifi_adapters if not _is_virtual_adapter_name(a.name)]
    if base_adapters:
        chosen = base_adapters[0]
        logger.info("Wi-Fi ICS adapter (base): %s", chosen.name)
        return chosen

    chosen = wifi_adapters[0]
    logger.info("Wi-Fi ICS adapter (fallback): %s", chosen.name)
    return chosen


def find_adapter_by_name(name: str, adapters: Optional[List[NetworkAdapter]] = None) -> Optional[NetworkAdapter]:
    adapters = adapters or list_adapters()
    for adapter in adapters:
        if adapter.name == name:
            return adapter
    return None


def find_adapter_by_guid(guid: str, adapters: Optional[List[NetworkAdapter]] = None) -> Optional[NetworkAdapter]:
    guid = guid.strip("{}").lower()
    adapters = adapters or list_adapters()
    for adapter in adapters:
        if adapter.interface_guid.lower() == guid:
            return adapter
    return None


def get_adapter_ip(adapter: NetworkAdapter) -> Optional[str]:
    script = (
        f"(Get-NetIPAddress -InterfaceIndex {adapter.interface_index} -AddressFamily IPv4 "
        f"-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty IPAddress)"
    )
    output = _run_powershell(script).strip()
    return output if output and re.match(r"[\d.]+", output) else None
