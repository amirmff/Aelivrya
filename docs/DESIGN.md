# Aelivrya — design

> Share **one** VPN connection with **every** device on a hotspot.

This document is the architecture the app is built from. Code follows it; when the code and this
document disagree, one of them is a bug.

---

## 1. The mental model

Two independent choices, then Start:

```
        SOURCE                                   SINK
  ┌──────────────────┐                  ┌───────────────────────┐
  │ VPN adapter      │                  │ Hotspot adapter       │
  │  or              │  ──────────────▶ │  (the radio that      │
  │ Proxy host:port  │                  │   broadcasts the AP)  │
  └──────────────────┘                  └───────────────────────┘
            │                                      │
            ▼                                      ▼
     where traffic leaves                  where clients attach
```

- **Source** answers *"whose internet do clients get?"*
- **Sink** answers *"which radio do they join?"*
- Everything else — SSID, password, band, device rules — hangs off the sink.

The old build conflated these: the VPN adapter was a name hint that fell back to the internet
profile, and the hotspot adapter was whatever Windows picked. That is the logic being replaced.

---

## 2. Data model

```rust
enum Source {
    Vpn   { adapter_guid: String },      // must resolve to a live ConnectionProfile
    Proxy { host: String, port: u16 },   // local HTTP/SOCKS? proxy on this PC
}

struct Hotspot {
    adapter_guid: Option<String>,        // None = let Windows choose, then report what it chose
    ssid: String,
    password: String,
    band: Band,                          // Any | TwoPointFour | Five
}

struct Config {
    source: Source,
    hotspot: Hotspot,
    relay_port: u16,                     // proxy mode only
    policy: DevicePolicy,                // limit, whitelist, bans
}
```

Adapter identity is the **interface GUID**, never the display name: names are localised, can
contain duplicates, and change when drivers reinstall. The UI shows names, the config stores GUIDs.

---

## 3. Resolution (the part that was wrong)

### 3.1 Source resolution

| Mode | Rule |
|---|---|
| **VPN** | Find the `ConnectionProfile` whose `NetworkAdapter().NetworkAdapterId()` equals the selected GUID. **If none exists, fail with `NoProfileForAdapter`** — never silently fall back to the internet profile. |
| **Proxy** | No profile needed. Clients are told to set an HTTP proxy to `192.168.137.1:<relay_port>`; the relay **forwards to the upstream proxy** `host:port` (the VPN client's local proxy), so traffic still leaves through the tunnel. The hotspot itself shares the physical uplink profile. |

### 3.2 Sink resolution

WinRT only exposes a `NetworkAdapter` through a `ConnectionProfile`, so:

1. If the user picked a hotspot adapter **and** a profile exists on it → use
   `CreateFromConnectionProfileWithTargetAdapter(profile, target)`.
2. If the user picked one but no profile exists → start with `CreateFromConnectionProfile`, then
   **verify by observation**: the AP interface is the adapter holding `192.168.137.1`. If that is
   not the requested adapter, the hotspot is **stopped** and Start fails with
   `HotspotAdapterMismatch`, the two adapter names and suggestions. A chosen sink is a promise,
   not a hint.
3. Auto → start and record whichever adapter receives the gateway address; nothing to compare.

This is a documented limitation of the platform, reported honestly rather than hidden.

---

## 4. Start / stop sequences

### Start

```
1. Guard: already busy? return.
2. Validate source adapter (up, has profile) → ResolveError otherwise.
3. Validate hotspot adapter (present, Wi-Fi capable) → ResolveError otherwise.
4. Proxy mode only: bind relay on 0.0.0.0:<relay_port>, forwarding to proxy host:port → RelayBindFailed
5. Proxy mode only: add firewall allow rule for <subnet>:<port> (needs admin; warn if refused)
6. Configure access point (SSID/password/band); read the config back.
7. StartTetheringAsync → status must be Success; read state back.
8. Observe the AP interface (192.168.137.1) → record the actual hotspot adapter.
9. State = Running { clients, relay }. Log every step with timing.
```

### Stop

```
1. StopTetheringAsync → verify TetheringOperationalState is Off (retry once).
2. Proxy mode: stop relay, close its sockets.
3. Remove firewall rules the app owns (block list + relay allow).
4. State = Stopped. Log what was actually torn down.
```

Every step is read-back verified; the app never reports success from "the call returned".

---

## 5. State machine

```
Stopped ──Start──▶ Starting ──ok──▶ Running
   ▲                  │               │
   │               error              │
   │                  ▼               │
   └── Stop ◀── Stopping ◀──── Stop ──┘
                      ▲
                      └── Error (message, recovery hint)
```

`Starting`/`Stopping` are the only states that block input. `Error` always carries a cause and a
suggestion; it is never a bare "failed".

---

## 6. Failure taxonomy

| Code | When | UI |
|---|---|---|
| `NoProfileForAdapter` | VPN adapter has no connection profile | "That adapter isn't connected — start the VPN first." |
| `AdapterDown` | Selected adapter reports down | "Adapter is down." |
| `NotWifiCapable` | Hotspot adapter is not 802.11 | "Only Wi-Fi adapters can host the hotspot." |
| `ConfigureRejected` | SSID/password refused | Shows the name Windows actually applied. |
| `StartRejected(status)` | Tethering refused | Raw status + hint (driver, radio off). |
| `RelayBindFailed(port)` | Port taken | "Port N is in use — pick another." |
| `NotElevated` | Firewall/ICS requested without admin | Feature degrades, says why. |

---

## 7. Devices and access

A hotspot you pay for is not a public one. Devices are first-class in the model, not an afterthought
bolted to the UI.

### 7.1 Policy

```rust
struct DevicePolicy {
    limit: u32,              // 0 = unlimited
    whitelist_only: bool,    // only listed MACs may stay
    whitelist: Vec<Mac>,     // normalised AA:BB:CC:DD:EE:FF
    banned: Vec<Mac>,        // persisted
    kicked: Vec<Mac>,        // in-memory, cleared when the device leaves
}
```

`decide(policy, clients)` is pure and unit-tested; it returns the clients to block **and why**:

| Order | Rule | Result |
|---|---|---|
| 1 | MAC is banned | block `banned` — a ban always wins |
| 2 | MAC is kicked | block `kicked` — until the device leaves |
| 3 | whitelist mode and MAC not listed | block `not allowed` |
| 4 | limit reached by already-allowed clients | block `over the limit` |
| — | otherwise | allowed, and consumes a slot |

A blocked client never consumes a slot, so a ban cannot push a legitimate device out.

### 7.2 Actions

| Action | What it does | Persisted |
|---|---|---|
| **Kick** | Blocks the device until it leaves; forgotten once it is gone | no |
| **Ban** | Adds the MAC to `banned`, blocks now and after every rejoin | yes |
| **Allow** | Clears the MAC from `kicked` and `banned` | yes |
| **Limit** | Max allowed devices (0 = unlimited) | yes |
| **Allow only listed MACs** | Whitelist mode | yes |
| **MAC lists** | Edit `whitelist` / `banned` directly | yes |
| **Clear blocks** | Removes every firewall rule the app owns | — |

### 7.3 Enforcement

Windows Firewall has no MAC filter, so a decision is applied to the device's **current IP** as an
inbound block rule named `Aelivrya Block <ip>`, and re-evaluated every 3 s while sharing. A banned
MAC that gets a new DHCP lease is therefore blocked again by its new address.

**Known limitation, stated plainly:** Windows Firewall filters the host's own traffic. Packets the
host *forwards* between hotspot clients and the uplink are not filtered by these rules. A hard
per-client block needs a WFP filter at the forwarding layer; this is recorded as future work, not
hidden as working.

### 7.4 Where it lives in the UI

The main window shows a **DEVICES** telemetry line (`N connected · M blocked`). The **Devices**
button in the log strip opens the panel with the per-device list and every action above, plus a
MAC-lists editor. Device counts are also available in `--diagnose`.

### 7.5 Traffic

Windows exposes byte counters **per interface** (`GetIfTable2`: `InOctets` / `OutOctets`), not per
client. The app therefore reports:

| Figure | Source | Honest? |
|---|---|---|
| Total downloaded / uploaded | hotspot interface counters | yes |
| Current rate (B/s) | sampled deltas, 0.25 s minimum window | yes |
| 90-second sparkline | in-memory history | yes |
| **Per-device traffic** | not available from the OS | **not shown**, and the UI says why |

Per-client accounting would need a WFP callout or packet capture; inventing numbers is not an
option.

### 7.6 ICS status

Enabling ICS through `HNetCfg` is **not implemented**, deliberately. The object graph was mapped
(`EnumEveryConnection` → automation collection → `_NewEnum` → `IEnumVARIANT` → raw
`INetConnection`), and `INetConnection::GetProperties` was called at the correct vtable slot, but
the connection objects fault on every architecture tried: `RPC_E_WRONG_THREAD` from a shared STA,
`E_NOINTERFACE` from an MTA, `0xC0000005` from a dedicated STA with a message pump, and the same
`0xC0000005` from a separate worker process.

Sharing does not depend on it: the WinRT tethering manager is the sharing path and is verified.
Reopening ICS needs a native C/C++ helper built against the SDK headers, or a different API.

## 8. UI contract

```
┌ rail ┬────────────────────────────────────────────────────────────────────────┐
│ VPN  │  Aelivrya                        ● Ready                              │
│PROXY │  VPN Share · your tunnel…          Pick a source and a hotspot adapter │
│      │                                 SOURCE · HOTSPOT · RELAY · DEVICES       │
│ (◉)  │  [dial]                         [ Start sharing ]                     │
│      │                                                                        │
│      │  SOURCE                HOTSPOT                 NETWORK NAME            │
│      │  [HOST] [PORT]         [Adapter ▾]             [SSID]                  │
│      │                        BAND                    PASSWORD                │
│      │                        [2.4 GHz ▾]            [••••••••••] (eye)       │
│      │                                                                        │
└──────┴─ LOG ▸ [preview…]                          Save  Devices  Diagnostics  Traffic ─┘
```

- Mode switches what the SOURCE column shows; the HOTSPOT column never moves.
- Form reads left to right as SOURCE (where traffic leaves) -> HOTSPOT (radio adapter, then BAND) ->
  NETWORK NAME then PASSWORD. Every field fills a fixed 29 px slot, so captions and box edges align
  across columns; the notes sit on a shared last row.
- Text fields show a focus ring; the eye toggle, mode buttons, Start and the log-strip buttons are
  real egui responses with hover feedback.
- The PASSWORD box has an eye toggle at its right edge: a slashed eye while the value is masked, an
  open eye with a pupil while it is shown (default: masked). It sits in the same 29 px slot.
- Rail mode buttons are centred under the mark so the active indicator bar sits on the rail's left
  edge; the log strip (preview, Save, Open folder) is vertically centred between its hairline and
  the window edge.
- **Devices**, **Traffic**, **Diagnostics** and the update dialog declare a minimum content size, so
  they keep their intended shape in empty/idle states instead of collapsing to their text; the
  Devices controls stay on one row and Diagnostics truncates adapter names to its column.
- Telemetry shows the **actual** hotspot adapter and, in proxy mode, the relay address clients must use
  (`RELAY 192.168.137.1:<port>`).
- A **Diagnostics** panel exposes the environment (adapters with GUIDs, profiles, tethering state,
  ICS capability, elevation) and the log, with copy.

---

## 9. Debugging

- **`--diagnose`** prints the full environment: adapters (GUID, kind, up, IPv4), WinRT profiles and
  their adapter IDs, tethering state, ICS capability, relay bind check, elevation.
- Every log line carries a timestamp and a level; steps log their raw API result and duration.
- `logs\aelivrya_<timestamp>.log` keeps the last 20 sessions.

---

## 10. Module map

```
core/
  net.rs        adapters (GUID, kind, up, IPv4), clients, elevation
  tethering.rs  profile/Adapter resolution, configure, start, stop, observation
  relay.rs      HTTP/CONNECT relay for proxy mode
  access.rs     device policy → firewall rules
  config.rs     persisted model (GUIDs, never names)
  logging.rs    ring buffer + session file
  update.rs     GitHub check, SHA-256, self-replace
ui.rs           chrome, rail, dial, source/sink form, telemetry, diagnostics
app.rs          state machine, actions, wiring
```

---

## 11. Renderer

The window is drawn with **wgpu on DirectX 12** (`eframe` feature `wgpu` + our own `wgpu` dependency
enabling the `dx12` backend, which eframe/egui-wgpu leave off). OpenGL (`glow`) is still compiled
in and can be forced with `--glow` / `AELIVRYA_RENDERER=glow`; if wgpu fails to start the app
retries with glow automatically. The startup log records the active renderer, and once the
swapchain exists the app reports third-party hook modules (`RTSSHooks64.dll`, Steam overlay, …)
because those are a known trigger for display-driver timeouts on otherwise unstable drivers.

Why: the first elevated run of 0.5.0 coincided with AMD `amdkmdag.sys` TDRs (`LKD_0x141_Tdr`),
while the Windows event log also shows the same TDRs before that launch and on earlier days —
the driver on that machine was already unstable. DirectX 12 is the native path on Windows and
removes OpenGL from the equation.

## 12. Non-goals

- Not a VPN client; it shares one that already runs.
- No tunnelling of its own, no traffic inspection, no analytics.
- No silent fallbacks: if the selected source cannot be resolved, the app stops and says why.
