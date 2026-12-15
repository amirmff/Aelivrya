<div align="center">

<img src="docs/logo.svg" width="108" height="108" alt="Aelivrya">

# Aelivrya

**VPN Share — your tunnel, everywhere.**

Share one VPN connection with every device that joins your hotspot.

[![Release](https://img.shields.io/github/v/release/amirmff/Aelivrya?style=flat-square&color=A78BFA&label=release)](https://github.com/amirmff/Aelivrya/releases)
[![Build](https://img.shields.io/github/actions/workflow/status/amirmff/Aelivrya/build.yml?style=flat-square&label=build)](https://github.com/amirmff/Aelivrya/actions)
[![Downloads](https://img.shields.io/github/downloads/amirmff/Aelivrya/total?style=flat-square&color=5BE3A6)](https://github.com/amirmff/Aelivrya/releases)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0A0C0F?style=flat-square)](https://github.com/amirmff/Aelivrya)
[![License](https://img.shields.io/badge/license-MIT-22D3EE?style=flat-square)](LICENSE)

</div>

---

<img src="docs/screenshot.png" width="100%" alt="Aelivrya main window">

---

## Why this exists

Windows can share its **internet** over a Mobile Hotspot. It cannot route that hotspot through a
**VPN tunnel** — clients on the hotspot leave through your physical adapter, not the tunnel.

Aelivrya closes that gap. It points Internet Connection Sharing at your VPN adapter and starts
the hotspot, so a phone, tablet, console or second laptop gets the tunnelled connection the moment
it joins. In VPN mode there is nothing to configure on the client.

It is **not a VPN**. It shares one that is already running on your PC — WireGuard, OpenVPN,
Xray/sing-box TUN, Tailscale, or anything else exposing a network adapter.

## Features

| | |
|---|---|
| **Two sharing modes** | Transparent ICS over a VPN adapter, or an HTTP proxy relay for proxy-only clients |
| **Devices & access** | Live client list with kick, ban, device limit, whitelist and MAC lists |
| **In-app updates** | Checks GitHub releases, shows the changelog, verifies SHA-256, self-replaces |
| **Native chrome** | Frameless window with its own title bar, eight-way resize grips and DPI-correct rendering |
| **Honest status** | Verifies ICS and hotspot state instead of assuming the call worked |
| **One-file build** | `build.ps1` produces a single `Aelivrya.exe` — no Python on the target machine |
| **Local only** | No analytics, no accounts. The only request is the update check, and it does nothing offline |

## Install

### Ready-built bundle

Download **`Aelivrya-win64.zip`** from [Releases](https://github.com/amirmff/Aelivrya/releases),
extract it, and run **`Aelivrya\Aelivrya.exe`**. Accept the UAC prompt — administrator rights are
required for ICS, the hotspot and firewall rules.

No Python, no installer, no dependencies. The bundle is built from this repository by CI and
attached to each release; the repository itself is plain Python source, nothing committed as a
binary.

> The exe is **not code-signed**, so SmartScreen may warn on first launch
> (*More info → Run anyway*). Some AV tools flag PyInstaller binaries; build from source if you
> prefer.

### From source

```powershell
git clone https://github.com/amirmff/Aelivrya.git
cd Aelivrya
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

Or double-click **`run.bat`** — it creates the venv, installs dependencies on first run, then
launches the app.

## Using it

1. Connect to the internet and **start your VPN**.
2. Launch Aelivrya, accept the admin prompt.
3. Pick your **VPN adapter** — it should show `[Up]`.
4. Set the hotspot name and password, press **Start sharing**.
5. Join the hotspot from the other device.

The three adapter fields state their role:

| Field | Meaning |
|---|---|
| `UPLINK · WHERE THE VPN CONNECTS` | Your physical connection — what the VPN itself rides on |
| `VPN ADAPTER · SHARED WITH CLIENTS` | The tunnel whose traffic the hotspot hands out |
| `HOTSPOT ADAPTER · BROADCASTS` | The Wi-Fi Direct adapter; **Auto-detect** is correct unless detection fails |

### Modes

| Mode | Client setup | Best for |
|---|---|---|
| **VPN adapter** *(default)* | None — just join the hotspot | Full-device tunnelling: phones, consoles, anything |
| **System proxy** | Set an HTTP proxy on the client | Proxy-only setups (Clash, v2rayN, Hiddify) with no TUN adapter |

In *System proxy* mode a relay runs on the PC. On the phone: Wi-Fi → this network → proxy →
manual → host `192.168.137.1`, port `8888`. Only apps that honour the HTTP system proxy will work
that way — browsers do, most games do not.

## How it works

```
   VPN adapter            hotspot adapter          clients
 ┌──────────────┐      ┌───────────────────┐    ┌──────────┐
 │  WireGuard   │      │ Microsoft Wi-Fi   │    │  phone   │
 │  OpenVPN     │ ───► │ Direct Virtual    │ ─► │  tablet  │
 │  Xray / TUN  │ ICS  │ Adapter           │    │  laptop  │
 └──────────────┘      └───────────────────┘    └──────────┘
        ▲
        │  your PC's own traffic keeps flowing as usual
```

- **VPN mode** — ICS NATs from the Wi-Fi Direct adapter to the VPN adapter.
- **Proxy mode** — the hotspot does its own NAT; a TCP relay forwards `gateway:relay` to your local
  proxy port, and a firewall rule admits only `192.168.137.0/24`.

## Devices and access

<img src="docs/devices.png" width="520" align="right" alt="Devices window">

**Devices** in the log strip lists everyone attached to the hotspot with their IP and MAC.

| Control | What it does |
|---|---|
| **Kick** | Blocks that device now, until it reconnects |
| **Ban** | Blocks it and keeps blocking after it rejoins |
| **Limit** | Caps how many devices may be connected at once |
| **Allow only listed MACs** | Whitelist mode — anyone not listed is blocked |
| **MAC lists** | Edit allowed and banned addresses directly |
| **Clear blocks** | Removes every Aelivrya firewall rule |

Windows Firewall has no MAC filter, so a decision is enforced against the device's **current IP**
and re-evaluated every 15 seconds — a banned MAC that picks up a new lease is blocked again.

<br clear="right">

## Updates

<img src="docs/update.png" width="480" align="right" alt="Update dialog">

The packaged app asks this repository's releases API on launch. When a newer version exists an
`UPDATE x.y.z` chip appears in the header; it opens the release notes with **Download and restart**.

The new build is downloaded to `%TEMP%`, its SHA-256 compared against the digest GitHub publishes
for the archive, unpacked, and then a detached helper copies the files over the install folder with
`robocopy /E` once the app exits — **`config.json` and `logs\` are left alone** — and restarts it.

Running from source, offline, or rate-limited: the check silently does nothing. Nothing installs
without your click.

> Releases ship a **folder** bundle, not a single file. A onefile exe re-executes itself and
> validates its parent process, which fails when an updater swaps the binary mid-flight
> (`invalid originating onefile parent process`). The folder layout has no such handshake.

<br clear="right">

## What it changes on your PC

| Change | Undone by |
|---|---|
| Starts the Mobile Hotspot | **Stop sharing** (only when Aelivrya started it) |
| Configures ICS between VPN adapter and hotspot — disables any other ICS sharing | **Stop sharing** |
| Sets hotspot SSID / password / band | Settings → Mobile hotspot |
| Adds `Aelivrya Proxy Relay`, scoped to `192.168.137.0/24` (proxy mode) | **Stop sharing** |
| Adds `Aelivrya Block <ip>` rules while devices are kicked, banned or over the limit | **Clear blocks** in Devices |

Nothing is installed. The app is a folder — delete it when done. It writes `config.json` and
`logs\` next to the executable, so **don't put it in `Program Files`**.

## Requirements

- Windows 10 or 11, x64
- Administrator rights
- A Wi-Fi adapter that supports Mobile Hotspot (most laptops)
- A VPN or proxy client already connected

## Interface

An instrument panel, not a settings form: a rail for the mode, a radial dial for state, telemetry
in mono, and a hairline grid for the fields.

| Token | Value | Use | Contrast on `BG` |
|---|---|---|---|
| `BG` | `#0A0C0F` | window | — |
| `RAIL` | `#07090B` | mode rail, log surface | — |
| `PANEL` | `#0F1317` | fields | — |
| `HAIR` | `#1A1F26` | 1px rules, rings | — |
| `TEXT` | `#E8EAED` | headings, values | 16.3:1 |
| `SECOND` | `#98A2AE` | body copy | 7.6:1 |
| `MUTED` | `#7C8590` | labels, metadata | 5.2:1 |
| `ACCENT` | `#A78BFA` | brand, dial, focus ring | 7.2:1 |
| `OK` / `WARN` / `BAD` | `#5BE3A6` / `#F2B455` / `#F2686B` | state | 12.1 / 10.7 / 6.5:1 |

**Accessibility.** Every text token measures ≥5.2:1; every interactive control takes keyboard focus
and draws a 2px accent ring; failures raise a persistent inline alert with the reason, a recovery
hint and a Dismiss action rather than a message that disappears.

## Build

```powershell
.\build.ps1           # folder bundle → dist\Aelivrya-win64.zip
.\build.ps1 -OneFile  # single exe    → dist\Aelivrya.exe
```

The bundle embeds the UAC admin manifest, the Windows version resource and the `customtkinter`
assets. The folder layout starts faster (nothing extracted to `%TEMP%`) and is what releases ship.

Every tag push builds the bundle on GitHub Actions and attaches it to the release. The workflow also
**fails if `src/version.py` does not match the tag**, so a release can never misreport its version.

## Project layout

```
Aelivrya/
├── main.py                     entry point (admin check, crash logging)
├── run.bat                     one-click launcher for running from source
├── build.ps1                   builds the standalone exe
├── src/
│   ├── ui/app.py               customtkinter interface
│   ├── ui/icon.py              window icon + taskbar AppUserModelID
│   ├── sharing_controller.py   orchestrates start/stop, owns hotspot lifecycle
│   ├── hotspot_manager.py      WinRT Mobile Hotspot control
│   ├── ics_manager.py          ICS via HNetCfg COM
│   ├── proxy_relay.py          HTTP/CONNECT relay for proxy mode
│   ├── firewall.py             scoped relay rule
│   ├── clients.py              neighbour-table client enumeration
│   ├── access.py               device limit / whitelist / bans → firewall rules
│   ├── adapters.py             network adapter enumeration
│   ├── system_proxy.py         reads the Windows proxy configuration
│   ├── updater.py              GitHub release check + self-replace
│   ├── version.py              single source of the version string
│   ├── dpi.py                  DPI awareness + display scale
│   └── logger.py               rotating session logs
├── assets/                     icon (per size), dial faces, glow
├── tools/
│   ├── make_assets.py          icon + dial rasterisation
│   └── make_version_info.py    Windows version resource
└── docs/                       logo, screenshots
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| *Hotspot virtual adapter not found* | Turn Mobile Hotspot on once manually; the Wi-Fi Direct adapter appears after first use |
| *VPN adapter is not connected* | Start your VPN first, then **Refresh** |
| *ICS fails* | Run as admin; make sure the `SharedAccess` service is running |
| Hotspot won't start | Some Wi-Fi drivers block programmatic start — enable it manually, then retry |
| Phone has no internet (proxy mode) | Set the HTTP proxy on the phone; confirm the upstream proxy is reachable on the PC |
| Hotspot name doesn't change | Windows exposes this through an API PowerShell cannot await. The app applies it and verifies by read-back; the log prints the name actually in use |
| Nothing happens on launch | Dismissed the UAC prompt? The app cannot run without elevation |

Logs live in `logs\aelivrya_*.log`; use **Copy log** / **Save log** in the app.

## Known limitations

- **First start takes up to a minute** on some systems. Most of it is PowerShell round-trips for
  adapter scans and status polling — the next performance target.
- **Unsigned binary.** SmartScreen warns on first launch; there is no code-signing certificate.
- **Windows' hotspot settings win** when they conflict: if the SSID cannot be applied, the app
  reports the name actually in use rather than claiming success.
- **VPN mode needs a real network adapter.** SOCKS-only setups can only use proxy mode.

## Privacy

No telemetry, no analytics, no accounts. The app reads local network state and writes
`config.json` and logs beside itself. The only outbound request is `GET /releases/latest` to
`api.github.com` at startup, and only the packaged build does it — run from source and it does not
happen at all.

## Credits

- Original project: [Unteonm/VPNShare](https://github.com/Unteonm/VPNShare) by
  [Unteonm](https://github.com/Unteonm) — bug fixes, rebranding, device controls and tooling added here.
- Maintained as **Aelivrya** by [@amirmff](https://github.com/amirmff).

## License

[MIT](LICENSE) for this project's own work. See [NOTICE.md](NOTICE.md) for provenance, attribution
and the upstream licence situation before redistributing.
