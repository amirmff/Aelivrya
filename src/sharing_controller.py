import logging
import threading
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from src.adapters import (
    NetworkAdapter,
    find_adapter_by_name,
    find_hotspot_adapter,
    get_adapter_ip,
    list_adapters,
    log_adapter_snapshot,
)
from src.config_store import AppConfig
from src import hotspot_manager
from src import ics_manager
from src.firewall import close_relay_port, open_relay_port
from src.proxy_relay import ProxyRelay
from src.system_proxy import read_system_proxy, resolve_upstream_proxy

logger = logging.getLogger("aelivrya")


class SharingState(Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    ERROR = "error"


@dataclass
class SharingStatus:
    state: SharingState
    message: str
    hotspot_clients: int = 0


class SharingController:
    def __init__(self, on_status_change: Optional[Callable[[SharingStatus], None]] = None):
        self._on_status_change = on_status_change
        self._state = SharingState.STOPPED
        self._lock = threading.Lock()
        self._active_public: Optional[str] = None
        self._active_private: Optional[str] = None
        self._sharing_mode: str = "vpn_adapter"
        self._proxy_relay: Optional[ProxyRelay] = None
        self._relay_port: int = 0
        self._client_proxy_hint: str = ""
        # True only when this app started the hotspot. A hotspot the user turned
        # on manually is left alone when sharing stops.
        self._hotspot_started_by_app: bool = False

    @property
    def state(self) -> SharingState:
        return self._state

    @property
    def is_running(self) -> bool:
        return self._state == SharingState.RUNNING

    def _set_state(self, state: SharingState, message: str, clients: int = 0) -> None:
        self._state = state
        status = SharingStatus(state=state, message=message, hotspot_clients=clients)
        logger.info("[%s] %s", state.value, message)
        if self._on_status_change:
            self._on_status_change(status)

    def _start_proxy_relay(
        self,
        gateway_ip: str,
        relay_port: int,
        upstream_host: str,
        upstream_port: int,
    ) -> ProxyRelay:
        for listen_host in (gateway_ip, "0.0.0.0"):
            relay = ProxyRelay(listen_host, relay_port, upstream_host, upstream_port)
            try:
                relay.start()
                return relay
            except OSError as exc:
                logger.warning("Relay bind failed on %s:%s — %s", listen_host, relay_port, exc)
        raise RuntimeError(f"Could not bind proxy relay on port {relay_port}")

    def refresh_adapters(self) -> list[NetworkAdapter]:
        adapters = list_adapters()
        logger.debug("Refreshed adapter list (%d items)", len(adapters))
        return adapters

    def _is_proxy_mode(self, config: AppConfig) -> bool:
        return config.sharing_mode == "system_proxy"

    def validate_config(self, config: AppConfig) -> tuple[bool, str]:
        if not config.hotspot_ssid.strip():
            return False, "Hotspot SSID is required"
        if len(config.hotspot_password) < 8:
            return False, "Hotspot password must be at least 8 characters"

        adapters = list_adapters()

        if self._is_proxy_mode(config):
            if not config.source_adapter:
                return False, "Select a source adapter (internet connection)"
            source = find_adapter_by_name(config.source_adapter, adapters)
            if source is None:
                return False, f"Source adapter not found: {config.source_adapter}"
            if not source.is_up:
                return False, f"Source adapter is not connected: {config.source_adapter}"

            proxy = resolve_upstream_proxy(
                config.proxy_host,
                config.proxy_port,
                use_system=config.use_system_proxy,
            )
            if not proxy.host or not proxy.port:
                return False, "System proxy is not configured — enable it in Windows or set manual host/port"
            logger.info("Upstream proxy: %s", proxy.display)
        else:
            if not config.vpn_adapter:
                return False, "Select a VPN adapter (share-from)"
            vpn = find_adapter_by_name(config.vpn_adapter, adapters)
            if vpn is None:
                return False, f"VPN adapter not found: {config.vpn_adapter}"
            if not vpn.is_up:
                return False, f"VPN adapter is not connected: {config.vpn_adapter}"

            if config.source_adapter:
                source = find_adapter_by_name(config.source_adapter, adapters)
                if source is None:
                    return False, f"Source adapter not found: {config.source_adapter}"
                elif source.is_up:
                    ip = get_adapter_ip(source)
                    logger.info("Source adapter %s IP: %s", config.source_adapter, ip or "none")

        hotspot = find_hotspot_adapter(adapters)
        if hotspot is None:
            logger.info("Hotspot virtual adapter not visible yet — will appear when hotspot starts")

        if config.auto_start_hotspot:
            wifi = hotspot_manager.check_wifi_radio()
            if not wifi.get("any_up"):
                logger.warning(
                    "Wi-Fi radio is disabled — enable Wi-Fi in Windows Settings before starting hotspot"
                )

        return True, "OK"

    def _resolve_hotspot(
        self,
        config: AppConfig,
        before_adapters: list[NetworkAdapter],
        exclude: set[str],
    ) -> NetworkAdapter:
        import time

        if config.hotspot_adapter:
            hotspot = find_adapter_by_name(config.hotspot_adapter)
            if hotspot is None:
                raise RuntimeError(f"Hotspot adapter not found: {config.hotspot_adapter}")
            logger.info("Using manually selected hotspot adapter: %s", hotspot.name)
            return hotspot

        for attempt in range(20):
            adapters = list_adapters()
            hotspot = find_hotspot_adapter(
                adapters,
                exclude_names=exclude,
                before_adapters=before_adapters,
            )
            if hotspot:
                return hotspot
            if attempt == 0:
                self._set_state(
                    SharingState.STARTING,
                    "Waiting for hotspot adapter (checking 192.168.137.x, virtual Wi-Fi)...",
                )
            time.sleep(1)

        log_adapter_snapshot(list_adapters(), "adapters after failed detect")
        raise RuntimeError(
            "Hotspot adapter not auto-detected. "
            "Refresh adapters, pick the virtual Wi-Fi interface manually "
            "(often 'Беспроводная сеть N' with IP 192.168.137.1), then retry."
        )

    def start(self, config: AppConfig) -> None:
        with self._lock:
            if self._state in (SharingState.STARTING, SharingState.RUNNING):
                logger.warning("Sharing already active or starting")
                return

        def worker():
            try:
                self._sharing_mode = config.sharing_mode
                self._set_state(SharingState.STARTING, "Validating configuration...")
                ok, msg = self.validate_config(config)
                if not ok:
                    self._set_state(SharingState.ERROR, msg)
                    return

                if self._is_proxy_mode(config):
                    exclude = {config.source_adapter}
                else:
                    exclude = {config.vpn_adapter}
                    if config.source_adapter:
                        exclude.add(config.source_adapter)

                before_adapters = list_adapters()
                log_adapter_snapshot(before_adapters, "adapters before sharing")

                if self._is_proxy_mode(config):
                    hotspot_manager.configure_hotspot_settings(
                        config.hotspot_ssid,
                        config.hotspot_password,
                        band=getattr(config, "hotspot_band", "2.4") or "2.4",
                    )

                    if config.auto_start_hotspot:
                        hs = hotspot_manager.get_hotspot_status()
                        if hs.get("enabled"):
                            logger.info(
                                "Windows Mobile Hotspot already ON — using existing network (SSID may differ from app setting)"
                            )
                        else:
                            self._set_state(SharingState.STARTING, "Enabling Wi-Fi radio and starting hotspot...")
                            hotspot_manager.start_hotspot()
                            self._hotspot_started_by_app = True
                            hs = hotspot_manager.get_hotspot_status()
                            if not hs.get("enabled"):
                                raise RuntimeError(
                                    f"Hotspot failed to broadcast (state={hs.get('state', 'unknown')}). "
                                    "Turn on Mobile hotspot in Windows Settings manually, then click Start sharing again."
                                )
                        broadcast_ssid = hs.get("ssid") or config.hotspot_ssid
                        logger.info("Hotspot is ON — SSID: %s (or Windows default name)", broadcast_ssid or "see Windows Settings")

                    hotspot = self._resolve_hotspot(config, before_adapters, exclude)
                else:
                    import time

                    hs = hotspot_manager.get_hotspot_status()
                    if hs.get("enabled"):
                        self._set_state(SharingState.STARTING, "Restarting hotspot on the VPN profile...")
                        logger.info("Stopping the existing hotspot before selecting the VPN profile")
                        hotspot_manager.stop_hotspot()
                        time.sleep(4)

                    hotspot_manager.ensure_wifi_radio_on()

                if self._is_proxy_mode(config):
                    source = find_adapter_by_name(config.source_adapter)
                    if source is None:
                        raise RuntimeError(f"Source adapter not found: {config.source_adapter}")

                    logger.info(
                        "Proxy mode: skipping manual ICS (Mobile Hotspot / icssvc handles NAT via %s)",
                        source.name,
                    )

                    proxy = resolve_upstream_proxy(
                        config.proxy_host,
                        config.proxy_port,
                        use_system=config.use_system_proxy,
                    )
                    gateway_ip = get_adapter_ip(hotspot) or "192.168.137.1"
                    relay_port = config.relay_port or 8888

                    self._set_state(SharingState.STARTING, "Starting proxy relay for hotspot clients...")
                    open_relay_port(relay_port)
                    self._relay_port = relay_port
                    self._proxy_relay = self._start_proxy_relay(gateway_ip, relay_port, proxy.host, proxy.port)

                    self._client_proxy_hint = f"{gateway_ip}:{relay_port}"
                    success_msg = (
                        f"Proxy active — on phone set Wi-Fi proxy to {self._client_proxy_hint}"
                    )
                    logger.info("=" * 50)
                    logger.info("PHONE SETUP (required for proxy to work):")
                    logger.info("  1. Connect phone to Windows hotspot")
                    logger.info("  2. Wi-Fi settings → your hotspot → Advanced → Proxy → Manual")
                    logger.info("  3. Hostname: %s", gateway_ip)
                    logger.info("  4. Port: %s", relay_port)
                    logger.info("  Traffic path: phone → %s → %s:%s", self._client_proxy_hint, proxy.host, proxy.port)
                    logger.info("  Note: only apps that use system HTTP proxy will work (browser usually OK)")
                    logger.info("=" * 50)
                else:
                    vpn = find_adapter_by_name(config.vpn_adapter)
                    if vpn is None:
                        raise RuntimeError(f"VPN adapter not found: {config.vpn_adapter}")

                    self._set_state(
                        SharingState.STARTING,
                        f"Starting transparent hotspot from VPN profile '{vpn.name}'...",
                    )
                    result = hotspot_manager.start_hotspot_from_adapter(
                        vpn.interface_guid,
                        config.hotspot_ssid,
                        config.hotspot_password,
                        band=getattr(config, "hotspot_band", "2.4") or "2.4",
                    )
                    self._hotspot_started_by_app = True
                    self._active_public = None
                    self._active_private = None
                    success_msg = (
                        f"Transparent VPN hotspot active — connect to '{result.get('ssid')}' "
                        "(no client proxy settings)"
                    )

                clients = 0
                try:
                    hs = hotspot_manager.get_hotspot_status()
                    clients = int(hs.get("clients", 0) or 0)
                except Exception as exc:
                    logger.warning("Hotspot client count unavailable: %s", exc)

                self._set_state(SharingState.RUNNING, success_msg, clients=clients)
            except Exception as exc:
                logger.exception("Failed to start sharing")
                if self._proxy_relay:
                    self._proxy_relay.stop()
                    self._proxy_relay = None
                if self._relay_port:
                    close_relay_port(self._relay_port)
                    self._relay_port = 0
                self._set_state(SharingState.ERROR, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            if self._state in (SharingState.STOPPED, SharingState.STOPPING):
                return

        def worker():
            hotspot_still_on = False
            try:
                self._set_state(SharingState.STOPPING, "Stopping sharing...")
                if self._proxy_relay:
                    self._proxy_relay.stop()
                    self._proxy_relay = None
                if self._relay_port:
                    close_relay_port(self._relay_port)
                    self._relay_port = 0

                # Stop the hotspot whenever this app is the one that started it,
                # in BOTH modes. (Proxy mode used to skip this entirely, which left
                # the hotspot broadcasting after "Stop sharing".)
                if self._hotspot_started_by_app:
                    self._set_state(SharingState.STOPPING, "Stopping the Mobile Hotspot...")
                    if hotspot_manager.stop_hotspot():
                        logger.info("Mobile Hotspot stopped")
                    else:
                        hotspot_still_on = True
                        logger.warning(
                            "The Mobile Hotspot is still broadcasting. Turn it off in "
                            "Settings > Network & internet > Mobile hotspot."
                        )
                else:
                    logger.info(
                        "Hotspot was already on before sharing started — leaving it running"
                    )
                self._hotspot_started_by_app = False

                self._active_public = None
                self._active_private = None
                self._client_proxy_hint = ""
                self._relay_port = 0
                if hotspot_still_on:
                    self._set_state(
                        SharingState.STOPPED,
                        "Sharing stopped — but the hotspot is still ON (turn it off in Windows Settings)",
                    )
                else:
                    self._set_state(SharingState.STOPPED, "Sharing stopped")
            except Exception as exc:
                logger.exception("Failed to stop sharing")
                self._set_state(SharingState.ERROR, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def refresh_runtime_status(self) -> SharingStatus:
        if self._state != SharingState.RUNNING:
            return SharingStatus(state=self._state, message=self._state.value)

        hs = hotspot_manager.get_hotspot_status()
        clients = int(hs.get("clients", 0))

        if self._sharing_mode == "system_proxy" and self._client_proxy_hint:
            msg = f"Running — {clients} client(s) — proxy: {self._client_proxy_hint}"
        else:
            msg = f"Running — {clients} client(s) connected"
            if self._active_public and self._active_private:
                if not ics_manager.is_ics_active_for(self._active_public, self._active_private):
                    msg += " (ICS may have been reset externally)"
        return SharingStatus(state=SharingState.RUNNING, message=msg, hotspot_clients=clients)
