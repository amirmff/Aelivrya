import logging
import math
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional

import customtkinter as ctk

from src.adapters import NetworkAdapter, list_adapters
from src.config_store import AppConfig, load_config, save_config
from src.logger import set_ui_callback
from src.sharing_controller import SharingController, SharingState, SharingStatus
from src.system_proxy import read_system_proxy, resolve_upstream_proxy
from src.ui.icon import apply_window_icon, asset_path, set_app_user_model_id
from src import access, updater
from src import clients as clients_api
from src.version import VERSION

from src.dpi import display_scale, enable as enable_dpi_awareness

enable_dpi_awareness()

logger = logging.getLogger("aelivrya")

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BRAND_NAME = "Aelivrya"
BRAND_TAGLINE = "VPN Share \u00b7 your tunnel, everywhere"

# ---------------------------------------------------------------- instrument
BG = "#0A0C0F"
RAIL = "#07090B"
PANEL = "#0F1317"
HAIR = "#1A1F26"
HAIR2 = "#242B34"
TEXT = "#E8EAED"
SECOND = "#98A2AE"
MUTED = "#7C8590"
ACCENT = "#A78BFA"
OK = "#5BE3A6"
WARN = "#F2B455"
BAD = "#F2686B"

DISPLAY = "Segoe UI Variable Display"
UI = "Segoe UI"
MONO = "Cascadia Mono"

STATE_WORD = {
    SharingState.STOPPED: ("Ready", "idle"),
    SharingState.STARTING: ("Starting", "negotiating"),
    SharingState.RUNNING: ("Sharing", "live"),
    SharingState.STOPPING: ("Stopping", "tearing down"),
    SharingState.ERROR: ("Error", "failed"),
}
STATE_TINT = {
    SharingState.STOPPED: HAIR2,
    SharingState.STARTING: WARN,
    SharingState.RUNNING: OK,
    SharingState.STOPPING: WARN,
    SharingState.ERROR: BAD,
}


class AelivryaApp(ctk.CTk):
    MAX_LOG_LINES = 800
    LOG_FLUSH_MS = 150

    def __init__(self) -> None:
        set_app_user_model_id()
        super().__init__()
        self._ui_scale = display_scale(self)
        self.title(f"{BRAND_NAME} \u2014 VPN Share")
        self.geometry(f"{int(1060 * self._ui_scale)}x{int(744 * self._ui_scale)}")
        self.minsize(int(960 * self._ui_scale), int(690 * self._ui_scale))
        self.configure(fg_color=BG)
        apply_window_icon(self)

        self.config = load_config()
        self.adapters: list[NetworkAdapter] = []
        self.controller = SharingController(on_status_change=self._on_status_change)
        self._log_buffer: list[str] = []
        self._log_flush_scheduled = False
        self._dial_phase = 0.0
        self._dial_job = None
        self._log_expanded = False
        self._aura = None
        self._header_mark = None
        self._dial_faces = {}
        self._session_bans = set()
        self._last_block = {}
        self._devices_win = None
        self._devices_ticks = 0
        self._drag_offset = None
        self._update_info = None

        self._build_ui()
        self._wire_focus()
        set_ui_callback(self._append_log)
        self._refresh_adapters()
        self._load_config_to_ui()
        self._on_mode_change(self.mode_var.get())
        self._refresh_proxy_status()
        self._poll_status()
        self.after(80, self._sync_scale)
        self.after(400, self._apply_frameless)
        self.after(1500, self._check_updates_async)

    # ------------------------------------------------------------------ shell

    def _sync_scale(self) -> None:
        """Re-read the DPI once the window exists; pre-map it reports 96 and everything lands small."""
        scale = display_scale(self)
        if abs(scale - getattr(self, "_ui_scale", 1.0)) < 0.01:
            return
        self._ui_scale = scale
        try:
            self.geometry(f"{int(1060 * scale)}x{int(744 * scale)}")
            self.minsize(int(960 * scale), int(690 * scale))
            self.dial.configure(width=int(320 * scale), height=int(320 * scale))
            self._dial_faces.clear()
            self._draw_dial(self.controller.state)
            self._refresh_rail_mark()
        except Exception:
            logger.debug("scale resync failed", exc_info=True)

    def _refresh_rail_mark(self) -> None:
        label = getattr(self, "_rail_mark_label", None)
        if label is None:
            return
        mark = self._rail_mark()
        if mark is None:
            return
        self._header_mark = mark
        label.configure(image=mark)

    def _build_resize_handles(self) -> None:
        """Thin grips on every edge and corner: the frameless window has no native ones."""
        h = max(4, int(5 * self._ui_scale))
        c = max(10, int(12 * self._ui_scale))

        specs = [
            (0, 0, "nw", c, c, "size_nwse"),
            (1, 0, "ne", c, c, "size_nesw"),
            (0, 1, "sw", c, c, "size_nesw"),
            (1, 1, "se", c, c, "size_nwse"),
            (0, 0, "n", None, h, "sb_v_double_arrow"),
            (0, 1, "s", None, h, "sb_v_double_arrow"),
            (0, 0, "w", h, None, "sb_h_double_arrow"),
            (1, 0, "e", h, None, "sb_h_double_arrow"),
        ]

        self._resize_handles = []
        for relx, rely, zone, width, height, cursor in specs:
            kwargs = {"fg_color": BG, "corner_radius": 0}
            if width is not None:
                kwargs["width"] = width
            if height is not None:
                kwargs["height"] = height
            frame = ctk.CTkFrame(self, **kwargs)

            options = {
                "relx": relx,
                "rely": rely,
                "anchor": f"{'n' if rely == 0 else 's'}{'w' if relx == 0 else 'e'}",
            }
            if width is None and zone in ("n", "s"):
                options["relwidth"] = 1.0
            if height is None and zone in ("w", "e"):
                options["relheight"] = 1.0
            frame.place(**options)
            try:
                frame.configure(cursor=cursor)
            except Exception:
                pass
            frame.bind("<Button-1>", lambda event, z=zone: self._resize_start(event, z))
            frame.bind("<B1-Motion>", self._resize_move)
            frame.bind("<ButtonRelease-1>", lambda _e: self._resize_end())
            self._resize_handles.append(frame)

    def _geometry_tuple(self) -> tuple[int, int, int, int]:
        """(w, h, x, y) exactly as requested; falls back to the intended size when unmapped."""
        try:
            value = self.geometry()
            size = value.split("+")[0]
            width, height = (int(v) for v in size.split("x"))
            if width > 100 and height > 100:
                return width, height, self.winfo_x(), self.winfo_y()
        except Exception:
            pass
        return (
            int(1060 * self._ui_scale),
            int(744 * self._ui_scale),
            self.winfo_x(),
            self.winfo_y(),
        )

    def _resize_start(self, event, zone: str) -> None:
        if self.state() == "zoomed":
            return
        width, height, left, top = self._geometry_tuple()
        self._resize = {
            "zone": zone,
            "x": event.x_root,
            "y": event.y_root,
            "w": width,
            "h": height,
            "left": left,
            "top": top,
        }

    def _resize_move(self, event) -> None:
        state = getattr(self, "_resize", None)
        if not state:
            return
        dx = event.x_root - state["x"]
        dy = event.y_root - state["y"]
        zone = state["zone"]
        x, y, w, h = state["left"], state["top"], state["w"], state["h"]
        min_w = int(960 * self._ui_scale)
        min_h = int(690 * self._ui_scale)

        if "w" in zone:
            w = max(min_w, state["w"] - dx)
            x = state["left"] + (state["w"] - w)
        if "e" in zone:
            w = max(min_w, state["w"] + dx)
        if "n" in zone:
            h = max(min_h, state["h"] - dy)
            y = state["top"] + (state["h"] - h)
        if "s" in zone:
            h = max(min_h, state["h"] + dy)

        self.geometry(f"{w}x{h}+{x}+{y}")

    def _resize_end(self) -> None:
        self._resize = None

    def _build_ui(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_titlebar()
        self._build_rail()

        main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        main.grid(row=1, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(4, weight=1)
        self._main = main

        self._build_header(main)
        self._build_hero(main)
        self._build_alert(main)
        self._build_config(main)
        self._build_log(main)
        self._build_resize_handles()

    def _build_rail(self) -> None:
        rail = ctk.CTkFrame(self, fg_color=RAIL, corner_radius=0, width=86)
        rail.grid(row=1, column=0, sticky="ns")
        rail.grid_propagate(False)
        rail.grid_columnconfigure(0, weight=1)

        mark = self._rail_mark()
        if mark is not None:
            self._header_mark = mark
            self._rail_mark_label = tk.Label(
                rail, image=mark, bg=RAIL, bd=0, highlightthickness=0
            )
            self._rail_mark_label.grid(row=0, column=0, pady=(22, 30))

        modes = ctk.CTkFrame(rail, fg_color="transparent")
        modes.grid(row=1, column=0, sticky="ew")
        modes.grid_columnconfigure(0, weight=1)

        self.mode_var = tk.StringVar(value="VPN adapter")
        self.mode_buttons = {}
        for index, (label, short) in enumerate((("VPN adapter", "VPN"), ("System proxy", "PROXY"))):
            button = ctk.CTkButton(
                modes,
                text=short,
                width=62,
                height=32,
                corner_radius=7,
                fg_color="transparent",
                hover_color="#101418",
                border_width=1,
                border_color=RAIL,
                text_color=MUTED,
                font=ctk.CTkFont(family=MONO, size=10, weight="bold"),
                command=lambda value=label: self._set_mode(value),
            )
            button.grid(row=index, column=0, padx=12, pady=3)
            self.mode_buttons[label] = button

        ctk.CTkLabel(
            rail, text=f"v{VERSION}", text_color="#3D444D", font=ctk.CTkFont(family=MONO, size=9)
        ).grid(row=3, column=0, pady=(0, 4))
        ctk.CTkLabel(
            rail, text="@amirmff", text_color="#3D444D", font=ctk.CTkFont(family=MONO, size=9)
        ).grid(row=4, column=0, pady=(0, 18))
        rail.grid_rowconfigure(2, weight=1)

    def _build_header(self, parent) -> None:
        head = ctk.CTkFrame(parent, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=(30, 30), pady=(24, 0))
        head.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            head,
            text=BRAND_NAME,
            text_color=TEXT,
            font=ctk.CTkFont(family=DISPLAY, size=24, weight="normal"),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            head,
            text=BRAND_TAGLINE,
            text_color=MUTED,
            font=ctk.CTkFont(family=UI, size=11),
        ).grid(row=1, column=0, sticky="w", pady=(3, 0))

        self.update_btn = ctk.CTkButton(
            head,
            text="",
            width=128,
            height=26,
            corner_radius=5,
            border_width=1,
            border_color="#2A343D",
            fg_color="#12171C",
            hover_color="#1A2128",
            text_color=ACCENT,
            font=ctk.CTkFont(family=MONO, size=9),
            command=self._open_update_dialog,
        )
        self.update_btn.grid(row=0, column=1, rowspan=2, sticky="e")
        self.update_btn.grid_remove()

        ctk.CTkFrame(head, fg_color=HAIR, height=1, corner_radius=0).grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(16, 0)
        )

    # ------------------------------------------------------------------- hero

    def _build_hero(self, parent) -> None:
        hero = ctk.CTkFrame(parent, fg_color="transparent")
        hero.grid(row=1, column=0, sticky="ew", padx=(30, 30), pady=(16, 6))
        hero.grid_columnconfigure(1, weight=1)

        self._ui_scale = display_scale(self)
        dial_px = int(320 * self._ui_scale)

        self.dial = tk.Canvas(
            hero, width=dial_px, height=dial_px, bg=BG, highlightthickness=0, bd=0
        )
        self.dial.grid(row=0, column=0, sticky="w")
        self._load_dial_assets()
        self._draw_dial(SharingState.STOPPED)

        info = ctk.CTkFrame(hero, fg_color="transparent", width=int(600 * self._ui_scale), height=int(300 * self._ui_scale))
        info.grid(row=0, column=1, sticky="nw", padx=(32, 0))
        info.grid_propagate(False)
        info.grid_columnconfigure(0, weight=1)

        self.hero_state = ctk.CTkLabel(
            info,
            text="Ready",
            text_color=TEXT,
            anchor="w",
            font=ctk.CTkFont(family=DISPLAY, size=38, weight="normal"),
        )
        self.hero_state.grid(row=0, column=0, sticky="w")

        self.hero_sub = ctk.CTkLabel(
            info,
            text="Not sharing. Pick an interface, then start.",
            text_color=SECOND,
            anchor="w",
            font=ctk.CTkFont(family=UI, size=12),
        )
        self.hero_sub.grid(row=1, column=0, sticky="w", pady=(2, 20))

        self.telemetry = {}
        for index, (key, label) in enumerate(
            (("interface", "INTERFACE"), ("clients", "CLIENTS"), ("relay", "RELAY PORT"))
        ):
            row = ctk.CTkFrame(info, fg_color="transparent")
            row.grid(row=2 + index, column=0, sticky="ew")
            row.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                row, text=label, text_color=MUTED, font=ctk.CTkFont(family=MONO, size=9)
            ).grid(row=0, column=0, sticky="w", pady=(9, 7))

            value = ctk.CTkLabel(
                row,
                text="\u2014",
                text_color=TEXT,
                anchor="e",
                font=ctk.CTkFont(family=MONO, size=11),
            )
            value.grid(row=0, column=1, sticky="e", pady=(9, 7))
            ctk.CTkFrame(row, fg_color=HAIR, height=1, corner_radius=0).grid(
                row=1, column=0, columnspan=2, sticky="ew"
            )
            self.telemetry[key] = value

        self.toggle_btn = ctk.CTkButton(
            info,
            text="Start sharing",
            height=44,
            width=214,
            corner_radius=6,
            fg_color="#EDEFF2",
            hover_color="#FFFFFF",
            text_color="#0A0C0F",
            font=ctk.CTkFont(family=UI, size=13, weight="bold"),
            command=self._toggle_sharing,
        )
        self.toggle_btn.grid(row=5, column=0, sticky="w", pady=(22, 0))

        self.hint = ctk.CTkLabel(
            info,
            text="Requires your VPN client to be connected first.",
            text_color=MUTED,
            anchor="w",
            font=ctk.CTkFont(family=UI, size=10),
        )
        self.hint.grid(row=6, column=0, sticky="w", pady=(9, 0))

    def _load_dial_assets(self) -> None:
        path = asset_path("aura.png")
        if path is None:
            return
        try:
            self._aura = tk.PhotoImage(file=str(path))
        except Exception:
            logger.debug("dial aura unavailable", exc_info=True)

    def _dial_face(self, state: SharingState):
        label = (
            "ok"
            if state == SharingState.RUNNING
            else "err"
            if state == SharingState.ERROR
            else "idle"
        )
        size = int(320 * getattr(self, "_ui_scale", 1.0))
        key = (label, size)
        if key in self._dial_faces:
            return self._dial_faces[key]

        for candidate in (320, 400, 480):
            if candidate < size:
                continue
            path = asset_path(f"dial-{label}-{candidate}.png")
            if path is None:
                continue
            try:
                image = tk.PhotoImage(file=str(path))
                self._dial_faces[key] = image
                return image
            except Exception:
                logger.debug("dial face %s unreadable", path, exc_info=True)
        return None

    def _draw_dial(self, state: SharingState, phase: float = 0.0) -> None:
        canvas = self.dial
        canvas.delete("all")

        s = getattr(self, "_ui_scale", 1.0)
        cx = cy = 160 * s
        radius = 150 * s

        if self._aura is not None:
            canvas.create_image(cx, cy, image=self._aura)

        face = self._dial_face(state)
        if face is not None:
            canvas.create_image(cx, cy, image=face)
        else:
            canvas.create_oval(
                cx - radius, cy - radius, cx + radius, cy + radius, outline=HAIR, width=1
            )

        if state in (SharingState.STARTING, SharingState.STOPPING):
            tint = STATE_TINT[state]
            canvas.create_arc(
                cx - radius,
                cy - radius,
                cx + radius,
                cy + radius,
                start=(phase * 360.0) % 360.0,
                extent=72,
                style="arc",
                outline=tint,
                width=max(2, int(round(2 * s))),
            )

        glyph = "#39414C" if state == SharingState.STOPPED else STATE_TINT.get(state, HAIR2)
        span = 26 * s
        top = cy - 30 * s
        gwidth = max(2, int(round(3 * s)))
        canvas.create_arc(
            cx - span,
            top,
            cx + span,
            top + 2 * span,
            start=0,
            extent=180,
            style="arc",
            outline=glyph,
            width=gwidth,
        )
        for side in (-1, 1):
            canvas.create_line(
                cx + side * span,
                top + span,
                cx + side * span,
                top + span + 11 * s,
                fill=glyph,
                width=gwidth,
                capstyle="round",
            )

        _word, sub = STATE_WORD.get(state, ("", ""))
        canvas.create_text(
            cx, cy + 54 * s, text=sub.upper(), fill=glyph, font=(MONO, 8)
        )

    def _dial_tick(self) -> None:
        self._dial_phase += 0.02
        self._draw_dial(self.controller.state, self._dial_phase)
        self._dial_job = self.after(50, self._dial_tick)

    def _set_dial_spinning(self, spinning: bool) -> None:
        if spinning and self._dial_job is None:
            self._dial_tick()
        elif not spinning and self._dial_job is not None:
            try:
                self.after_cancel(self._dial_job)
            except Exception:
                pass
            self._dial_job = None
            self._draw_dial(self.controller.state)

    # ------------------------------------------------------------------ alert

    def _build_alert(self, parent) -> None:
        self.alert_frame = ctk.CTkFrame(
            parent, fg_color="#170D10", corner_radius=0, border_width=1, border_color="#3A1B1F"
        )
        self.alert_frame.grid(row=2, column=0, sticky="ew", padx=(30, 30), pady=(6, 0))
        self.alert_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkFrame(self.alert_frame, fg_color=BAD, width=2, corner_radius=0).grid(
            row=0, column=0, sticky="ns"
        )
        self.alert_label = ctk.CTkLabel(
            self.alert_frame,
            text="",
            anchor="w",
            justify="left",
            text_color="#F2C4C5",
            font=ctk.CTkFont(family=UI, size=11),
        )
        self.alert_label.grid(row=0, column=1, sticky="ew", padx=(12, 10), pady=9)

        self.alert_dismiss = ctk.CTkButton(
            self.alert_frame,
            text="Dismiss",
            width=72,
            height=24,
            corner_radius=5,
            fg_color="transparent",
            hover_color="#2A1518",
            border_width=1,
            border_color="#3A1B1F",
            text_color="#F2C4C5",
            font=ctk.CTkFont(family=UI, size=10),
            command=self._dismiss_alert,
        )
        self.alert_dismiss.grid(row=0, column=2, padx=(0, 10), pady=7)
        self.alert_frame.grid_remove()

    def _show_alert(self, message: str) -> None:
        text = (message or "").strip() or "Sharing could not start."
        if len(text) > 180:
            text = text[:177] + "..."
        self.alert_label.configure(
            text=f"{text}  \u00b7  check the log, then try again"
        )
        self.alert_frame.grid()

    def _hide_alert(self) -> None:
        self.alert_frame.grid_remove()

    def _dismiss_alert(self) -> None:
        self.alert_frame.grid_remove()

    # ----------------------------------------------------------------- config

    def _combo(self, parent, variable, values) -> ctk.CTkComboBox:
        return ctk.CTkComboBox(
            parent,
            variable=variable,
            values=values,
            state="readonly",
            height=32,
            corner_radius=5,
            border_width=1,
            border_color=HAIR2,
            fg_color=PANEL,
            button_color=PANEL,
            button_hover_color=HAIR,
            dropdown_fg_color="#11161B",
            dropdown_hover_color=HAIR,
            text_color=TEXT,
            font=ctk.CTkFont(family=UI, size=11),
        )

    def _entry(self, parent, placeholder: str, show: str = "") -> ctk.CTkEntry:
        kwargs = dict(
            placeholder_text=placeholder,
            height=32,
            corner_radius=5,
            border_width=1,
            border_color=HAIR2,
            fg_color=PANEL,
            text_color=TEXT,
            placeholder_text_color="#5A636E",
            font=ctk.CTkFont(family=UI, size=11),
        )
        if show:
            kwargs["show"] = show
        return ctk.CTkEntry(parent, **kwargs)

    def _labelled(self, parent, label: str, row: int, column: int, factory):
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.grid(row=row, column=column, sticky="ew", padx=(0, 18), pady=(0, 12))
        wrap.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            wrap, text=label, text_color=MUTED, anchor="w", font=ctk.CTkFont(family=MONO, size=9)
        ).grid(row=0, column=0, sticky="w", pady=(0, 5))
        widget = factory(wrap)
        widget.grid(row=1, column=0, sticky="ew")
        return widget

    def _build_config(self, parent) -> None:
        cfg = ctk.CTkFrame(parent, fg_color="transparent")
        cfg.grid(row=3, column=0, sticky="ew", padx=(30, 30), pady=(12, 0))
        for column in range(3):
            cfg.grid_columnconfigure(column, weight=1, uniform="cfg")

        self.source_var = tk.StringVar()
        self.vpn_var = tk.StringVar()
        self.hotspot_var = tk.StringVar()
        self.band_var = tk.StringVar(value="2.4 GHz (recommended)")
        self.auto_hotspot_var = tk.BooleanVar(value=True)
        self.use_system_proxy_var = tk.BooleanVar(value=True)

        self.source_combo = self._labelled(
            cfg,
            "UPLINK · WHERE THE VPN CONNECTS",
            0,
            0,
            lambda p: self._combo(p, self.source_var, ["(no adapters)"]),
        )
        self.vpn_combo = self._labelled(
            cfg,
            "VPN ADAPTER · SHARED WITH CLIENTS",
            1,
            0,
            lambda p: self._combo(p, self.vpn_var, ["(no adapters)"]),
        )

        self.ssid_entry = self._labelled(
            cfg, "NETWORK NAME", 0, 1, lambda p: self._entry(p, "Aelivrya")
        )
        self.password_entry = self._labelled(
            cfg, "PASSWORD", 1, 1, lambda p: self._entry(p, "8+ characters", show="\u2022")
        )

        self.band_combo = self._labelled(
            cfg,
            "BAND",
            0,
            2,
            lambda p: self._combo(p, self.band_var, ["2.4 GHz (recommended)", "5 GHz", "Auto"]),
        )
        self.hotspot_combo = self._labelled(
            cfg,
            "HOTSPOT ADAPTER · BROADCASTS",
            1,
            2,
            lambda p: self._combo(p, self.hotspot_var, ["(Auto-detect)"]),
        )
        for combo in (self.source_combo, self.vpn_combo):
            combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_telemetry())

        switches = ctk.CTkFrame(cfg, fg_color="transparent")
        switches.grid(row=2, column=0, columnspan=3, sticky="w", pady=(2, 0))

        ctk.CTkSwitch(
            switches,
            text="Start hotspot automatically",
            variable=self.auto_hotspot_var,
            progress_color=ACCENT,
            button_color="#D5D9E4",
            button_hover_color="#FFFFFF",
            text_color=SECOND,
            font=ctk.CTkFont(family=UI, size=10),
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkSwitch(
            switches,
            text="Use Windows system proxy",
            variable=self.use_system_proxy_var,
            command=self._refresh_proxy_status,
            progress_color=ACCENT,
            button_color="#D5D9E4",
            button_hover_color="#FFFFFF",
            text_color=SECOND,
            font=ctk.CTkFont(family=UI, size=10),
        ).grid(row=0, column=1, sticky="w", padx=(24, 0))

        self.proxy_frame = ctk.CTkFrame(cfg, fg_color="transparent")
        self.proxy_frame.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        self.proxy_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.proxy_frame,
            text="UPSTREAM",
            text_color=MUTED,
            font=ctk.CTkFont(family=MONO, size=9),
        ).grid(row=0, column=0, sticky="w")
        self.proxy_status_label = ctk.CTkLabel(
            self.proxy_frame,
            text="\u2014",
            anchor="w",
            text_color=SECOND,
            font=ctk.CTkFont(family=MONO, size=10),
        )
        self.proxy_status_label.grid(row=0, column=1, sticky="ew", padx=(10, 12))

        self.proxy_host_entry = self._entry(self.proxy_frame, "127.0.0.1")
        self.proxy_host_entry.configure(width=140)
        self.proxy_host_entry.grid(row=0, column=2, padx=(0, 6))
        self.proxy_port_entry = self._entry(self.proxy_frame, "7890")
        self.proxy_port_entry.configure(width=70)
        self.proxy_port_entry.grid(row=0, column=3, padx=(0, 10))

        ctk.CTkLabel(
            self.proxy_frame, text="RELAY", text_color=MUTED, font=ctk.CTkFont(family=MONO, size=9)
        ).grid(row=0, column=4, padx=(0, 6))
        self.relay_port_entry = self._entry(self.proxy_frame, "8888")
        self.relay_port_entry.configure(width=66)
        self.relay_port_entry.grid(row=0, column=5, padx=(0, 12))

        ctk.CTkButton(
            self.proxy_frame,
            text="Refresh",
            width=76,
            height=28,
            corner_radius=5,
            fg_color="transparent",
            hover_color=HAIR,
            border_width=1,
            border_color=HAIR2,
            text_color=SECOND,
            font=ctk.CTkFont(family=UI, size=10),
            command=self._refresh_proxy_status,
        ).grid(row=0, column=6)

        ctk.CTkLabel(
            self.proxy_frame,
            text="On the phone: Wi-Fi \u2192 this network \u2192 proxy \u2192 manual \u2192 gateway address above, relay port right.",
            text_color="#5A636E",
            font=ctk.CTkFont(family=UI, size=9),
        ).grid(row=1, column=0, columnspan=7, sticky="w", pady=(8, 0))
        self.proxy_frame.grid_remove()

    # -------------------------------------------------------------------- log

    def _build_log(self, parent) -> None:
        log = ctk.CTkFrame(parent, fg_color="transparent")
        log.grid(row=4, column=0, sticky="nsew", padx=(30, 30), pady=(8, 14))
        log.grid_columnconfigure(1, weight=1)
        log.grid_rowconfigure(2, weight=1)

        ctk.CTkFrame(log, fg_color=HAIR, height=1, corner_radius=0).grid(
            row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6)
        )

        self.devices_btn = ctk.CTkButton(
            log,
            text="DEVICES",
            width=74,
            height=22,
            corner_radius=5,
            border_width=1,
            border_color=HAIR2,
            fg_color="transparent",
            hover_color=HAIR,
            text_color=SECOND,
            font=ctk.CTkFont(family=MONO, size=9),
            command=self._open_devices,
        )
        self.devices_btn.grid(row=1, column=2, sticky="e", padx=(0, 8))

        self.log_chevron = ctk.CTkButton(
            log,
            text="\u25b8",
            width=28,
            height=22,
            corner_radius=4,
            fg_color="transparent",
            hover_color=HAIR,
            text_color=MUTED,
            font=ctk.CTkFont(family=MONO, size=10),
            command=self._toggle_log,
        )
        self.log_chevron.grid(row=1, column=0, sticky="w")

        self.log_last = ctk.CTkLabel(
            log,
            text="LOG",
            text_color=MUTED,
            anchor="w",
            font=ctk.CTkFont(family=MONO, size=10),
        )
        self.log_last.grid(row=1, column=1, sticky="ew", padx=(8, 0))

        self.log_actions = ctk.CTkFrame(log, fg_color="transparent")
        self.log_actions.grid(row=1, column=3, sticky="e")
        for text, command in (
            ("Copy", self._copy_log),
            ("Save", self._save_log),
            ("Clear", self._clear_log),
        ):
            ctk.CTkButton(
                self.log_actions,
                text=text,
                width=58,
                height=24,
                corner_radius=5,
                fg_color="transparent",
                hover_color=HAIR,
                border_width=1,
                border_color=HAIR2,
                text_color=SECOND,
                font=ctk.CTkFont(family=UI, size=9),
                command=command,
            ).pack(side="left", padx=(6, 0))
        self.log_actions.grid_remove()

        self.log_text = ctk.CTkTextbox(
            log,
            height=140,
            fg_color=RAIL,
            border_width=0,
            corner_radius=6,
            text_color="#8E97A3",
            font=ctk.CTkFont(family=MONO, size=10),
            wrap="none",
        )
        self.log_text.grid(row=2, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
        self.log_text.grid_remove()

    def _toggle_log(self) -> None:
        self._log_expanded = not self._log_expanded
        if self._log_expanded:
            self.log_text.grid()
            self.log_actions.grid()
            self.log_chevron.configure(text="\u25be")
        else:
            self.log_text.grid_remove()
            self.log_actions.grid_remove()
            self.log_chevron.configure(text="\u25b8")

        # give the log room without squeezing the form, bounded by the screen
        try:
            width = self.winfo_width()
            height = self.winfo_height()
            if width <= 1:
                width = 1060
            if height <= 1:
                height = 744
            target = height + (150 if self._log_expanded else -150)
            target = max(690, min(target, self.winfo_screenheight() - 80))
            self.geometry(f"{width}x{target}")
        except Exception:
            pass

    # ---------------------------------------------------------------- devices

    def _all_banned(self) -> set:
        def split(value: str) -> set:
            return {
                part.strip().upper().replace("-", ":")
                for part in (value or "").split(",")
                if part.strip()
            }

        return split(getattr(self.config, "banned_macs", "")) | self._session_bans

    def _policy_snapshot(self):
        class Policy:
            pass

        policy = Policy()
        policy.max_devices = getattr(self.config, "max_devices", 0)
        policy.whitelist_only = getattr(self.config, "whitelist_only", False)
        policy.whitelist_macs = getattr(self.config, "whitelist_macs", "")
        policy.banned_macs = ",".join(sorted(self._all_banned()))
        return policy

    def _enforce_access(self) -> None:
        if not self.controller.is_running:
            return
        try:
            devices = clients_api.list_clients()
        except Exception:
            logger.debug("client enumeration failed", exc_info=True)
            return

        decision = access.decide(self._policy_snapshot(), devices)
        block = decision["block"]
        if block != self._last_block:
            access.apply(block)
            self._last_block = block
            if block:
                logger.info("Access rules updated: %s", access.summarise(block))

    def _open_devices(self) -> None:
        if self._devices_win is not None and self._devices_win.winfo_exists():
            self._devices_win.focus()
            self._refresh_devices()
            return

        win = ctk.CTkToplevel(self)
        win.title("Devices")
        win.geometry(f"{int(640 * self._ui_scale)}x{int(520 * self._ui_scale)}")
        win.configure(fg_color=BG)
        win.transient(self)
        win.update_idletasks()
        self._make_frameless(win)
        self._paint_window_border(win)
        win.geometry(
            f"+{self.winfo_x() + (self.winfo_width() - int(640 * self._ui_scale)) // 2}"
            f"+{self.winfo_y() + (self.winfo_height() - int(520 * self._ui_scale)) // 3}"
        )
        self._devices_win = win

        ctk.CTkButton(
            win,
            text="\u2715",
            width=34,
            height=28,
            corner_radius=0,
            border_width=0,
            fg_color="transparent",
            hover_color="#4A1D22",
            text_color=MUTED,
            font=ctk.CTkFont(family=UI, size=10),
            command=win.destroy,
        ).place(relx=1.0, x=0, y=0, anchor="ne")

        ctk.CTkLabel(
            win, text="Devices", text_color=TEXT, font=ctk.CTkFont(family=DISPLAY, size=22)
        ).pack(anchor="w", padx=22, pady=(18, 0))
        self.devices_summary = ctk.CTkLabel(
            win, text="", text_color=MUTED, font=ctk.CTkFont(family=MONO, size=9)
        )
        self.devices_summary.pack(anchor="w", padx=22, pady=(2, 12))

        policy_row = ctk.CTkFrame(win, fg_color="transparent")
        policy_row.pack(fill="x", padx=22)
        ctk.CTkLabel(
            policy_row, text="LIMIT", text_color=MUTED, font=ctk.CTkFont(family=MONO, size=9)
        ).pack(side="left")
        self.limit_entry = self._entry(policy_row, "0")
        self.limit_entry.configure(width=56)
        if getattr(self.config, "max_devices", 0):
            self.limit_entry.insert(0, str(self.config.max_devices))
        self.limit_entry.pack(side="left", padx=(6, 16))

        self.whitelist_var = tk.BooleanVar(value=bool(getattr(self.config, "whitelist_only", False)))
        ctk.CTkSwitch(
            policy_row,
            text="Allow only listed MACs",
            variable=self.whitelist_var,
            progress_color=ACCENT,
            button_color="#D5D9E4",
            button_hover_color="#FFFFFF",
            text_color=SECOND,
            font=ctk.CTkFont(family=UI, size=10),
        ).pack(side="left", padx=(0, 16))

        ctk.CTkButton(
            policy_row,
            text="Apply",
            width=70,
            height=26,
            corner_radius=5,
            fg_color="#EDEFF2",
            hover_color="#FFFFFF",
            text_color="#0A0C0F",
            font=ctk.CTkFont(family=UI, size=10, weight="bold"),
            command=self._apply_policy,
        ).pack(side="left")

        ctk.CTkButton(
            policy_row,
            text="MAC lists",
            width=80,
            height=26,
            corner_radius=5,
            border_width=1,
            border_color=HAIR2,
            fg_color="transparent",
            hover_color=HAIR,
            text_color=SECOND,
            font=ctk.CTkFont(family=UI, size=10),
            command=self._open_mac_lists,
        ).pack(side="right", padx=(0, 8))

        ctk.CTkButton(
            policy_row,
            text="Clear blocks",
            width=96,
            height=26,
            corner_radius=5,
            border_width=1,
            border_color=HAIR2,
            fg_color="transparent",
            hover_color=HAIR,
            text_color=SECOND,
            font=ctk.CTkFont(family=UI, size=10),
            command=self._clear_blocks,
        ).pack(side="right")

        self.device_list = ctk.CTkScrollableFrame(
            win, fg_color=RAIL, corner_radius=6, scrollbar_button_color=HAIR2
        )
        self.device_list.pack(fill="both", expand=True, padx=22, pady=(12, 8))

        ctk.CTkLabel(
            win,
            text="Kick blocks the device now. Ban also keeps it out after it rejoins.",
            text_color="#5A636E",
            font=ctk.CTkFont(family=UI, size=9),
        ).pack(anchor="w", padx=22, pady=(0, 14))

        self._refresh_devices()

    def _refresh_devices(self) -> None:
        win = self._devices_win
        if win is None or not win.winfo_exists():
            self._devices_win = None
            return

        try:
            devices = clients_api.list_clients()
        except Exception:
            devices = []

        decision = access.decide(self._policy_snapshot(), devices)
        self.devices_summary.configure(
            text=f"{len(devices)} connected  ·  {len(decision['block'])} blocked"
        )

        for child in self.device_list.winfo_children():
            child.destroy()

        if not devices:
            ctk.CTkLabel(
                self.device_list,
                text="No devices on the hotspot.",
                text_color=MUTED,
                font=ctk.CTkFont(family=UI, size=10),
            ).pack(anchor="w", padx=10, pady=12)
            return

        for device in devices:
            row = ctk.CTkFrame(self.device_list, fg_color="transparent")
            row.pack(fill="x", pady=2)
            row.grid_columnconfigure(1, weight=1)

            blocked = device["ip"] in decision["block"]
            ctk.CTkLabel(
                row,
                text="\u25cf",
                text_color=BAD if blocked else OK,
                font=ctk.CTkFont(family=UI, size=8),
            ).grid(row=0, column=0, padx=(8, 6))
            ctk.CTkLabel(
                row,
                text=f"{device['ip']}   {device['mac']}",
                text_color=SECOND if blocked else TEXT,
                anchor="w",
                font=ctk.CTkFont(family=MONO, size=10),
            ).grid(row=0, column=1, sticky="w")

            ctk.CTkButton(
                row,
                text="Kick",
                width=52,
                height=24,
                corner_radius=5,
                border_width=1,
                border_color=HAIR2,
                fg_color="transparent",
                hover_color=HAIR,
                text_color=SECOND,
                font=ctk.CTkFont(family=UI, size=9),
                command=lambda d=device: self._kick(d),
            ).grid(row=0, column=2, padx=4)

            ctk.CTkButton(
                row,
                text="Ban",
                width=52,
                height=24,
                corner_radius=5,
                border_width=1,
                border_color="#3A1B1F",
                fg_color="transparent",
                hover_color="#2A1518",
                text_color=BAD,
                font=ctk.CTkFont(family=UI, size=9),
                command=lambda d=device: self._ban(d),
            ).grid(row=0, column=3, padx=(0, 8))

    def _open_mac_lists(self) -> None:
        win = ctk.CTkToplevel(self)
        win.title("MAC lists")
        win.geometry(f"{int(520 * self._ui_scale)}x{int(440 * self._ui_scale)}")
        win.configure(fg_color=BG)
        win.transient(self._devices_win or self)
        win.update_idletasks()
        self._make_frameless(win)
        self._paint_window_border(win)
        win.bind("<Button-1>", lambda event: self._start_move(event, win))
        win.bind("<B1-Motion>", lambda event: self._do_move(event, win))

        ctk.CTkButton(
            win,
            text="\u2715",
            width=34,
            height=28,
            corner_radius=0,
            border_width=0,
            fg_color="transparent",
            hover_color="#4A1D22",
            text_color=MUTED,
            font=ctk.CTkFont(family=UI, size=10),
            command=win.destroy,
        ).place(relx=1.0, x=0, y=0, anchor="ne")

        ctk.CTkLabel(
            win, text="MAC lists", text_color=TEXT, font=ctk.CTkFont(family=DISPLAY, size=20)
        ).pack(anchor="w", padx=20, pady=(16, 2))
        ctk.CTkLabel(
            win,
            text="one address per line, e.g. AA:BB:CC:DD:EE:FF",
            text_color=MUTED,
            font=ctk.CTkFont(family=MONO, size=9),
        ).pack(anchor="w", padx=20, pady=(0, 10))

        def block(title: str, value: str):
            ctk.CTkLabel(
                win, text=title, text_color=MUTED, font=ctk.CTkFont(family=MONO, size=9)
            ).pack(anchor="w", padx=20, pady=(6, 4))
            box = ctk.CTkTextbox(
                win,
                height=110,
                fg_color=RAIL,
                border_width=1,
                border_color=HAIR,
                corner_radius=6,
                text_color=SECOND,
                font=ctk.CTkFont(family=MONO, size=10),
                wrap="none",
            )
            box.pack(fill="x", padx=20)
            box.insert("1.0", value)
            return box

        whitelist_box = block("ALLOWED (used when 'allow only listed MACs' is on)",
                              "\n".join(self._split_macs(getattr(self.config, "whitelist_macs", ""))))
        banned_box = block("BANNED", "\n".join(sorted(self._all_banned())))

        status = ctk.CTkLabel(
            win, text="", text_color=MUTED, font=ctk.CTkFont(family=UI, size=9)
        )
        status.pack(anchor="w", padx=20, pady=(8, 0))

        def save() -> None:
            self.config.whitelist_macs = ",".join(
                self._split_macs(whitelist_box.get("1.0", "end"))
            )
            self.config.banned_macs = ",".join(
                self._split_macs(banned_box.get("1.0", "end"))
            )
            save_config(self.config)
            self._session_bans.clear()
            self._last_block = {}
            self._enforce_access()
            if self._devices_win is not None and self._devices_win.winfo_exists():
                self._refresh_devices()
            status.configure(text="Saved.")
            logger.info("MAC lists updated")

        ctk.CTkButton(
            win,
            text="Save",
            height=34,
            corner_radius=6,
            fg_color="#EDEFF2",
            hover_color="#FFFFFF",
            text_color="#0A0C0F",
            font=ctk.CTkFont(family=UI, size=11, weight="bold"),
            command=save,
        ).pack(anchor="w", padx=20, pady=(12, 16))

    @staticmethod
    def _split_macs(value: str) -> list:
        parts = []
        for chunk in (value or "").replace(",", "\n").splitlines():
            mac = chunk.strip().upper().replace("-", ":")
            if mac:
                parts.append(mac)
        return parts

    def _kick(self, device: dict) -> None:
        self._session_bans.add(device["mac"].upper())
        self._enforce_access()
        self._refresh_devices()

    def _ban(self, device: dict) -> None:
        mac = device["mac"].upper()
        existing = {
            part.strip().upper()
            for part in (getattr(self.config, "banned_macs", "") or "").split(",")
            if part.strip()
        }
        existing.add(mac)
        self.config.banned_macs = ",".join(sorted(existing))
        save_config(self.config)
        logger.info("Banned %s", mac)
        self._enforce_access()
        self._refresh_devices()

    def _apply_policy(self) -> None:
        try:
            self.config.max_devices = int(self.limit_entry.get().strip() or "0")
        except ValueError:
            self.config.max_devices = 0
        self.config.whitelist_only = bool(self.whitelist_var.get())
        save_config(self.config)
        self._last_block = {}
        self._enforce_access()
        self._refresh_devices()

    def _clear_blocks(self) -> None:
        self._session_bans.clear()
        self._last_block = {}
        access.clear()
        logger.info("Cleared device blocks")
        self._refresh_devices()

    # ------------------------------------------------------------------ modes

    # ------------------------------------------------------------- title bar

    def _build_titlebar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=BG, corner_radius=0, height=40)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(1, weight=1)

        title = ctk.CTkLabel(
            bar,
            text="AELIVRYA",
            text_color="#3F4650",
            font=ctk.CTkFont(family=MONO, size=8),
        )
        title.grid(row=0, column=0, sticky="w", padx=(16, 0))

        for widget in (bar, title):
            widget.bind("<Button-1>", self._start_move)
            widget.bind("<B1-Motion>", self._do_move)
            widget.bind("<Double-Button-1>", lambda _e: self._toggle_max())

        specs = (
            ("min", "\u2013", self._minimise),
            ("max", "\u25a1", self._toggle_max),
            ("close", "\u2715", self._close),
        )
        for index, (key, glyph, command) in enumerate(specs):
            button = ctk.CTkButton(
                bar,
                text=glyph,
                width=46,
                height=40,
                corner_radius=0,
                border_width=0,
                fg_color="transparent",
                hover_color="#4A1D22" if key == "close" else "#141A1F",
                text_color="#6B737E",
                font=ctk.CTkFont(family=UI, size=11),
                command=command,
            )
            button.grid(row=0, column=2 + index, sticky="e")
            self._win_buttons = getattr(self, "_win_buttons", {})
            self._win_buttons[key] = button

    def _make_frameless(self, window) -> bool:
        """Strip WS_CAPTION, keeping resize borders, taskbar presence and Alt-Tab."""
        try:
            import ctypes

            user32 = ctypes.windll.user32
            handle = user32.GetParent(window.winfo_id())
            style = user32.GetWindowLongW(handle, -16)
            user32.SetWindowLongW(handle, -16, style & ~0x00C00000)
            user32.SetWindowPos(handle, 0, 0, 0, 0, 0, 0x0027)  # FRAMECHANGED
            return True
        except Exception:
            logger.debug("frameless mode unavailable", exc_info=True)
            return False

    def _apply_frameless(self) -> None:
        self._frameless = self._make_frameless(self)
        self._paint_window_border()

    def _paint_window_border(self, window=None) -> None:
        """Colour the DWM frame so the 1px system border disappears into the app."""
        target = window or self
        try:
            import ctypes

            handle = ctypes.windll.user32.GetParent(target.winfo_id())
            colour = ctypes.c_uint(0x000F0C0A)  # 0x00BBGGRR -> #0A0C0F
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                handle, 34, ctypes.byref(colour), ctypes.sizeof(colour)
            )
        except Exception:
            logger.debug("border colour unavailable", exc_info=True)

    def _start_move(self, event, window=None) -> None:
        target = window or self
        self._drag_offset = (event.x_root - target.winfo_x(), event.y_root - target.winfo_y())

    def _do_move(self, event, window=None) -> None:
        target = window or self
        if not self._drag_offset or target.state() == "zoomed":
            return
        dx, dy = self._drag_offset
        target.geometry(f"+{event.x_root - dx}+{event.y_root - dy}")

    def _minimise(self) -> None:
        self.iconify()

    def _toggle_max(self) -> None:
        try:
            self.state("normal" if self.state() == "zoomed" else "zoomed")
        except Exception:
            pass

    def _close(self) -> None:
        self.on_closing()

    # --------------------------------------------------------------- telemetry

    def _refresh_telemetry(self, clients: int = 0) -> None:
        if not hasattr(self, "telemetry"):
            return
        if self.mode_var.get() == "System proxy":
            interface = self._name_from_display(self.source_var.get())
        else:
            interface = self._name_from_display(self.vpn_var.get())
        try:
            relay = (self.relay_port_entry.get() or "8888").strip()
        except Exception:
            relay = "8888"
        self.telemetry["interface"].configure(text=interface or "\u2014")
        self.telemetry["clients"].configure(text=str(clients))
        self.telemetry["relay"].configure(text=relay or "8888")

    def _rail_mark(self):
        scale = getattr(self, "_ui_scale", 1.0)
        target = max(44, int(round(56 * scale)))
        for size in (44, 56, 72, 88, 112, 128):
            if size < target:
                continue
            path = asset_path(f"icon-{size}.png")
            if path is None:
                continue
            try:
                return tk.PhotoImage(file=str(path))
            except Exception:
                logger.debug("rail mark %s unreadable", size, exc_info=True)
        return None

    # ----------------------------------------------------------------- updates

    def _check_updates_async(self) -> None:
        def worker() -> None:
            try:
                info = updater.check(VERSION)
            except Exception:
                info = None
            if info:
                self.after(0, lambda: self._show_update_badge(info))

        threading.Thread(target=worker, daemon=True, name="update-check").start()

    def _show_update_badge(self, info: dict) -> None:
        self._update_info = info
        self.update_btn.configure(text=f"UPDATE {info['version']}")
        self.update_btn.grid()

    def _open_update_dialog(self) -> None:
        info = self._update_info
        if not info:
            return

        win = ctk.CTkToplevel(self)
        win.title(f"Update {info['version']}")
        win.geometry("560x430")
        win.configure(fg_color=BG)
        win.transient(self)
        win.grab_set()
        win.update_idletasks()
        self._make_frameless(win)
        self._paint_window_border(win)
        win.geometry(
            f"560x430+{self.winfo_x() + (self.winfo_width() - 560) // 2}"
            f"+{self.winfo_y() + (self.winfo_height() - 430) // 3}"
        )

        win.bind("<Button-1>", lambda event: self._start_move(event, win))
        win.bind("<B1-Motion>", lambda event: self._do_move(event, win))

        ctk.CTkButton(
            win,
            text="\u2715",
            width=34,
            height=28,
            corner_radius=0,
            border_width=0,
            fg_color="transparent",
            hover_color="#4A1D22",
            text_color="#6B737E",
            font=ctk.CTkFont(family=UI, size=10),
            command=win.destroy,
        ).place(relx=1.0, x=0, y=0, anchor="ne")

        ctk.CTkLabel(
            win,
            text=f"Aelivrya {info['version']}",
            text_color=TEXT,
            font=ctk.CTkFont(family=DISPLAY, size=22),
        ).pack(anchor="w", padx=22, pady=(20, 2))
        ctk.CTkLabel(
            win,
            text=f"you are running {VERSION}",
            text_color=MUTED,
            font=ctk.CTkFont(family=MONO, size=9),
        ).pack(anchor="w", padx=22, pady=(0, 12))

        notes = ctk.CTkTextbox(
            win,
            height=210,
            fg_color=RAIL,
            border_width=1,
            border_color=HAIR,
            corner_radius=6,
            text_color=SECOND,
            font=ctk.CTkFont(family=MONO, size=10),
            wrap="word",
        )
        notes.pack(fill="both", expand=True, padx=22)
        notes.insert("1.0", info.get("notes") or "No release notes provided.")
        notes.configure(state="disabled")

        status = ctk.CTkLabel(
            win, text="", text_color=MUTED, font=ctk.CTkFont(family=UI, size=10)
        )
        status.pack(anchor="w", padx=22, pady=(8, 0))

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=14)

        ctk.CTkButton(
            row,
            text="Download and restart",
            height=36,
            corner_radius=6,
            fg_color="#EDEFF2",
            hover_color="#FFFFFF",
            text_color="#0A0C0F",
            font=ctk.CTkFont(family=UI, size=12, weight="bold"),
            command=lambda: self._install_update(win, status),
        ).pack(side="left")

        ctk.CTkButton(
            row,
            text="Later",
            height=36,
            width=90,
            corner_radius=6,
            border_width=1,
            border_color=HAIR2,
            fg_color="transparent",
            hover_color=HAIR,
            text_color=SECOND,
            font=ctk.CTkFont(family=UI, size=11),
            command=win.destroy,
        ).pack(side="left", padx=(10, 0))

        ctk.CTkLabel(
            row,
            text="github.com/amirmff/Aelivrya",
            text_color="#4A525C",
            font=ctk.CTkFont(family=MONO, size=8),
        ).pack(side="right")

    def _install_update(self, win, status) -> None:
        info = self._update_info or {}
        if not getattr(sys, "frozen", False):
            status.configure(
                text="Updates can only be installed from the packaged .exe — run from source to skip this."
            )
            return
        if not info.get("url"):
            status.configure(text="This release has no Aelivrya.exe asset.")
            return

        status.configure(text="Downloading…")

        def worker() -> None:
            try:
                path = updater.download(
                    info["url"],
                    lambda done, total: self.after(
                        0,
                        lambda: status.configure(
                            text=f"Downloading… {done // 1048576} MB"
                            + (f" / {total // 1048576} MB" if total else "")
                        ),
                    ),
                )
                if not updater.verify(path, info.get("digest", "")):
                    self.after(0, lambda: status.configure(text="Download failed verification — not installed."))
                    return
                self.after(0, lambda: status.configure(text="Verified. Unpacking…"))
                folder = updater.unpack(path)
                self.after(0, lambda: status.configure(text="Restarting to install…"))
                self.after(700, lambda: updater.install(folder))
                self.after(1600, self.destroy)
            except Exception as exc:
                message = str(exc)
                self.after(0, lambda: status.configure(text=f"Update failed: {message}"))

        threading.Thread(target=worker, daemon=True, name="update-download").start()

    def _set_mode(self, value: str) -> None:
        self.mode_var.set(value)
        self._on_mode_change(value)

    def _style_mode_buttons(self) -> None:
        active = self.mode_var.get()
        for label, button in getattr(self, "mode_buttons", {}).items():
            if label == active:
                button.configure(fg_color="#12161B", text_color=ACCENT, border_color=HAIR2)
            else:
                button.configure(fg_color="transparent", text_color=MUTED, border_color=RAIL)

    def _on_mode_change(self, _choice: Optional[str] = None) -> None:
        self._style_mode_buttons()
        proxy_mode = self.mode_var.get() == "System proxy"

        if proxy_mode:
            self.vpn_combo.configure(state="disabled")
            self.proxy_frame.grid()
        else:
            self.vpn_combo.configure(state="readonly")
            self.proxy_frame.grid_remove()
        self._refresh_telemetry()

    # ------------------------------------------------------------------ focus

    def _iter_widgets(self, parent):
        for child in parent.winfo_children():
            yield child
            yield from self._iter_widgets(child)

    def _wire_focus(self) -> None:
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

            try:
                inner.configure(takefocus=1)
            except Exception:
                pass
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
                border_color=ACCENT, border_width=max(2, int(widget.cget("border_width")))
            )
        except Exception:
            pass

    def _focus_out(self, widget) -> None:
        try:
            color, width = getattr(widget, "_focus_normal", (None, 1))
            widget.configure(border_color=color, border_width=width)
        except Exception:
            pass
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
        self._refresh_telemetry()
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
            max_devices=getattr(self.config, "max_devices", 0),
            whitelist_only=getattr(self.config, "whitelist_only", False),
            whitelist_macs=getattr(self.config, "whitelist_macs", ""),
            banned_macs=getattr(self.config, "banned_macs", ""),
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
        state = status.state
        word, sub = STATE_WORD.get(state, ("Unknown", ""))

        self.hero_state.configure(text=word, text_color=TEXT)

        copy = {
            SharingState.STOPPED: "Not sharing. Pick an interface, then start.",
            SharingState.STARTING: "Negotiating the hotspot and relay\u2026",
            SharingState.RUNNING: "Every client on this hotspot is routed through the tunnel.",
            SharingState.STOPPING: "Tearing down the hotspot\u2026",
        }.get(state, "")
        if state == SharingState.ERROR:
            copy = status.message or "Sharing failed."
        self.hero_sub.configure(text=copy)
        self._draw_dial(state)
        self._set_dial_spinning(state in (SharingState.STARTING, SharingState.STOPPING))

        if state == SharingState.RUNNING:
            self.toggle_btn.configure(
                text="Stop sharing",
                fg_color="#1B1013",
                hover_color="#2A1518",
                text_color=BAD,
                border_width=1,
                border_color="#4A2226",
                state="normal",
            )
            self._set_inputs_enabled(False)
            self.hint.configure(text="")
        elif state in (SharingState.STOPPED, SharingState.ERROR):
            self.toggle_btn.configure(
                text="Start sharing",
                fg_color="#EDEFF2",
                hover_color="#FFFFFF",
                text_color="#0A0C0F",
                border_width=0,
                state="normal",
            )
            self._set_inputs_enabled(True)
            self.hint.configure(text="Requires your VPN client to be connected first.")
        else:
            self.toggle_btn.configure(state="disabled")

        self._refresh_telemetry(status.hotspot_clients)

        if state == SharingState.ERROR:
            self._show_alert(status.message)
        else:
            self._hide_alert()

    def _set_inputs_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        combo_state = "readonly" if enabled else "disabled"

        for button in getattr(self, "mode_buttons", {}).values():
            button.configure(state=state)

        self.source_combo.configure(state=combo_state)
        self.vpn_combo.configure(
            state=combo_state if self.mode_var.get() == "VPN adapter" else "disabled"
        )
        self.hotspot_combo.configure(state=combo_state)
        self.band_combo.configure(state=combo_state)
        for entry in (
            self.ssid_entry,
            self.password_entry,
            self.proxy_host_entry,
            self.proxy_port_entry,
            self.relay_port_entry,
        ):
            entry.configure(state=state)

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
            try:
                preview = lines[-1].split("|")[-1].strip() or lines[-1]
                self.log_last.configure(text="LOG   " + preview[:150])
            except Exception:
                pass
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

        self._devices_ticks += 1
        if self._devices_ticks % 3 == 0:
            threading.Thread(target=self._enforce_access, daemon=True).start()
            if self._devices_win is not None and self._devices_win.winfo_exists():
                self.after(0, self._refresh_devices)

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
