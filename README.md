<div align="center">

<img src="docs/logo.svg" width="104" height="104" alt="Aelivrya logo">

# Aelivrya

### VPN Share — your tunnel, everywhere

Share one VPN connection with every device that joins your hotspot.

![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0d1220?style=flat-square)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Build](https://img.shields.io/badge/build-single%20exe-a78bfa?style=flat-square)
![License](https://img.shields.io/badge/license-see%20NOTICE-22d3ee?style=flat-square)

</div>

---

<img src="docs/screenshot.png" width="820" alt="Aelivrya screenshot">

---

## The gap it fills

Windows can share its **internet** over a Mobile Hotspot. What it can't do is route that
hotspot through a **VPN tunnel** — hotspot clients leave through your physical adapter, not
your tunnel.

Aelivrya fixes that. It points Internet Connection Sharing at your VPN adapter and starts the
hotspot, so a phone, tablet, console or second laptop gets the tunnelled connection the moment
it joins. No client-side configuration in VPN mode.

It is **not** a VPN. It shares one that is already running on your PC — WireGuard, OpenVPN,
Xray/sing-box TUN, Tailscale, or anything else that exposes a network adapter.

## Features

| | |
|---|---|
| **Two sharing modes** | Transparent ICS over a VPN adapter, or an HTTP proxy relay for proxy-only clients |
| **Adapter auto-detection** | Finds your tunnel, your source adapter and the hotspot adapter for you |
| **Live diagnostics** | Adapter table, connected-client count, streaming log with copy/save |
| **Honest status** | Verifies ICS and hotspot state instead of assuming the call worked |
| **One-file build** | `build.ps1` produces a single `Aelivrya.exe` — no Python on the target machine |
| **No telemetry** | Everything is local; no update checks, no analytics |

## Quick start

### Ready-built executable

Download **`Aelivrya.exe`** from the [Releases](../../releases) page and run it. Accept the UAC
prompt — administrator rights are required for ICS, the hotspot and the firewall rule.

No Python, no installer, no dependencies. The executable is built from this repository's source
by the CI workflow and attached to each release — the repository itself is plain Python source.
Nothing is committed as a binary.

### From source

```powershell
git clone https://github.com/amirmff/Aelivrya.git
cd Aelivrya
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

Or just double-click **`run.bat`** — it creates the virtual environment, installs the
dependencies on first run, then launches the app.

## Using it

1. Connect to the internet (Wi-Fi or Ethernet) and **start your VPN**.
2. Launch Aelivrya and accept the admin prompt.
3. Pick your **VPN adapter** — it should show `[Up]`.
4. Set the hotspot name and password, press **Start sharing**.
5. Join the hotspot from the other device.

### Modes

| Mode | Client setup | Best for |
|------|--------------|----------|
| **VPN adapter** *(default)* | None — just join the hotspot | Full-device tunnelling; games, consoles, anything |
| **System proxy** | Set an HTTP proxy manually on the client | Proxy-only clients (Clash, v2rayN, Hiddify) with no TUN adapter |

In *System proxy* mode the app runs a relay on the PC; point the client at
`<gateway IP>:<relay port>` (usually `192.168.137.1:8888`). Only apps that honour the HTTP
system proxy will work that way — browsers do, most games don't.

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
- **Proxy mode** — the hotspot does its own NAT; a small TCP relay forwards
  `gateway:relay_port` → your local proxy port, and a firewall rule admits only
  `192.168.137.0/24`.

## Requirements

- Windows 10 or 11, x64
- Administrator rights
- A Wi-Fi adapter that supports Mobile Hotspot (most laptops)
- A VPN or proxy client already connected

## Devices and access

**Devices** in the log strip opens the guest list: every device on the hotspot with its IP and
MAC, plus the controls that matter when you are sharing a connection you pay for.

| Control | What it does |
|---|---|
| **Kick** | Blocks that device now (until it reconnects) |
| **Ban** | Blocks it and keeps blocking it after it rejoins |
| **Limit** | Caps how many devices may be connected at once |
| **Allow only listed MACs** | Whitelist mode — everyone not listed is blocked |
| **MAC lists** | Edit the allowed and banned addresses directly |
| **Clear blocks** | Remove every Aelivrya firewall rule |

Windows Firewall has no MAC filter, so a decision is enforced against the device's current IP and
re-evaluated every 15 seconds — a banned MAC that picks up a new lease gets blocked again.

## Updates

The packaged app checks this repository's releases on launch. When a newer version exists, an
`UPDATE x.y.z` chip appears in the header; it opens the release notes with a **Download and
restart** action. The new executable is downloaded to `%TEMP%`, its SHA-256 is verified against
the digest GitHub publishes for the asset, and a detached helper swaps it in after the app exits.

Running from source, offline, or with the API rate-limited: the check silently does nothing.
Nothing is installed without your click.

## Build

```powershell
.\build.ps1           # single file  → dist\Aelivrya.exe
.\build.ps1 -OneDir   # folder build → dist\Aelivrya\
```

The single-file build embeds the UAC admin manifest and collects the `customtkinter` assets.
The folder build starts faster (nothing is extracted to `%TEMP%` at launch).

Every tag push builds the exe on GitHub Actions and attaches it to the release — see
[`.github/workflows/build.yml`](.github/workflows/build.yml).

## Project layout

```
Aelivrya/
├── main.py                    entry point (admin check, crash logging)
├── run.bat                    one-click launcher for running from source
├── build.ps1                  builds the standalone exe
├── assets/                    app.ico + PNG marks (window, taskbar and exe icon)
├── tools/
│   └── make_icon.py           regenerates the icon from the logo mark
├── src/
│   ├── ui/app.py              customtkinter interface
│   ├── ui/icon.py             window icon + taskbar AppUserModelID
│   ├── updater.py             GitHub release check + self-replace
│   ├── version.py             single source of the version string
│   ├── sharing_controller.py  orchestrates start/stop, owns hotspot lifecycle
│   ├── hotspot_manager.py     WinRT Mobile Hotspot control
│   ├── ics_manager.py         ICS via HNetCfg COM
│   ├── proxy_relay.py         HTTP/CONNECT relay for proxy mode
│   ├── firewall.py            scoped inbound rule for the relay
│   ├── adapters.py            network adapter enumeration
│   ├── system_proxy.py        reads the Windows proxy configuration
│   └── logger.py              rotating session logs
└── docs/                      logo and screenshots
```

## Design

An instrument panel, not a settings form: a rail for the mode, a radial dial for state, telemetry
in mono, and a hairline grid for the fields. The dial's ring, ticks and centre arch are drawn
per state; the glow behind it is a pre-rendered asset, since Tk has no gradients.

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

**Accessibility.** Every text token measures at least 5.2:1 against the background; every
interactive control takes keyboard focus and draws a 2px accent ring; failures raise a persistent
inline alert with the reason, a recovery hint and a Dismiss action rather than a transient message.

## What it changes on your PC

It needs admin because it configures Windows networking:

| Change | Undone by |
|--------|-----------|
| Starts the Mobile Hotspot | **Stop sharing** (only if Aelivrya started it) |
| Configures ICS between the VPN adapter and hotspot — this disables any other ICS sharing | **Stop sharing** |
| Sets hotspot SSID / password / band | Settings → Mobile hotspot |
| Adds inbound rule `Aelivrya Proxy Relay`, scoped to `192.168.137.0/24` (proxy mode) | **Stop sharing** |

Nothing is installed — the app is a folder, delete it when you're done. It writes
`config.json` and `logs\` next to the executable, so **don't put it in `Program Files`**.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| *Hotspot virtual adapter not found* | Turn Mobile Hotspot on once manually; the Wi-Fi Direct adapter appears after first use |
| *VPN adapter is not connected* | Start your VPN first, then **Refresh adapters** |
| *ICS fails* | Run as admin; make sure the `SharedAccess` service is running |
| Hotspot won't start | Some Wi-Fi drivers block programmatic start — enable it manually, then retry |
| Phone has no internet (proxy mode) | Set the HTTP proxy on the phone; confirm the upstream proxy is reachable on the PC |
| Hotspot name doesn't change | Windows only exposes this through an API that can't be awaited from PowerShell. The app applies it and verifies by read-back — the log prints the name actually in use |
| Nothing happens on launch | The build needs `_internal` beside the exe — extract the zip fully |

Logs live in `logs\aelivrya_*.log`; use **Copy log** / **Save log** in the app.

## Known limitations

- **First start is slow** (~60s on some systems). Most of it is PowerShell round-trips for
  adapter scans and status checks, which is being worked on.
- **The exe is unsigned**, so SmartScreen warns on first launch (*More info → Run anyway*), and
  some antivirus tools flag PyInstaller binaries. Build from source if you prefer.
- **Windows' hotspot settings win** when they conflict: if the SSID can't be applied, the app
  reports the name actually in use rather than pretending it worked.
- **VPN adapter mode needs a real network adapter.** Protocols that don't create one (some
  SOCKS-only setups) can only use proxy mode.

## Credits

- Original project: [Unteonm/VPNShare](https://github.com/Unteonm/VPNShare) by
  [Unteonm](https://github.com/Unteonm) — bug fixes, rebranding and build tooling added here.
- Maintained as **Aelivrya** by [@amirmff](https://github.com/amirmff).

## License

[MIT](LICENSE) for this project's own work — see [NOTICE.md](NOTICE.md) for provenance,
attribution and the upstream licence situation before redistributing.
