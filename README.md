<div align="center">
  <img src="docs/banner.png" width="100%" alt="Aelivrya — share a VPN connection over your Windows Wi-Fi hotspot with WireGuard, OpenVPN or a local proxy">
</div>

<p align="center">
  <a href="https://github.com/amirmff/Aelivrya/releases/latest"><img src="https://img.shields.io/github/v/release/amirmff/Aelivrya?style=for-the-badge&label=release&color=7C6CF0&logo=github&logoColor=white" alt="Latest release"></a>
  <img src="https://img.shields.io/github/license/amirmff/Aelivrya?style=for-the-badge&color=7C6CF0" alt="License: MIT">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-2B6CB0?style=for-the-badge&logo=windows11&logoColor=white" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/Rust-1.85%2B-DEA584?style=for-the-badge&logo=rust&logoColor=black" alt="Rust 1.85+">
  <img src="https://img.shields.io/github/downloads/amirmff/Aelivrya/total?style=for-the-badge&label=downloads&color=7C6CF0" alt="Downloads">
</p>

<h1 align="center">Aelivrya — share your VPN over a Windows hotspot</h1>

<p align="center"><b>One VPN. Every device on your hotspot.</b><br>
A native Windows app that shares a VPN connection — or a local proxy — with every phone, tablet and laptop that joins your Wi-Fi hotspot.</p>

<p align="center">
  <a href="https://github.com/amirmff/Aelivrya/releases/latest"><b>Download</b></a> ·
  <a href="https://amirmff.github.io/Aelivrya/">Website</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="#build-from-source">Build</a> ·
  <a href="docs/DESIGN.md">Design notes</a>
</p>

---

**Aelivrya** shares a VPN connection over your Windows Wi-Fi hotspot, so every phone, tablet, console or laptop that joins gets the tunnelled internet — WireGuard, OpenVPN, Xray/sing-box TUN, Tailscale, or any VPN client that exposes a network adapter. If your VPN client only offers a local HTTP proxy, Aelivrya can share that too.

Windows' built-in Mobile Hotspot shares your physical uplink, not your tunnel; Aelivrya makes your VPN the thing hotspot clients use. It is not a VPN client itself — it shares one that is already connected on your PC, so in VPN mode there is nothing to configure on the client.

**Version 2.0 is a ground-up native rebuild** of the original Python/Tk app: direct WinRT and Win32 calls, a DirectX 12 renderer, and one self-contained `.exe` with no Python, no PowerShell and no runtime to install. The 1.x Python/Tk line remains available at tag [`v1.0.1`](https://github.com/amirmff/Aelivrya/tree/v1.0.1).

## Highlights

- **Two source modes** — a VPN adapter, resolved to its real Windows connection profile, or a local HTTP proxy through the built-in relay.
- **The hotspot under your control** — SSID, password (with an eye toggle), band and Wi-Fi adapter, driven by WinRT's `NetworkOperatorTetheringManager`.
- **Devices are first-class** — live client list, kick, ban, allow, device limit, MAC whitelist and "only listed MACs" mode.
- **Traffic that is real** — per-interface totals and live rates with a 90-second sparkline; no invented per-device numbers.
- **Nothing silently falls back** — a chosen source must resolve; a chosen hotspot adapter is verified by observation and stopped if Windows ignores it.
- **Native end to end** — DirectX 12 via wgpu, per-monitor-v2 DPI, UAC manifest, version resource, icon, self-updater and diagnostics.

## Screenshots

![Aelivrya — main window](docs/screenshot.png)

| **Devices & access control** | **Password reveal** |
|:---:|:---:|
| <img src="docs/screenshot-devices.png" alt="Devices window"> | <img src="docs/screenshot-password.png" alt="Password field with the eye toggle showing its value"> |
| Live clients, one-click kick / ban / allow, the device limit and MAC lists. | Masked by default — click the eye to check what you typed. |

<p align="center"><img src="docs/screenshot-traffic.png" width="70%" alt="Traffic window"></p>
<p align="center"><sub>Traffic — per-interface totals, live rate and sparkline. It starts sampling when sharing starts.</sub></p>

## Install

**Requirements:** Windows 10 or 11 (x64), a Wi-Fi adapter that supports Windows Mobile Hotspot, and a VPN adapter or a local HTTP proxy to share.

1. Download **`Aelivrya.exe`** from the [latest release](https://github.com/amirmff/Aelivrya/releases/latest).
2. Run it and accept the UAC prompt — the hotspot, firewall rules and relay need administrator rights.
3. Pick a source and check the hotspot settings, then press **Start sharing**.
4. Join the hotspot from your other devices. In proxy mode, also point each client's HTTP proxy at the `RELAY` address shown in the app (`192.168.137.1:<port>`).

One file, no installer, no runtime. Settings (`config.json`) and logs (`logs\aelivrya_<timestamp>.log`) are written next to the executable, so keep it in a folder you can write to.

> **Note**
> The executable is not code-signed, so Windows SmartScreen may warn on first launch. You can verify the download against the `SHA256SUMS.txt` published with the release.

## How it works

```
 VPN adapter ─┐                                ┌─ Wi-Fi hotspot  (192.168.137.1)
              ├──▶  Aelivrya (WinRT + Win32)  ──┤
 local proxy ─┘                                └─ phones, tablets, laptops
```

**Source** answers *whose internet do clients get?*

- **VPN adapter** — pick your tunnel. Aelivrya resolves it, by interface GUID, to its Windows `ConnectionProfile` and shares that profile. If the adapter has no live profile, Start fails with a reason; it never falls back to a different connection.
- **Proxy** — for VPN clients that only expose a local HTTP proxy. Clients set their HTTP proxy to `192.168.137.1:<relay_port>`; the built-in relay forwards HTTP and `CONNECT` traffic to the upstream proxy you configured, so it still leaves through the tunnel. A firewall rule scoped to the hotspot subnet is added while sharing.

**Sink** answers *which radio do clients join?*

- Choose a Wi-Fi adapter or leave it on **Auto**, then set the network name, password (8+ characters) and band (Any / 2.4 GHz / 5 GHz).
- Windows only exposes adapters through connection profiles, so a chosen sink is verified by observation: after starting, the app reads which interface actually holds `192.168.137.1`. If that is not the adapter you picked, the hotspot is stopped and Start fails with both names — a chosen sink is a promise, not a hint.

**Working principles**

- **Identity is the interface GUID**, never a display name — names are localised and change.
- **No silent fallbacks** — a source that cannot be resolved is an error with a reason and a suggestion.
- **Observed, not assumed** — every step is read back; the UI shows what the OS reports.
- **The UI never blocks** — sharing runs on a worker thread.
- **Honest numbers** — Windows exposes traffic per interface, not per client. Aelivrya shows what exists and says so.

## What it changes on your PC

| Change | Undone by |
|---|---|
| Starts the Mobile Hotspot through the WinRT tethering manager | **Stop sharing** |
| Sets the hotspot name, password and band (read back and reported) | Change them in the app, or Windows Settings → Mobile hotspot |
| Adds `Aelivrya Proxy Relay <port>`, inbound TCP scoped to `192.168.137.0/24` (proxy mode) | **Stop sharing** |
| Adds `Aelivrya Block <ip>` inbound rules for kicked, banned, not-whitelisted or over-limit devices | **Clear blocks** in Devices, or **Stop sharing** |

Nothing is installed and no service is created. `config.json` and `logs\` are written next to the executable — put it in a folder you can write to, not under `Program Files`.

## What's inside

| Area | What you get |
|---|---|
| **Sharing** | WinRT `NetworkOperatorTetheringManager`: configure AP (SSID, password, band), start, stop, read state back |
| **Source resolution** | VPN adapter → `ConnectionProfile` by interface GUID; proxy mode → HTTP/CONNECT relay forwarding to the configured upstream |
| **Sink resolution** | `Auto` or a chosen Wi-Fi adapter; `192.168.137.1` observation decides which adapter is really broadcasting |
| **Devices** | `GetIpNetTable` client discovery; pure, unit-tested policy: ban, kick, allow, limit, whitelist, MAC lists, clear blocks |
| **Enforcement** | `INetFwPolicy2` inbound rules (`Aelivrya Block <ip>`), re-evaluated every 3 s while sharing |
| **Traffic** | `GetIfTable2` per-interface totals and rates, with a live sparkline |
| **Diagnostics** | In-app panel and `--diagnose`: adapters with GUIDs, profiles, tethering state, ICS capability, elevation, renderer and graphics hooks |
| **Updates** | GitHub release check, SHA-256 verification, self-replace helper — no PowerShell in the path |
| **Config & logs** | `config.json` stores GUIDs, never names; session logs keep the last 20 runs |
| **Shell** | Instrument-style egui UI: rail, dial, source/sink form, telemetry, log strip; password reveal eye; centred layout; properly sized panels |
| **Packaging** | One ~6.4 MB `.exe`: `requireAdministrator` manifest, per-monitor-v2 DPI awareness, icon and version resource |
| **Renderer** | DirectX 12 via wgpu by default; OpenGL (`--glow`) as an opt-in fallback |

## Known limitations

Honest edges, not hidden:

- **Legacy ICS is not implemented.** Enabling Internet Connection Sharing through `HNetCfg` was investigated and shelved: the connection objects fault (`0xC0000005`) across four apartment architectures tried. Sharing works through the WinRT tethering manager; see [Design notes §7.6](docs/DESIGN.md#76-ics-status).
- **Device blocks are host-firewall rules, not a forwarding filter.** A block is applied to the client's current IP and re-evaluated every 3 s, so a banned MAC that gets a new lease is blocked again. Windows Firewall does not filter packets the host *forwards* between clients and the uplink; a hard per-client block needs a WFP filter at the forwarding layer.
- **Per-device traffic is not shown**, because Windows exposes byte counters per interface only (`GetIfTable2`). Per-client accounting would need a WFP callout or packet capture.
- **Proxy mode relays HTTP and `CONNECT`** to an upstream HTTP proxy; it is a relay, not a TLS terminator, cache or SOCKS server.
- **Windows 10/11 x64 only.** WinRT tethering and firewall policy have no portable equivalent.

## Command line

The same `.exe` is also a small diagnostic and automation tool:

| Command | Does |
|---|---|
| `Aelivrya.exe --probe` | adapters, hotspot state, clients, capabilities — quick |
| `Aelivrya.exe --diagnose` | full environment: adapter GUIDs, WinRT profiles, tethering, ICS, relay bind, elevation |
| `Aelivrya.exe --start` / `--stop` | run the sharing path from `config.json` headlessly |
| `Aelivrya.exe --relay` | run the proxy relay headlessly (same config as the UI) |
| `Aelivrya.exe --check-update` | release check with timings |
| `Aelivrya.exe --download-update` | fetch the release asset and verify its digest |
| `Aelivrya.exe --ics-connections` | ICS capability report |
| `Aelivrya.exe --glow` | force the OpenGL renderer instead of DirectX 12 |
| `Aelivrya.exe --fw-apply` / `--fw-clear` | apply or clear the self-test firewall rule |
| `Aelivrya.exe --relay-rule <port>` | add the relay's firewall allow rule |

`AELIVRYA_RENDERER=glow` is the environment-variable equivalent of `--glow`.

## Build from source

Prerequisites: [Rust](https://rustup.rs) 1.85 or newer (edition 2024) and the MSVC C++ Build Tools.

```powershell
git clone https://github.com/amirmff/Aelivrya.git
cd Aelivrya
rustup default stable-x86_64-pc-windows-msvc

# Tests and debug builds skip the UAC manifest so they can run unelevated
$env:AELIVRYA_NO_MANIFEST = 1
cargo test
cargo run

# Release builds must embed the admin manifest: clear the variable first
Remove-Item Env:AELIVRYA_NO_MANIFEST
cargo build --release
```

The release binary is `target\release\Aelivrya.exe` (~6.4 MB; `opt-level = "s"`, LTO, one codegen unit, `panic = "abort"`, stripped). The GitHub workflow runs the 16 unit tests and builds the release on every `v*` tag, checks the embedded admin manifest and version resource, and attaches the executable to the release.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Phone has no internet in proxy mode | Set the client's HTTP proxy to the `RELAY` address shown in the app; confirm the upstream proxy in the SOURCE field is reachable on this PC |
| Hotspot will not start | Some Wi-Fi drivers block programmatic start — enable Mobile Hotspot once from Windows Settings, then retry |
| Hotspot name did not change | Windows may keep its own name; the app reads the configuration back and reports what was actually applied |
| Nothing happens on launch | Dismissed the UAC prompt? The hotspot, firewall rules and relay need elevation |
| A screen freeze followed by "AMD software detected a driver timeout" | See below |

That freeze is a live-kernel TDR (`LKD_0x141_Tdr:…amdkmdag.sys`) — the display driver, not an app crash. Aelivrya draws on DirectX 12 (wgpu) instead of AMD's OpenGL path for this reason. If it repeats:

1. Check the Windows event log for `LKD_0x141_Tdr`; the timestamps show whether the driver was already resetting before the app ran.
2. Close MSI Afterburner / RivaTuner OSD (`RTSSHooks64.dll` is injected into renderers and is a known TDR trigger) and any GPU overclock/undervolt profile.
3. Reinstall the GPU driver cleanly (DDU) and check temperatures/PSU.
4. If DirectX 12 cannot start, try `--glow` (or `AELIVRYA_RENDERER=glow`) for the OpenGL fallback.

The app logs the active `Renderer:` and any third-party overlay hook modules it sees at startup. Logs live in `logs\aelivrya_<timestamp>.log` beside the exe; the last 20 sessions are kept.

## FAQ

**How do I share my VPN connection over a Windows hotspot?**
Connect the VPN on your PC, open Aelivrya, pick your VPN adapter as **SOURCE** and your Wi-Fi adapter (or **Auto**) as **HOTSPOT**, set a network name and password (8+ characters), then press **Start sharing**. Join the hotspot from the other device — in VPN mode the client needs no extra setup.

**Which VPN clients work with Aelivrya?**
Any VPN client that exposes a Windows network adapter: WireGuard, OpenVPN (TAP/TUN), Xray/sing-box TUN, Tailscale and similar. If your client only offers a local HTTP proxy (for example Clash, v2rayN or Hiddify in system-proxy mode), use **proxy mode** and set the client's HTTP proxy to the `RELAY` address shown in the app.

**Does Aelivrya work on Windows 10 and Windows 11?**
Yes — Windows 10 or 11, 64-bit, with a Wi-Fi adapter that supports Windows Mobile Hotspot. You need administrator rights, and a VPN adapter or local proxy to share.

**Is it free?**
Yes. Aelivrya is free, open source and MIT-licensed. No accounts, no telemetry, no upsell. If it saves you time, a ⭐ on GitHub helps other people find it.

**Why does it need administrator rights?**
Starting the Mobile Hotspot, adding the `Aelivrya Block`/`Aelivrya Proxy Relay` firewall rules and binding the relay all require an elevated token. The exe embeds a `requireAdministrator` manifest, so Windows asks up front.

**My phone is connected to the hotspot but has no internet — what should I check?**
In VPN mode, confirm the VPN adapter is up and reports a live connection profile, then check the log strip. In proxy mode, make sure the client's HTTP proxy is set to the `RELAY` address shown in the app and that the upstream proxy in the **SOURCE** field is reachable on this PC.

**Does it work with a proxy-only VPN that has no TUN adapter?**
Yes — that is what **proxy mode** is for: the built-in relay forwards HTTP and `CONNECT` traffic to your upstream proxy, so it still leaves through the tunnel.

## Privacy

No telemetry, no analytics, no accounts. The only outbound request the app itself makes is `GET /releases/latest` on `api.github.com` for the update check; everything else is the traffic you choose to share or relay. `config.json` and logs stay on your PC.

## Credits & licence

- **Aelivrya** — MIT © 2026 [Amir Fayyaz (amirmff)](https://github.com/amirmff). See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md) for provenance and attribution.
- The original **Aelivrya 1.x** (Python/Tk) is preserved at tag [`v1.0.1`](https://github.com/amirmff/Aelivrya/tree/v1.0.1); 2.0 is a native Rust rewrite of the same product.
- The original shares DNA with [Unteonm/VPNShare](https://github.com/Unteonm/VPNShare), which carries no licence.
- Built with [Rust](https://www.rust-lang.org/), [egui / eframe](https://github.com/emilk/egui), [wgpu](https://wgpu.rs/) and the [`windows`](https://github.com/microsoft/windows-rs) crate.

If Aelivrya saves you time, a ⭐ helps others find it. Issues and pull requests are welcome.
