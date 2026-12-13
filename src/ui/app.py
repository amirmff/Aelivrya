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
from src.ui.icon import apply_window_icon, asset_path, set_app_user_model_id

logger = logging.getLogger("aelivrya")

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BRAND_NAME = "Aelivrya"
BRAND_TAGLINE = "VPN Share \u00b7 your tunnel, everywhere"

# Layered dark palette: window < card < inset
BG = "#0e1016"
CARD = "#151822"
INSET = "#1c2030"
BORDER = "#242a3a"
TEXT = "#e7e9f0"
MUTED = "#98a2b6"
DIM = "#8a93a8"       # 5.75:1 on card (was 3.78:1)
ACCENT = "#a78bfa"
OK = "#22c55e"
WARN = "#fbbf24"
BAD = "#ef4444"


class AelivryaApp(ctk.CTk):
    MAX_LOG_LINES = 800
    LOG_FLUSH_MS = 150

    def __init__(self) -> None:
        set_app_user_model_id()
        super().__init__()
        self.title(f"{BRAND_NAME} — VPN Share")
        apply_window_icon(self)
        self.geometry("980x900")
        self.minsize(880, 800)

        self.config = load_config()
        self.adapters: list[NetworkAdapter] = []
        self.controller = SharingController(on_status_change=self._on_status_change)
        self._log_buffer: list[str] = []
        self._log_flush_scheduled = False

        self._build_ui()
        self._wire_focus()
        set_ui_callback(self._append_log)
        self._refresh_adapters()
        self._load_config_to_ui()
        self._on_mode_change(self.mode_var.get())
        self._refresh_proxy_status()
        self._poll_status()

    def _build_ui(self) -> None:
        self.configure(fg_color=BG)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(6, weight=1, minsize=160)

        self._build_header()
        self._build_mode_switch()
        self._build_connection_card()
        self._build_hotspot_card()
        self._build_alert()
        self._build_actions()
        self._build_log_card()
        self._build_footer()

    # ------------------------------------------------------------------ header

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=22, pady=(20, 14))
        header.grid_columnconfigure(1, weight=1)

        mark_image = None
        mark_path = asset_path("icon-44.png")
        if mark_path is not None:
            try:
                mark_image = tk.PhotoImage(file=str(mark_path))
            except Exception:
                logger.debug("Could not load the header mark", exc_info=True)

        if mark_image is not None:
            self._header_mark = mark_image  # keep a reference; Tk drops unreferenced images
            tk.Label(header, image=mark_image, bg=BG, bd=0, highlightthickness=0).grid(
                row=0, column=0, rowspan=2, padx=(0, 13)
            )
        else:
            mark = tk.Canvas(header, width=42, height=44, bg=BG, highlightthickness=0)
            mark.grid(row=0, column=0, rowspan=2, padx=(0, 13))
            mark.create_arc(8, 12, 34, 38, start=0, extent=180, style="arc", outline=ACCENT, width=4)
            mark.create_line(10, 25, 10, 34, fill=ACCENT, width=4, capstyle="round")
            mark.create_line(32, 25, 32, 34, fill=ACCENT, width=4, capstyle="round")
            mark.create_oval(18, 20, 24, 26, fill=ACCENT, outline="")

        ctk.CTkLabel(
            header,
            text=BRAND_NAME,
            text_color=TEXT,
            font=ctk.CTkFont(size=23, weight="bold"),
        ).grid(row=0, column=1, sticky="sw")
        ctk.CTkLabel(
            header,
            text=BRAND_TAGLINE,
            text_color=MUTED,
            font=ctk.CTkFont(size=12),
        ).grid(row=1, column=1, sticky="nw", pady=(2, 0))

        self.status_pill = ctk.CTkFrame(
            header, corner_radius=14, fg_color=INSET, border_width=1, border_color=BORDER
        )
        self.status_pill.grid(row=0, column=2, rowspan=2, sticky="e")
        self.status_dot = ctk.CTkLabel(
            self.status_pill, text="\u25cf", text_color=DIM, font=ctk.CTkFont(size=11)
        )
        self.status_dot.pack(side="left", padx=(13, 6), pady=7)
        self.status_label = ctk.CTkLabel(
            self.status_pill,
            text="Stopped",
            text_color=MUTED,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.status_label.pack(side="left", padx=(0, 14), pady=7)

    # ------------------------------------------------------------- mode switch

    def _build_mode_switch(self) -> None:
        wrap = ctk.CTkFrame(self, fg_color=INSET, corner_radius=12, border_width=1, border_color=BORDER)
        wrap.grid(row=1, column=0, sticky="ew", padx=22, pady=(0, 14))
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_columnconfigure(1, weight=1)

        self.mode_var = tk.StringVar(value="VPN adapter")
        self.mode_buttons = {}
        for index, label in enumerate(("VPN adapter", "System proxy")):
            button = ctk.CTkButton(
                wrap,
                text=label,
                height=34,
                corner_radius=9,
                fg_color="transparent",
                hover_color="#20263a",
                text_color=MUTED,
                font=ctk.CTkFont(size=13, weight="bold"),
                command=lambda value=label: self._set_mode(value),
            )
            button.grid(row=0, column=index, sticky="ew", padx=4, pady=4)
            self.mode_buttons[label] = button
        self._style_mode_buttons()

    def _set_mode(self, value: str) -> None:
        self.mode_var.set(value)
        self._on_mode_change(value)

    def _style_mode_buttons(self) -> None:
        active = self.mode_var.get()
        for label, button in self.mode_buttons.items():
            if label == active:
                button.configure(fg_color="#2b3145", text_color=TEXT, hover_color="#2b3145")
            else:
                button.configure(fg_color="transparent", text_color=MUTED, hover_color="#20263a")

    # ------------------------------------------------------------------- cards

    def _card(self, row: int, title: str) -> ctk.CTkFrame:
        card = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16, border_width=1, border_color=BORDER)
        card.grid(row=row, column=0, sticky="ew", padx=22, pady=(0, 14))
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            card,
            text=title,
            text_color=DIM,
            font=ctk.CTkFont(size=11, weight="bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=18, pady=(14, 8))
        return card

    def _combo(self, parent, variable, values):
        return ctk.CTkComboBox(
            parent,
            variable=variable,
            values=values,
            state="readonly",
            height=34,
            corner_radius=9,
            border_width=1,
            border_color=BORDER,
            fg_color=INSET,
            button_color=INSET,
            button_hover_color="#252c3d",
            dropdown_fg_color=INSET,
            dropdown_hover_color="#252c3d",
            text_color=TEXT,
            font=ctk.CTkFont(size=12),
        )

    def _build_connection_card(self) -> None:
        card = self._card(2, "CONNECTION")
        self.source_var = tk.StringVar()
        self.vpn_var = tk.StringVar()

        ctk.CTkLabel(
            card, text="Internet adapter", anchor="w", text_color=MUTED, font=ctk.CTkFont(size=12)
        ).grid(row=1, column=0, sticky="w", padx=(18, 12), pady=4)
        self.source_combo = self._combo(card, self.source_var, ["(no adapters found)"])
        self.source_combo.grid(row=1, column=1, sticky="ew", padx=(0, 18), pady=4)

        self.vpn_label = ctk.CTkLabel(
            card, text="VPN adapter", anchor="w", text_color=TEXT, font=ctk.CTkFont(size=12, weight="bold")
        )
        self.vpn_label.grid(row=2, column=0, sticky="w", padx=(18, 12), pady=4)
        self.vpn_combo = self._combo(card, self.vpn_var, ["(no adapters found)"])
        self.vpn_combo.grid(row=2, column=1, sticky="ew", padx=(0, 18), pady=4)

        self.proxy_frame = ctk.CTkFrame(
            card, fg_color=INSET, corner_radius=12, border_width=1, border_color=BORDER
        )
        self.proxy_frame.grid(row=3, column=0, columnspan=2, sticky="ew", padx=18, pady=(10, 16))
        self.proxy_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.proxy_frame, text="Upstream proxy", text_color=MUTED, font=ctk.CTkFont(size=11)
        ).grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(12, 4))
        self.proxy_status_label = ctk.CTkLabel(
            self.proxy_frame,
            text="\u2014",
            anchor="w",
            text_color=MUTED,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.proxy_status_label.grid(row=0, column=1, sticky="ew", pady=(12, 4))

        self.use_system_proxy_var = tk.BooleanVar(value=True)
        ctk.CTkSwitch(
            self.proxy_frame,
            text="Use system proxy",
            variable=self.use_system_proxy_var,
            command=self._refresh_proxy_status,
            progress_color=ACCENT,
            button_color="#d5d9e4",
            button_hover_color="#ffffff",
            text_color=MUTED,
            font=ctk.CTkFont(size=11),
        ).grid(row=0, column=2, sticky="e", padx=(10, 14), pady=(12, 4))

        manual = ctk.CTkFrame(self.proxy_frame, fg_color="transparent")
        manual.grid(row=1, column=0, columnspan=3, sticky="ew", padx=14, pady=(0, 14))
        for column in (1, 3, 5):
            manual.grid_columnconfigure(column, weight=1)

        def entry(col, placeholder, width=None):
            widget = ctk.CTkEntry(
                manual,
                placeholder_text=placeholder,
                width=width or 110,
                height=30,
                corner_radius=8,
                border_width=1,
                border_color=BORDER,
                fg_color=BG,
                text_color=TEXT,
                font=ctk.CTkFont(size=12),
            )
            widget.grid(row=0, column=col, sticky="ew" if width is None else "w", padx=(0, 10), pady=2)
            return widget

        ctk.CTkLabel(manual, text="Host", text_color=MUTED, font=ctk.CTkFont(size=11)).grid(
            row=0, column=0, sticky="w", padx=(0, 6)
        )
        self.proxy_host_entry = entry(1, "127.0.0.1")
        ctk.CTkLabel(manual, text="Port", text_color=MUTED, font=ctk.CTkFont(size=11)).grid(
            row=0, column=2, sticky="w", padx=(0, 6)
        )
        self.proxy_port_entry = entry(3, "7890", width=76)
        ctk.CTkLabel(manual, text="Relay", text_color=MUTED, font=ctk.CTkFont(size=11)).grid(
            row=0, column=4, sticky="w", padx=(0, 6)
        )
        self.relay_port_entry = entry(5, "8888", width=76)

        ctk.CTkButton(
            manual,
            text="Refresh",
            width=78,
            height=30,
            corner_radius=8,
            border_width=1,
            border_color=BORDER,
            fg_color=CARD,
            hover_color="#20263a",
            text_color=MUTED,
            font=ctk.CTkFont(size=11),
            command=self._refresh_proxy_status,
        ).grid(row=0, column=6, sticky="e")

    def _build_hotspot_card(self) -> None:
        card = self._card(3, "HOTSPOT")
        card.grid_columnconfigure(3, weight=1)
        field_kwargs = dict(
            height=34,
            corner_radius=9,
            border_width=1,
            border_color=BORDER,
            fg_color=INSET,
            text_color=TEXT,
            font=ctk.CTkFont(size=12),
        )

        ctk.CTkLabel(
            card, text="Network name", anchor="w", text_color=MUTED, font=ctk.CTkFont(size=12)
        ).grid(row=1, column=0, sticky="w", padx=(18, 10), pady=4)
        self.ssid_entry = ctk.CTkEntry(card, placeholder_text="Aelivrya", **field_kwargs)
        self.ssid_entry.grid(row=1, column=1, sticky="ew", padx=(0, 24), pady=4)

        ctk.CTkLabel(
            card, text="Password", anchor="w", text_color=MUTED, font=ctk.CTkFont(size=12)
        ).grid(row=1, column=2, sticky="w", padx=(0, 10), pady=4)
        self.password_entry = ctk.CTkEntry(
            card, show="\u2022", placeholder_text="8+ characters", **field_kwargs
        )
        self.password_entry.grid(row=1, column=3, sticky="ew", padx=(0, 18), pady=4)

        band_row = ctk.CTkFrame(card, fg_color="transparent")
        band_row.grid(row=2, column=0, columnspan=4, sticky="ew", padx=18, pady=(8, 14))
        band_row.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            band_row, text="Band", text_color=MUTED, font=ctk.CTkFont(size=12)
        ).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.band_var = tk.StringVar(value="2.4 GHz (recommended)")
        self.band_combo = self._combo(
            band_row, self.band_var, ["2.4 GHz (recommended)", "5 GHz", "Auto"]
        )
        self.band_combo.configure(width=196)
        self.band_combo.grid(row=0, column=1, sticky="w")

        self.auto_hotspot_var = tk.BooleanVar(value=True)
        ctk.CTkSwitch(
            band_row,
            text="Start the hotspot automatically",
            variable=self.auto_hotspot_var,
            progress_color=ACCENT,
            button_color="#d5d9e4",
            button_hover_color="#ffffff",
            text_color=MUTED,
            font=ctk.CTkFont(size=12),
        ).grid(row=0, column=2, sticky="e")

        ctk.CTkLabel(
            card, text="Share to adapter", anchor="w", text_color=DIM, font=ctk.CTkFont(size=11)
        ).grid(row=3, column=0, sticky="w", padx=(18, 10), pady=(0, 16))
        self.hotspot_var = tk.StringVar()
        self.hotspot_combo = self._combo(card, self.hotspot_var, ["(Auto-detect)"])
        self.hotspot_combo.grid(row=3, column=1, columnspan=3, sticky="ew", padx=(0, 18), pady=(0, 16))

    # ----------------------------------------------------------------- actions

    def _build_actions(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=5, column=0, sticky="ew", padx=22, pady=(0, 14))
        bar.grid_columnconfigure(0, weight=1)

        self.toggle_btn = ctk.CTkButton(
            bar,
            text="Start sharing",
            height=46,
            corner_radius=13,
            fg_color=ACCENT,
            hover_color="#9375f2",
            text_color="#150c2b",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._toggle_sharing,
        )
        self.toggle_btn.grid(row=0, column=0, sticky="ew", padx=(0, 10))

        for column, text, command in ((1, "Save settings", self._save_settings), (2, "Refresh", self._refresh_adapters)):
            ctk.CTkButton(
                bar,
                text=text,
                height=46,
                width=132,
                corner_radius=13,
                border_width=1,
                border_color=BORDER,
                fg_color=CARD,
                hover_color="#20263a",
                text_color=MUTED,
                font=ctk.CTkFont(size=13),
                command=command,
            ).grid(row=0, column=column, padx=(0, 10) if column == 1 else 0)

    # --------------------------------------------------------------------- log

    def _build_log_card(self) -> None:
        card = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16, border_width=1, border_color=BORDER)
        card.grid(row=6, column=0, sticky="nsew", padx=22, pady=(0, 8))
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(13, 7))
        head.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            head, text="OUTPUT LOG", text_color=DIM, font=ctk.CTkFont(size=11, weight="bold")
        ).grid(row=0, column=0, sticky="w")

        buttons = ctk.CTkFrame(head, fg_color="transparent")
        buttons.grid(row=0, column=1, sticky="e")
        for text, command in (
            ("Copy", self._copy_log),
            ("Save", self._save_log),
            ("Clear", self._clear_log),
        ):
            ctk.CTkButton(
                buttons,
                text=text,
                width=62,
                height=30,
                corner_radius=8,
                border_width=1,
                border_color=BORDER,
                fg_color="transparent",
                hover_color="#20263a",
                text_color=MUTED,
                font=ctk.CTkFont(size=11),
                command=command,
            ).pack(side="left", padx=(6, 0))

        self.log_text = ctk.CTkTextbox(
            card,
            font=ctk.CTkFont(family="Consolas", size=11),
            fg_color="#0b0e14",
            border_width=1,
            border_color=BORDER,
            corner_radius=10,
            text_color="#b9c0cf",
            wrap="none",
        )
        self.log_text.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))

    def _build_footer(self) -> None:
        ctk.CTkLabel(
            self,
            text="Created by @amirmff   \u00b7   github.com/amirmff",
            text_color=DIM,
            font=ctk.CTkFont(size=10),
        ).grid(row=7, column=0, pady=(0, 12))

    # ------------------------------------------------------------------ alert

    def _build_alert(self) -> None:
        """Persistent inline error, with a recovery hint - shown only on ERROR."""
        self.alert_frame = ctk.CTkFrame(
            self, fg_color="#2a1417", corner_radius=12, border_width=1, border_color="#5c2a30"
        )
        self.alert_frame.grid(row=4, column=0, sticky="ew", padx=22, pady=(0, 14))
        self.alert_frame.grid_columnconfigure(0, weight=1)

        self.alert_label = ctk.CTkLabel(
            self.alert_frame,
            text="",
            anchor="w",
            justify="left",
            text_color="#fecaca",
            font=ctk.CTkFont(size=12),
        )
        self.alert_label.grid(row=0, column=0, sticky="ew", padx=(14, 10), pady=10)

        self.alert_dismiss = ctk.CTkButton(
            self.alert_frame,
            text="Dismiss",
            width=78,
            height=30,
            corner_radius=8,
            fg_color="transparent",
            hover_color="#3a1a1f",
            border_width=1,
            border_color="#5c2a30",
            text_color="#fecaca",
            font=ctk.CTkFont(size=11),
            command=self._dismiss_alert,
        )
        self.alert_dismiss.grid(row=0, column=1, padx=(0, 12), pady=8)
        self.alert_frame.grid_remove()

    def _show_alert(self, message: str) -> None:
        text = (message or "").strip() or "Sharing could not start."
        if len(text) > 220:
            text = text[:217] + "..."
        self.alert_label.configure(
            text=f"Sharing failed - {text}  Check the log below for details, then try again."
        )
        self.alert_frame.grid()

    def _hide_alert(self) -> None:
        self.alert_frame.grid_remove()

    def _dismiss_alert(self) -> None:
        self.alert_frame.grid_remove()

    # ------------------------------------------------------------------- focus

    def _iter_widgets(self, parent):
        for child in parent.winfo_children():
            yield child
            yield from self._iter_widgets(child)

    def _wire_focus(self) -> None:
        """Visible keyboard focus on every interactive control + pointer cursors."""
        for widget in self._iter_widgets(self):
            if isinstance(widget, ctk.CTkButton):
                inner = getattr(widget, "_canvas", None)
            elif isinstance(widget, (ctk.CTkEntry, ctk.CTkComboBox)):
                inner = getattr(widget, "_entry", None)
            else:
                continue
            if inner is None:
                continue

            try:
                widget._focus_normal = (
                    widget.cget("border_color"),
                    int(widget.cget("border_width")),
                )
            except Exception:
                continue

            inner.configure(takefocus=1)
            inner.bind("<FocusIn>", lambda _e, w=widget: self._focus_in(w), add="+")
            inner.bind("<FocusOut>", lambda _e, w=widget: self._focus_out(w), add="+")

            if isinstance(widget, ctk.CTkButton):
                try:
                    widget.configure(cursor="hand2")
                except Exception:
                    try:
                        widget._canvas.configure(cursor="hand2")
                    except Exception:
                        pass

    def _focus_in(self, widget) -> None:
        try:
            widget.configure(
                border_color=ACCENT,
                border_width=max(2, int(widget.cget("border_width"))),
            )
        except Exception:
            pass

    def _focus_out(self, widget) -> None:
        try:
            color, width = getattr(widget, "_focus_normal", (None, 1))
            widget.configure(border_color=color, border_width=width)
        except Exception:
            pass

    def _on_mode_change(self, _choice: Optional[str] = None) -> None:
        self._style_mode_buttons()
        proxy_mode = self.mode_var.get() == "System proxy"

        if proxy_mode:
            self.vpn_combo.configure(state="disabled")
            self.vpn_label.configure(text_color=DIM)
            self.proxy_frame.grid()
        else:
            self.vpn_combo.configure(state="readonly")
            self.vpn_label.configure(text_color=TEXT)
            self.proxy_frame.grid_remove()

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
            self.proxy_status_label.configure(text=resolved.display, text_color=OK)
        elif system.raw_server:
            self.proxy_status_label.configure(
                text=f"detected {system.raw_server} but proxy is disabled in Windows",
                text_color=WARN,
            )
        else:
            self.proxy_status_label.configure(text="not configured", text_color=BAD)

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
        styles = {
            SharingState.STOPPED: ("Stopped", DIM, INSET, BORDER),
            SharingState.STARTING: ("Starting\u2026", WARN, "#241d10", "#4a3a19"),
            SharingState.RUNNING: (
                f"Running \u00b7 {status.hotspot_clients} client(s)",
                OK,
                "#0f261d",
                "#1c4a38",
            ),
            SharingState.STOPPING: ("Stopping\u2026", WARN, "#241d10", "#4a3a19"),
            SharingState.ERROR: ("Error", BAD, "#2a1417", "#4a2026"),
        }
        text, tint, fill, border = styles.get(status.state, ("Unknown", DIM, INSET, BORDER))

        self.status_label.configure(text=text, text_color=tint)
        self.status_dot.configure(text_color=tint)
        self.status_pill.configure(fg_color=fill, border_color=border)

        if status.state == SharingState.RUNNING:
            self.toggle_btn.configure(
                text="Stop sharing",
                fg_color=BAD,
                hover_color="#dc2626",
                text_color="#ffffff",
            )
            self._set_inputs_enabled(False)
        elif status.state in (SharingState.STOPPED, SharingState.ERROR):
            self.toggle_btn.configure(
                text="Start sharing",
                fg_color=ACCENT,
                hover_color="#9375f2",
                text_color="#150c2b",
            )
            self._set_inputs_enabled(True)
        elif status.state in (SharingState.STARTING, SharingState.STOPPING):
            self.toggle_btn.configure(state="disabled")

        if status.state not in (SharingState.STARTING, SharingState.STOPPING):
            self.toggle_btn.configure(state="normal")

        if status.state == SharingState.ERROR:
            self._show_alert(status.message)
        else:
            self._hide_alert()

    def _set_inputs_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        combo_state = "readonly" if enabled else "disabled"
        for button in getattr(self, "mode_buttons", {}).values():
            button.configure(state=state)
        self.source_combo.configure(state=combo_state)
        self.vpn_combo.configure(state=combo_state if self.mode_var.get() == "VPN adapter" else "disabled")
        self.hotspot_combo.configure(state=combo_state)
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
