import customtkinter as ctk
import logging
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional

from src.adapters import NetworkAdapter, list_adapters
from src.config_store import AppConfig, load_config, save_config
from src.logger import get_latest_log_path, set_ui_callback
from src.sharing_controller import SharingController, SharingState, SharingStatus
from src.system_proxy import read_system_proxy, resolve_upstream_proxy

logger = logging.getLogger("aelivrya")

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BRAND_NAME = "Aelivrya"
BRAND_TAGLINE = "VPN Share · your tunnel, everywhere"
BRAND_ACCENT = "#a78bfa"


class AelivryaApp(ctk.CTk):
    MAX_LOG_LINES = 800
    LOG_FLUSH_MS = 150

    def __init__(self) -> None:
        super().__init__()
        self.title(f"{BRAND_NAME} — VPN Share")
        self.geometry("900x800")
        self.minsize(780, 700)

        self.config = load_config()
        self.adapters: list[NetworkAdapter] = []
        self.controller = SharingController(on_status_change=self._on_status_change)
        self._log_buffer: list[str] = []
        self._log_flush_scheduled = False

        self._build_ui()
        set_ui_callback(self._append_log)
        self._refresh_adapters()
        self._load_config_to_ui()
        self._on_mode_change(self.mode_var.get())
        self._refresh_proxy_status()
        self._poll_status()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text=BRAND_NAME,
            font=ctk.CTkFont(size=27, weight="bold"),
            text_color=BRAND_ACCENT,
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text=BRAND_TAGLINE,
            font=ctk.CTkFont(size=13),
            text_color="gray70",
        ).grid(row=1, column=0, sticky="w")

        self.status_label = ctk.CTkLabel(
            header,
            text="● Stopped",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#888888",
        )
        self.status_label.grid(row=0, column=1, rowspan=2, padx=(12, 0))

        config_frame = ctk.CTkFrame(self)
        config_frame.grid(row=1, column=0, sticky="ew", padx=16, pady=8)
        config_frame.grid_columnconfigure(1, weight=1)

        row = 0
        ctk.CTkLabel(config_frame, text="Sharing mode", anchor="w", font=ctk.CTkFont(weight="bold")).grid(
            row=row, column=0, sticky="w", padx=12, pady=(12, 4)
        )
        self.mode_var = tk.StringVar(value="VPN adapter")
        self.mode_combo = ctk.CTkComboBox(
            config_frame,
            variable=self.mode_var,
            values=["VPN adapter", "System proxy"],
            state="readonly",
            command=self._on_mode_change,
        )
        self.mode_combo.grid(row=row, column=1, sticky="ew", padx=12, pady=(12, 4))
        row += 1

        ctk.CTkLabel(config_frame, text="Source adapter (internet)", anchor="w").grid(
            row=row, column=0, sticky="w", padx=12, pady=(12, 4)
        )
        self.source_var = tk.StringVar()
        self.source_combo = ctk.CTkComboBox(
            config_frame,
            variable=self.source_var,
            values=[""],
            state="readonly",
        )
        self.source_combo.grid(row=row, column=1, sticky="ew", padx=12, pady=(12, 4))
        row += 1

        self.vpn_label = ctk.CTkLabel(
            config_frame,
            text="VPN adapter (share from)",
            anchor="w",
            font=ctk.CTkFont(weight="bold"),
        )
        self.vpn_label.grid(row=row, column=0, sticky="w", padx=12, pady=4)
        self.vpn_var = tk.StringVar()
        self.vpn_combo = ctk.CTkComboBox(
            config_frame,
            variable=self.vpn_var,
            values=[""],
            state="readonly",
        )
        self.vpn_combo.grid(row=row, column=1, sticky="ew", padx=12, pady=4)
        row += 1

        self.proxy_frame = ctk.CTkFrame(config_frame, fg_color="transparent")
        self.proxy_frame.grid(row=row, column=0, columnspan=2, sticky="ew", padx=12, pady=4)
        self.proxy_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(self.proxy_frame, text="System proxy", anchor="w").grid(
            row=0, column=0, sticky="w", pady=2
        )
        self.proxy_status_label = ctk.CTkLabel(
            self.proxy_frame,
            text="—",
            anchor="w",
            text_color="gray70",
        )
        self.proxy_status_label.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=2)

        self.use_system_proxy_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            self.proxy_frame,
            text="Use Windows system proxy",
            variable=self.use_system_proxy_var,
            command=self._refresh_proxy_status,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=2)

        manual_row = ctk.CTkFrame(self.proxy_frame, fg_color="transparent")
        manual_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=2)
        manual_row.grid_columnconfigure((1, 3), weight=1)

        ctk.CTkLabel(manual_row, text="Manual host").grid(row=0, column=0, sticky="w", padx=(0, 4))
        self.proxy_host_entry = ctk.CTkEntry(manual_row, placeholder_text="127.0.0.1")
        self.proxy_host_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        ctk.CTkLabel(manual_row, text="Port").grid(row=0, column=2, sticky="w", padx=(0, 4))
        self.proxy_port_entry = ctk.CTkEntry(manual_row, width=80, placeholder_text="7890")
        self.proxy_port_entry.grid(row=0, column=3, sticky="w")

        ctk.CTkLabel(manual_row, text="Relay port (for clients)").grid(
            row=1, column=0, sticky="w", padx=(0, 4), pady=(6, 0)
        )
        self.relay_port_entry = ctk.CTkEntry(manual_row, width=80, placeholder_text="8888")
        self.relay_port_entry.grid(row=1, column=1, sticky="w", pady=(6, 0))

        ctk.CTkButton(
            self.proxy_frame,
            text="Refresh proxy",
            width=120,
            command=self._refresh_proxy_status,
        ).grid(row=3, column=0, sticky="w", pady=(6, 0))

        row += 1

        ctk.CTkLabel(
            config_frame,
            text="Hotspot adapter (share to)",
            anchor="w",
        ).grid(row=row, column=0, sticky="w", padx=12, pady=4)
        self.hotspot_var = tk.StringVar()
        self.hotspot_combo = ctk.CTkComboBox(
            config_frame,
            variable=self.hotspot_var,
            values=["(Auto-detect)"],
            state="readonly",
        )
        self.hotspot_combo.grid(row=row, column=1, sticky="ew", padx=12, pady=4)
        row += 1

        ctk.CTkLabel(config_frame, text="Hotspot SSID", anchor="w").grid(
            row=row, column=0, sticky="w", padx=12, pady=4
        )
        self.ssid_entry = ctk.CTkEntry(config_frame, placeholder_text="Aelivrya")
        self.ssid_entry.grid(row=row, column=1, sticky="ew", padx=12, pady=4)
        row += 1

        ctk.CTkLabel(config_frame, text="Hotspot password (8+ chars)", anchor="w").grid(
            row=row, column=0, sticky="w", padx=12, pady=4
        )
        self.password_entry = ctk.CTkEntry(config_frame, show="•", placeholder_text="Password")
        self.password_entry.grid(row=row, column=1, sticky="ew", padx=12, pady=4)
        row += 1

        ctk.CTkLabel(config_frame, text="Hotspot band", anchor="w").grid(
            row=row, column=0, sticky="w", padx=12, pady=4
        )
        self.band_var = tk.StringVar(value="2.4 GHz (recommended)")
        self.band_combo = ctk.CTkComboBox(
            config_frame,
            variable=self.band_var,
            values=["2.4 GHz (recommended)", "5 GHz", "Auto"],
            state="readonly",
        )
        self.band_combo.grid(row=row, column=1, sticky="ew", padx=12, pady=4)
        row += 1

        self.auto_hotspot_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            config_frame,
            text="Auto-start Mobile Hotspot when sharing begins",
            variable=self.auto_hotspot_var,
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=12, pady=(4, 12))

        btn_frame = ctk.CTkFrame(config_frame, fg_color="transparent")
        btn_frame.grid(row=row + 1, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 12))
        btn_frame.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkButton(btn_frame, text="Refresh adapters", command=self._refresh_adapters).grid(
            row=0, column=0, padx=4, sticky="ew"
        )
        ctk.CTkButton(btn_frame, text="Save settings", command=self._save_settings).grid(
            row=0, column=1, padx=4, sticky="ew"
        )
        self.toggle_btn = ctk.CTkButton(
            btn_frame,
            text="Start sharing",
            command=self._toggle_sharing,
            fg_color="#2ecc71",
            hover_color="#27ae60",
            font=ctk.CTkFont(weight="bold"),
        )
        self.toggle_btn.grid(row=0, column=2, padx=4, sticky="ew")

        log_frame = ctk.CTkFrame(self)
        log_frame.grid(row=2, column=0, sticky="nsew", padx=16, pady=(8, 6))
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(1, weight=1)

        log_header = ctk.CTkFrame(log_frame, fg_color="transparent")
        log_header.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 4))
        log_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(log_header, text="Output log", font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, sticky="w"
        )

        log_btns = ctk.CTkFrame(log_header, fg_color="transparent")
        log_btns.grid(row=0, column=1, sticky="e")

        ctk.CTkButton(log_btns, text="Copy log", width=90, command=self._copy_log).pack(side="left", padx=4)
        ctk.CTkButton(log_btns, text="Save log", width=90, command=self._save_log).pack(side="left", padx=4)
        ctk.CTkButton(log_btns, text="Clear", width=70, command=self._clear_log).pack(side="left", padx=4)

        self.log_text = ctk.CTkTextbox(log_frame, font=ctk.CTkFont(family="Consolas", size=12))
        self.log_text.grid(row=1, column=0, sticky="nsew", padx=12, pady=(4, 12))

        ctk.CTkLabel(
            self,
            text="Created by @amirmff   ·   github.com/amirmff",
            font=ctk.CTkFont(size=11),
            text_color="gray45",
        ).grid(row=3, column=0, pady=(0, 10))

    def _on_mode_change(self, _choice: str) -> None:
        proxy_mode = self.mode_var.get() == "System proxy"
        vpn_state = "disabled" if proxy_mode else "readonly"

        if proxy_mode:
            self.vpn_label.grid_remove()
            self.vpn_combo.grid_remove()
            self.proxy_frame.grid()
        else:
            self.proxy_frame.grid_remove()
            self.vpn_label.grid()
            self.vpn_combo.grid()

        self.vpn_combo.configure(state=vpn_state)

    def _refresh_proxy_status(self) -> None:
        system = read_system_proxy()
        manual_host = self.proxy_host_entry.get().strip()
        try:
            manual_port = int(self.proxy_port_entry.get().strip() or "0")
        except ValueError:
            manual_port = 0

        resolved = resolve_upstream_proxy(
            manual_host,
            manual_port,
            use_system=self.use_system_proxy_var.get(),
        )
        if resolved.host:
            self.proxy_status_label.configure(text=resolved.display, text_color="#2ecc71")
        elif system.raw_server:
            self.proxy_status_label.configure(
                text=f"detected {system.raw_server} but proxy is disabled in Windows",
                text_color="#f39c12",
            )
        else:
            self.proxy_status_label.configure(text="not configured", text_color="#e74c3c")

        logger.info("System proxy: %s", system.raw_server or "none")
        if resolved.host:
            logger.info("Effective upstream: %s:%s", resolved.host, resolved.port)

    def _mode_to_config(self) -> str:
        return "system_proxy" if self.mode_var.get() == "System proxy" else "vpn_adapter"

    def _mode_from_config(self, mode: str) -> None:
        self.mode_var.set("System proxy" if mode == "system_proxy" else "VPN adapter")

    def _adapter_values(self) -> list[str]:
        return [a.display_name for a in self.adapters]

    def _hotspot_values(self) -> list[str]:
        return ["(Auto-detect)"] + self._adapter_values()

    def _name_from_display(self, display: str) -> str:
        if not display or display.startswith("("):
            return ""
        for adapter in self.adapters:
            if adapter.display_name == display:
                return adapter.name
        if " — " in display:
            return display.split(" — ", 1)[0].lstrip("●○ ").strip()
        return display.strip()

    def _display_for_name(self, name: str) -> str:
        for adapter in self.adapters:
            if adapter.name == name:
                return adapter.display_name
        return name

    def _refresh_adapters(self) -> None:
        logger.info("Refreshing network adapters...")
        self.adapters = list_adapters()
        values = self._adapter_values() or ["(no adapters found)"]

        for combo, current_name in (
            (self.source_combo, self.config.source_adapter),
            (self.vpn_combo, self.config.vpn_adapter),
        ):
            combo.configure(values=values)
            if current_name:
                combo.set(self._display_for_name(current_name))
            elif values:
                combo.set(values[0])

        hotspot_values = self._hotspot_values()
        self.hotspot_combo.configure(values=hotspot_values)
        if self.config.hotspot_adapter:
            self.hotspot_combo.set(self._display_for_name(self.config.hotspot_adapter))
        else:
            self.hotspot_combo.set("(Auto-detect)")

        self._auto_select_adapters()
        logger.info("Found %d adapters", len(self.adapters))

    def _auto_select_adapters(self) -> None:
        if not self.adapters:
            return

        if not self.config.vpn_adapter:
            for adapter in self.adapters:
                if adapter.adapter_type == "vpn" and adapter.is_up:
                    self.vpn_combo.set(adapter.display_name)
                    break

        if not self.config.source_adapter:
            for adapter in self.adapters:
                if adapter.adapter_type in ("wlan", "ethernet") and adapter.is_up:
                    self.source_combo.set(adapter.display_name)
                    break

    def _load_config_to_ui(self) -> None:
        self._mode_from_config(getattr(self.config, "sharing_mode", "vpn_adapter"))
        if self.config.hotspot_ssid:
            self.ssid_entry.insert(0, self.config.hotspot_ssid)
        if self.config.hotspot_password:
            self.password_entry.insert(0, self.config.hotspot_password)
        self.auto_hotspot_var.set(self.config.auto_start_hotspot)
        self.use_system_proxy_var.set(getattr(self.config, "use_system_proxy", True))
        if getattr(self.config, "proxy_host", ""):
            self.proxy_host_entry.insert(0, self.config.proxy_host)
        if getattr(self.config, "proxy_port", 0):
            self.proxy_port_entry.insert(0, str(self.config.proxy_port))
        relay = getattr(self.config, "relay_port", 8888) or 8888
        self.relay_port_entry.insert(0, str(relay))
        band = getattr(self.config, "hotspot_band", "2.4") or "2.4"
        band_labels = {"2.4": "2.4 GHz (recommended)", "5": "5 GHz", "auto": "Auto"}
        self.band_var.set(band_labels.get(band, "2.4 GHz (recommended)"))

    def _band_to_config(self) -> str:
        label = self.band_var.get()
        if label.startswith("5"):
            return "5"
        if label.lower().startswith("auto"):
            return "auto"
        return "2.4"

    def _collect_config(self) -> AppConfig:
        hotspot_display = self.hotspot_var.get()
        hotspot_name = ""
        if hotspot_display and hotspot_display != "(Auto-detect)":
            hotspot_name = self._name_from_display(hotspot_display)

        try:
            proxy_port = int(self.proxy_port_entry.get().strip() or "0")
        except ValueError:
            proxy_port = 0
        try:
            relay_port = int(self.relay_port_entry.get().strip() or "8888")
        except ValueError:
            relay_port = 8888

        return AppConfig(
            sharing_mode=self._mode_to_config(),
            source_adapter=self._name_from_display(self.source_var.get()),
            vpn_adapter=self._name_from_display(self.vpn_var.get()),
            hotspot_adapter=hotspot_name,
            hotspot_ssid=self.ssid_entry.get().strip() or "Aelivrya",
            hotspot_password=self.password_entry.get(),
            hotspot_band=self._band_to_config(),
            auto_start_hotspot=self.auto_hotspot_var.get(),
            use_system_proxy=self.use_system_proxy_var.get(),
            proxy_host=self.proxy_host_entry.get().strip(),
            proxy_port=proxy_port,
            relay_port=relay_port,
        )

    def _save_settings(self) -> None:
        self.config = self._collect_config()
        save_config(self.config)
        logger.info("Settings saved to config.json")

    def _toggle_sharing(self) -> None:
        if self.controller.is_running:
            self.controller.stop()
            return

        self.config = self._collect_config()
        save_config(self.config)
        self.controller.start(self.config)

    def _on_status_change(self, status: SharingStatus) -> None:
        self.after(0, lambda s=status: self._update_status_ui(s))

    def _update_status_ui(self, status: SharingStatus) -> None:
        try:
            self._apply_status_ui(status)
        except Exception:
            logger.exception("UI status update failed")

    def _apply_status_ui(self, status: SharingStatus) -> None:
        colors = {
            SharingState.STOPPED: ("● Stopped", "#888888"),
            SharingState.STARTING: ("● Starting...", "#f39c12"),
            SharingState.RUNNING: (f"● Running ({status.hotspot_clients} clients)", "#2ecc71"),
            SharingState.STOPPING: ("● Stopping...", "#f39c12"),
            SharingState.ERROR: ("● Error", "#e74c3c"),
        }
        text, color = colors.get(status.state, ("● Unknown", "#888888"))
        self.status_label.configure(text=text, text_color=color)

        if status.state == SharingState.RUNNING:
            self.toggle_btn.configure(
                text="Stop sharing",
                fg_color="#e74c3c",
                hover_color="#c0392b",
            )
            self._set_inputs_enabled(False)
        elif status.state in (SharingState.STOPPED, SharingState.ERROR):
            self.toggle_btn.configure(
                text="Start sharing",
                fg_color="#2ecc71",
                hover_color="#27ae60",
            )
            self._set_inputs_enabled(True)
        elif status.state in (SharingState.STARTING, SharingState.STOPPING):
            self.toggle_btn.configure(state="disabled")
        else:
            self.toggle_btn.configure(state="normal")

        if status.state not in (SharingState.STARTING, SharingState.STOPPING):
            self.toggle_btn.configure(state="normal")

    def _set_inputs_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        combo_state = "readonly" if enabled else "disabled"
        self.source_combo.configure(state=combo_state)
        self.vpn_combo.configure(state=combo_state if self.mode_var.get() == "VPN adapter" else "disabled")
        self.hotspot_combo.configure(state=combo_state)
        self.mode_combo.configure(state=combo_state)
        self.band_combo.configure(state=combo_state)
        self.ssid_entry.configure(state=state)
        self.password_entry.configure(state=state)
        self.proxy_host_entry.configure(state=state)
        self.proxy_port_entry.configure(state=state)
        self.relay_port_entry.configure(state=state)

    def _append_log(self, message: str) -> None:
        self._log_buffer.append(message)
        if self._log_flush_scheduled:
            return
        self._log_flush_scheduled = True
        try:
            self.after(self.LOG_FLUSH_MS, self._flush_log_buffer)
        except Exception:
            self._log_flush_scheduled = False

    def _log_at_bottom(self) -> bool:
        try:
            yview = self.log_text._textbox.yview()
            return yview[1] >= 0.99
        except Exception:
            return True

    def _trim_log_lines(self) -> None:
        try:
            end_index = self.log_text.index("end-1c")
            line_count = int(end_index.split(".")[0])
            if line_count > self.MAX_LOG_LINES:
                self.log_text.delete("1.0", f"{line_count - self.MAX_LOG_LINES + 1}.0")
        except Exception:
            pass

    def _flush_log_buffer(self) -> None:
        self._log_flush_scheduled = False
        if not self._log_buffer:
            return

        lines = self._log_buffer
        self._log_buffer = []
        try:
            at_bottom = self._log_at_bottom()
            self.log_text.insert("end", "\n".join(lines) + "\n")
            self._trim_log_lines()
            if at_bottom:
                self.log_text.see("end")
        except Exception:
            pass

        if self._log_buffer:
            self._log_flush_scheduled = True
            try:
                self.after(self.LOG_FLUSH_MS, self._flush_log_buffer)
            except Exception:
                self._log_flush_scheduled = False

    def _copy_log(self) -> None:
        content = self.log_text.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(content)
        logger.info("Log copied to clipboard (%d chars)", len(content))

    def _save_log(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".log",
            filetypes=[("Log files", "*.log"), ("Text files", "*.txt")],
            initialfile="aelivrya_debug.log",
        )
        if not path:
            return
        content = self.log_text.get("1.0", "end")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        logger.info("Log saved to %s", path)

    def _clear_log(self) -> None:
        self._log_buffer.clear()
        self.log_text.delete("1.0", "end")

    def _poll_status(self) -> None:
        if self.controller.state == SharingState.RUNNING:

            def worker() -> None:
                try:
                    status = self.controller.refresh_runtime_status()
                    self.after(0, lambda s=status: self._update_status_ui(s))
                except Exception:
                    logger.exception("Status poll failed")

            threading.Thread(target=worker, daemon=True, name="status-poll").start()

        self.after(5000, self._poll_status)

    def on_closing(self) -> None:
        if self.controller.is_running:
            if messagebox.askyesno("Aelivrya", "Sharing is active. Stop and exit?"):
                self.controller.stop()
                self.after(1500, self.destroy)
            return
        self.destroy()


def run_app() -> None:
    app = AelivryaApp()
    app.protocol("WM_DELETE_WINDOW", app.on_closing)
    app.mainloop()
