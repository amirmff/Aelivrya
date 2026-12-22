# NOTICE — provenance and attribution

## Origin

**Aelivrya** is based on **[Unteonm/VPNShare](https://github.com/Unteonm/VPNShare)**, originally
written by [Unteonm](https://github.com/Unteonm). The Windows ICS / Mobile Hotspot plumbing,
the WinRT tethering control and the proxy relay design all come from that project.

Credit is kept in the source, the README and the application itself.

## What this project adds

- Bug fixes: the proxy-mode relay crash, hotspot SSID reporting, hotspot config verification,
  and "Stop sharing" leaving the hotspot running (see [CHANGELOG.md](CHANGELOG.md))
- Rebranding as Aelivrya, including the UI wordmark, footer credit and assets
- Build tooling: the GitHub Actions workflow and release automation (1.x `build.ps1` + PyInstaller,
  2.x Cargo + native resources)
- Documentation
- **Aelivrya 2.0** — a ground-up native rewrite in Rust + egui: direct WinRT tethering and Win32
  firewall/adapter calls, a DirectX 12 renderer, a native self-updater and a single self-contained
  executable. The Python/Tk 1.x sources remain available at tag `v1.0.1`.

## Licence status — please read

The upstream project **contains no licence file**. Under default copyright rules that means the
original code is "all rights reserved" by its author; the absence of a licence is not permission
to relicense it.

The [MIT licence](LICENSE) in this repository is asserted by the maintainer of this project over
**the work added here**. It does not — and cannot — transfer ownership of the upstream portions.
If you redistribute Aelivrya, keep both credits:

- Original author: **Unteonm** — https://github.com/Unteonm/VPNShare
- Maintainer: **@amirmff** — https://github.com/amirmff

If the upstream author asks for the code to be taken down or relicensed, that request takes
precedence over the licence above.

## No warranty

This software changes Windows networking configuration (ICS, Mobile Hotspot, firewall rules) and
runs with administrator rights. It is provided as-is, without warranty of any kind. Use it on
machines you control.
