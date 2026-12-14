import json
from dataclasses import asdict, dataclass
from pathlib import Path

from src import APP_ROOT

CONFIG_PATH = APP_ROOT / "config.json"


@dataclass
class AppConfig:
    sharing_mode: str = "vpn_adapter"  # vpn_adapter | system_proxy
    source_adapter: str = ""
    vpn_adapter: str = ""
    hotspot_adapter: str = ""  # empty = auto-detect
    hotspot_ssid: str = "Aelivrya"
    hotspot_password: str = "ChangeMe123!"
    hotspot_band: str = "2.4"  # 2.4, 5, auto
    auto_start_hotspot: bool = True
    use_system_proxy: bool = True
    proxy_host: str = ""  # manual override
    proxy_port: int = 0
    relay_port: int = 8888
    max_devices: int = 0
    whitelist_only: bool = False
    whitelist_macs: str = ''
    banned_macs: str = ''


def load_config() -> AppConfig:
    if not CONFIG_PATH.exists():
        return AppConfig()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return AppConfig(**{k: data.get(k, getattr(AppConfig(), k)) for k in asdict(AppConfig())})
    except Exception:
        return AppConfig()


def save_config(config: AppConfig) -> None:
    CONFIG_PATH.write_text(
        json.dumps(asdict(config), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
