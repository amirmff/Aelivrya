import logging
import re
import winreg
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger("aelivrya")

INTERNET_SETTINGS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"


@dataclass
class ProxySettings:
    enabled: bool
    host: str
    port: int
    raw_server: str
    bypass: str
    scheme: str  # http or socks

    @property
    def display(self) -> str:
        if not self.host:
            return "not configured"
        state = "on" if self.enabled else "off (manual override)"
        return f"{self.scheme}://{self.host}:{self.port} ({state})"


def _parse_host_port(value: str, default_port: int = 8080) -> tuple[str, int]:
    value = value.strip()
    if not value:
        return "", 0
    if value.startswith("[") and "]" in value:
        host, _, rest = value[1:].partition("]")
        port = int(rest.lstrip(":")) if rest.startswith(":") else default_port
        return host, port
    if ":" in value:
        host, port_str = value.rsplit(":", 1)
        try:
            return host.strip(), int(port_str)
        except ValueError:
            return value, default_port
    return value, default_port


def parse_proxy_server(raw: str) -> tuple[str, int, str]:
    """
    Parse Windows ProxyServer value.
    Examples:
      127.0.0.1:7890
      http://127.0.0.1:7890
      http=127.0.0.1:7890;https=127.0.0.1:7890;socks=127.0.0.1:7891
    """
    raw = (raw or "").strip()
    if not raw:
        return "", 0, "http"

    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        parsed = urlparse(raw)
        host = parsed.hostname or ""
        if not host:
            return "", 0, "http"
        scheme = "socks" if "socks" in (parsed.scheme or "") else "http"
        default_port = 1080 if scheme == "socks" else 8080
        port = parsed.port or default_port
        return host, port, scheme

    if "=" in raw:
        parts = {}
        for segment in raw.split(";"):
            segment = segment.strip()
            if not segment:
                continue
            if "=" in segment:
                key, val = segment.split("=", 1)
                parts[key.strip().lower()] = val.strip()
            else:
                parts["http"] = segment
        for scheme in ("http", "https", "socks"):
            if scheme in parts:
                nested = parts[scheme]
                if "://" in nested:
                    return parse_proxy_server(nested)
                host, port = _parse_host_port(nested, 8080 if scheme != "socks" else 1080)
                return host, port, "socks" if scheme == "socks" else "http"
        first = next(iter(parts.values()))
        return parse_proxy_server(first)

    host, port = _parse_host_port(raw)
    return host, port, "http"


def read_system_proxy() -> ProxySettings:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_KEY) as key:
            enabled = bool(winreg.QueryValueEx(key, "ProxyEnable")[0])
            raw_server = str(winreg.QueryValueEx(key, "ProxyServer")[0] or "")
            try:
                bypass = str(winreg.QueryValueEx(key, "ProxyOverride")[0] or "")
            except OSError:
                bypass = ""
    except OSError as exc:
        logger.warning("Could not read system proxy settings: %s", exc)
        return ProxySettings(False, "", 0, "", "", "http")

    host, port, scheme = parse_proxy_server(raw_server)
    return ProxySettings(
        enabled=enabled,
        host=host,
        port=port,
        raw_server=raw_server,
        bypass=bypass,
        scheme=scheme,
    )


def resolve_upstream_proxy(
    manual_host: str = "",
    manual_port: int = 0,
    use_system: bool = True,
) -> ProxySettings:
    system = read_system_proxy() if use_system else ProxySettings(False, "", 0, "", "", "http")

    if manual_host.strip():
        host = manual_host.strip()
        port = manual_port or system.port or 8080
        scheme = system.scheme if system.host == host else "http"
    elif use_system and system.host:
        host, port, scheme = system.host, system.port, system.scheme
    else:
        return ProxySettings(False, "", 0, system.raw_server, system.bypass, "http")

    if not port:
        return ProxySettings(False, "", 0, system.raw_server, system.bypass, scheme)

    active = system.enabled or bool(manual_host.strip()) or bool(use_system and system.host)
    return ProxySettings(
        enabled=active,
        host=host,
        port=port,
        raw_server=system.raw_server or f"{host}:{port}",
        bypass=system.bypass,
        scheme=scheme,
    )
