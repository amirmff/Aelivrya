# Changelog

All notable changes to **Aelivrya** (formerly VPNShare). The format follows
[Keep a Changelog](https://keepachangelog.com/), and this project uses
[semantic versioning](https://semver.org/).

## [1.0.0] — unreleased

### Changed

- **Releases now ship a folder build instead of a single file.** `Aelivrya-win64.zip` contains
  `Aelivrya\Aelivrya.exe` plus `_internal\`. Extracting is still one click.

  This fixes `Security validation failure: invalid originating onefile parent process (PID not
  found)!` — a PyInstaller **onefile** bootloader check that fails when an updater replaces the
  binary: the re-executed child validates its parent process and aborts if it cannot find it.
  A folder build has no parent/child re-execution at all, so the failure mode disappears. It also
  starts faster (nothing is extracted to `%TEMP%`) and is less likely to trip antivirus heuristics.

- The updater installs a folder: it downloads the archive, checks the SHA-256, unpacks it, and a
  detached helper copies the new files over the install directory with `robocopy /E` — which
  overwrites program files but **leaves `config.json` and `logs\` untouched** — then restarts.
- `build.ps1` defaults to the folder build and writes the zip; `-OneFile` still produces a single
  exe for anyone who wants one (updates are not recommended for that layout).

### Upgrade note

Builds 0.9.x can only update to a release that has an `Aelivrya.exe` asset, so this transition is a
manual one: download `Aelivrya-win64.zip`, extract it, run `Aelivrya\Aelivrya.exe`. Every release
after this one updates in-app again.

## [0.9.1] — released

### Changed

- **Documentation rewritten** as a product page: hero with live release/build/download badges,
  screenshots of the main window, the devices window and the update dialog, a features table,
  adapter-role table, devices/access reference, update flow, a table of everything the app changes
  on the machine, privacy statement and a full project map.
- Repository topics and description set, and the release notes are now hand-written per release
  rather than generated from commit subjects.
- The update dialog footer is shortened to the repository URL so it no longer clips.

## [0.9.0] — released

### Fixed

- **The app offered an update to itself.** `src/version.py` still said `0.7.0` while the latest
  release was `0.8.0`, so every build believed it was out of date. Version is now `0.9.0`, and the
  release workflow **fails the build** when the tag and `version.py` disagree.
- **The update dialog claimed "unverified build".** It now states what is true: published from
  `github.com/amirmff/Aelivrya`, SHA-256 checked after download.
- **The window could not be resized.** Stripping the caption removed the native borders and nothing
  replaced them. Added eight edge/corner grips with the proper resize cursors, live geometry
  updates and min-size clamping — verified against a mapped window (±2 px frame tolerance).
- **A grey strip remained on the update dialog.** The main window's DWM frame was painted dark;
  dialogs were not. Every window now gets the same treatment.
- **Scale was sampled before the window existed**, where Windows reports 96 dpi. The scale is
  re-read once the window is mapped and the geometry, dial canvas and rail mark are rebuilt if it
  changed.

### Changed

- Adapter fields now state their role instead of using terse nouns:
  - `UPLINK · WHERE THE VPN CONNECTS`
  - `VPN ADAPTER · SHARED WITH CLIENTS`
  - `HOTSPOT ADAPTER · BROADCASTS`
- The executable carries a Windows version resource, so Explorer properties and the taskbar show
  `Aelivrya 0.9.0` rather than a blank version.

## [0.8.0] — released

### Added

- **Devices window** — who is on the hotspot, and control over them:
  - live list of attached devices (IP + MAC) from the neighbour table
  - **Kick** (block now) and **Ban** (block and keep out after they rejoin)
  - **device limit** — cap how many clients are allowed
  - **allow only listed MACs** (whitelist mode)
  - **MAC lists** editor for the allowed and banned addresses, plus *Clear blocks*
- Enforcement uses scoped Windows Firewall block rules per IP. Windows cannot filter by MAC,
  so the policy is re-evaluated every 15 s while sharing and a banned MAC is re-blocked if DHCP
  moves it to a new address.

### Changed

- **DPI awareness is enabled before Tk creates a window.** On a 125%/150% display Windows was
  scaling the whole rendered bitmap, which is why text and the logo looked soft. The app now
  renders at native pixels; window geometry and the dial scale with the real display factor.
- **The dial is rasterised.** Rings and ticks are pre-rendered per DPI (320/400/480 px) instead
  of canvas ovals, so the circles are smooth; only the rotating arc stays vector.
- **The .ico is written with a native render per size** (16–256) rather than resampling one
  master, so the taskbar and Explorer entries are crisp.
- The window frame is painted to the app background, removing the light system border.
- **Relay port moved into proxy mode**, next to the upstream fields, with a line explaining what
  phones must set. It is meaningless in VPN mode, where it was previously shown anyway.
- **"Share to" adapter is now visible.** The control existed but was never placed in the layout.

### Fixed

- Relay port appeared in VPN mode with no explanation, which read as an unexplained number.
- The hotspot adapter selector was unreachable from the UI.

## [0.7.0] — released

### Added

- **In-app updates.** On launch Aelivrya asks the GitHub releases API whether a newer version
  exists. If it does, an `UPDATE x.y.z` chip appears in the header; it opens a frameless dialog
  with the release notes and *Download and restart*. The download goes to `%TEMP%`, its SHA-256
  is checked against the digest GitHub publishes for the asset when present, and a detached
  PowerShell helper waits for this process to exit before replacing the executable and
  relaunching it. Offline, rate-limited or malformed responses are ignored silently; updates are
  refused unless running as the packaged `.exe`.

### Changed

- **Frameless window with its own title bar.** The native caption is stripped with Win32
  `SetWindowLong`, keeping `WS_THICKFRAME`, the taskbar entry and Alt-Tab, so resize, minimise
  and maximise still work — all four transitions are verified. The custom bar shows the app name
  and carries drag, double-click-to-maximise, minimise, maximise and close.
- **Crisp rail mark.** The icon is rendered at 44/56/72/88/112/128 px and the closest size to the
  display scale is chosen (56 px at 100%) instead of scaling a single bitmap.
- Version is single-sourced in `src/version.py`, so the rail label and the update check agree.

### Fixed

- **Telemetry showed `—` while a tunnel was selected.** It read the last *saved* config rather
  than the live controls, so the interface, relay port and client count were blank until settings
  were saved. It now reads the current combos and updates on selection.
- Log chevron hit area enlarged from 20×20 to 28×22.

## [0.6.0] — released

### Changed

- **The interface was rebuilt as an instrument panel.** The card stack was the problem: three
  identical rounded panels stacked vertically is a dashboard template, not a design.
  - **Rail** (86px) carries the brand mark and the mode selector as a vertical switch, so the
    form below keeps its width.
  - **Radial dial** replaces the status pill and the coloured dot: 72 tick marks, a state ring,
    a rotating arc while starting/stopping, and the tunnel arch at its centre instead of
    repeating the state word. The state headline now carries the type hierarchy.
  - **Telemetry column**: interface, connected clients and relay port on hairline rules, set in
    monospaced figures, rather than a sentence of status text.
  - **Hairline form grid**: three labelled columns with a rule under the header, no card fills.
    Labels sit above their fields in 9px mono.
  - **Bone-white primary button** (`#EDEFF2`); violet is reserved for the dial, the active mode
    and the focus ring, so the accent reads as a signal rather than decoration.
  - **Collapsible log drawer** replaces the permanently-open textbox: one line by default, and
    the window grows 150px (clamped to the screen) when opened so the form is never squeezed.

- Adapter labels shortened to `name [status]`, which stopped the combo clipping the description.
- Dial geometry scales with the window-scaling factor; at 100% the canvas is 320px with a
  300px ring.
- The radial glow behind the dial is a pre-rendered PNG (`tools/make_aura.py`) because Tk cannot
  draw gradients; Pillow stays out of the runtime bundle.

## [0.5.0] — released

### Changed

- **Accessibility and polish pass, reviewed with the `ui-ux-pro-max` design skill.**
  - **Contrast fixed.** `DIM` was `#6b7488` — **3.78:1** on cards, below the 4.5:1 bar for the
    10px section labels it was used on. Now `#8a93a8` (**5.75:1**). The footer credit was
    `#4b5263` at **2.43:1**; it now uses the same token. Every text token measures ≥4.5:1 on
    its surface (TEXT 14.6:1, MUTED 6.9:1).
  - **Visible keyboard focus.** All 15 interactive controls now take focus and draw a 2px
    violet ring on focus, restored on blur. Previously focus was invisible.
  - **Persistent inline error.** A failed start previously only appeared in the log and the
    status pill. It now raises an inline alert under the form with the reason, a recovery
    hint, and a Dismiss button — visible until dismissed or the state recovers.
  - Section labels 10px → 11px; log actions 26px → 30px tall; pointer cursor on buttons.

- The header mark uses a plain `tk.Label` rather than `CTkLabel`, which warned about a
  non-`CTkImage` and would have required Pillow at runtime.

## [0.4.2] — unreleased

### Changed

- **The real logo mark is now drawn in the app header.** The header previously used a
  canvas approximation of the arch; it now loads `assets/icon-44.png`, the same artwork as the
  window and exe icon, and falls back to the canvas drawing if the asset is missing.
  `tools/make_icon.py` emits that 44 px size alongside the `.ico`.

## [0.4.1] — released

### Fixed

- **No taskbar or title-bar icon.** The window fell back to Tk's default feather and the exe
  had no icon at all. Added `assets/app.ico` — a 16/24/32/48/64/128/256 px icon generated from
  the logo mark by `tools/make_icon.py` — plus:
  - `src/ui/icon.py` sets the window icon at startup and resolves it inside a PyInstaller
    bundle (`_MEIPASS`), beside the exe, or from the source tree.
  - `--icon assets/app.ico` embeds the exe icon; `--add-data "assets;assets"` bundles the
    runtime copy for the window.
  - `SetCurrentProcessExplicitAppUserModelID` so Windows groups the taskbar entry under
    Aelivrya rather than `python.exe` when run from source.

## [0.4.0] — released

### Changed

- **Interface rework.** The single flat settings card is now three grouped cards
  (Connection / Hotspot / Log) on a layered dark palette — window `#0e1016`,
  cards `#151822`, insets `#1c2030` — with 1px borders for definition.
  - **Segmented mode switch** replaced the "Sharing mode" dropdown. Both modes stay
    visible and the inactive one dims instead of the form jumping.
  - **Status pill** in the header, tinted per state (grey / amber / green / red) with a
    dot and client count, instead of a coloured text label.
  - **Primary action promoted** to a full-width button in the brand violet; Save and
    Refresh demoted to bordered ghost buttons.
  - **Log card** gets a floor height (`minsize=160`) so it no longer collapses when the
    proxy panel opens, and its Copy / Save / Clear buttons moved into the card header.
  - Switches replace checkboxes; network name and password share a row; band and
    auto-start share a row. Default window is now 980×900 (minimum 880×800).
  - The logo mark is drawn directly on a canvas (tunnel arch) in the header.

### Fixed

- The mode toggle no longer hides the VPN adapter row, which used to reflow the whole
  form on every switch.

## [0.3.0] — released

### Changed

- **Renamed the project to Aelivrya**, tagline *"VPN Share — your tunnel, everywhere."*
  - Application window title, header wordmark and accent colour
  - Executable name: `Aelivrya.exe`
  - Log files: `aelivrya_*.log`
  - Default hotspot SSID: `Aelivrya`
  - Firewall rule: `Aelivrya Proxy Relay` (the old `VPNShare Proxy Relay` rule is
    removed automatically if a previous build left one behind)
- Added a **"Created by @amirmff"** credit line in the app footer.

### Fixed

- **"Stop sharing" left the Mobile Hotspot broadcasting in *System proxy* mode.**
  `SharingController.stop()` only called `stop_hotspot()` when the mode was *not*
  `system_proxy`, so in proxy mode the relay and firewall rule were torn down but the
  hotspot kept running. The controller now tracks whether *it* started the hotspot
  (`_hotspot_started_by_app`) and stops it in both modes. A hotspot the user turned on
  manually is still left alone, and that case is logged explicitly.

- **The stop result was never verified.** `stop_hotspot()` reported `STOPPED_OK`
  unconditionally, including when nothing had been stopped. It now returns a bool,
  polls `TetheringOperationalState` until Windows reports `Off` (tethering teardown is
  asynchronous), and the UI reports honestly when the hotspot is still up instead of
  claiming success.

- **Stop fired one `StopTetheringAsync` per network profile.** Tethering state is
  machine-wide, so every profile's manager reports `On`; stopping now takes a single
  call (10 calls / ~5s → 1 call / ~3.6s).

## [0.2.0] — unreleased

Fixes found by running the app end to end and reading the code against the real Windows APIs.

### Fixed

- **Proxy mode crashed on Start sharing** (`NameError: name '_run_powershell' is not defined`).
  `src/firewall.py` imported `run_powershell` but called `_run_powershell`, so the relay's
  firewall rule was never created and sharing aborted. Both `open_relay_port()` and
  `close_relay_port()` were affected — the latter would also have failed on Stop.

- **Hotspot SSID always logged as `(unknown SSID)`.** The code called
  `GetCurrentAccessPointConfigurationAsync()`, which does not exist on
  `NetworkOperatorTetheringManager`. The resulting exception was swallowed, so the SSID was
  always empty. Replaced with the synchronous `GetCurrentAccessPointConfiguration()` in all
  three places that need it (`get_hotspot_status`, `start_hotspot`, `start_hotspot_from_adapter`).

- **SSID/password changes were reported as failures even when they worked.**
  `ConfigureAccessPointAsync` returns an `IAsyncOperation<T>` that PowerShell 5.1 cannot
  marshal — it arrives as a bare `__ComObject`. Windows still applies the request. The app
  now verifies by reading the settings back instead of trusting the return code, and only
  warns when the value really did not change.

- **VPN mode aborted if the hotspot config call failed.** In `start_hotspot_from_adapter` the
  same call was unguarded, so an unavoidable PowerShell limitation made the whole start fail.
  It is now wrapped and treated as best-effort.

- **Removed a fake "registry fallback".** The app wrote
  `HKCU:\Software\Microsoft\OS\Settings\Networks\WiFiHotSpot` and claimed it saved the hotspot
  settings. That key does not exist on Windows and is not read by anything. Removed.

### Added

- Single-file executable build (`build.ps1`, PyInstaller, `--uac-admin`, `--collect-all customtkinter`).
- GitHub Actions workflow that builds the exe on tag pushes and attaches it to the release.
- `requirements-dev.txt` for build-time dependencies.

### Changed

- Frozen-build support: `src.APP_ROOT` resolves to the executable's folder when frozen, so
  `config.json` and `logs\` stay next to the exe instead of disappearing into PyInstaller's
  temporary extraction directory. `src/admin.py` re-launches the executable directly when frozen.
- Hotspot config failures are logged as one actionable line (with the SSID actually in use)
  instead of a multi-line PowerShell stack trace.

## [0.1.0] — upstream

Initial version by [Unteonm](https://github.com/Unteonm/VPNShare): admin GUI that creates a
Mobile Hotspot from a selected VPN profile, with adapter diagnostics and shareable logs.
