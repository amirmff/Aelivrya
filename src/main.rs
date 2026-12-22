//! Aelivrya — share one VPN connection with every device on the hotspot.
//!
//! Native Windows build: Rust + egui. No Python, no Tk, no PowerShell in the render path.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod app;
mod core;
mod theme;
mod ui;

fn main() -> eframe::Result {
    let args: Vec<String> = std::env::args().collect();
    if args.len() > 1 {
        attach_console();
    }
    if args.iter().any(|arg| arg == "--probe") {
        probe();
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--diagnose") {
        diagnose();
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--stop") {
        match crate::core::tethering::stop() {
            Ok(()) => println!("hotspot stopped"),
            Err(message) => println!("stop failed: {message}"),
        }
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--ics-connections") {
        // Deliberately reported rather than attempted: EnumEveryConnection yields an
        // IEnumNetConnection, and walking it needs typed vtables (see core/ics.rs).
        let caps = crate::core::ics::capabilities();
        println!(
            "available={} sharing_installed={} ({})",
            caps.available, caps.sharing_installed, caps.detail
        );
        println!("connection enumeration is not implemented (needs typed INetSharingManager)");
        return Ok(());
    }

    if args.iter().any(|arg| arg == "--fw-apply") {
        let blocked = vec![crate::core::access::Blocked {
            ip: "192.168.137.77".into(),
            mac: "AA:BB:CC:DD:EE:77".into(),
            reason: "self-test".into(),
        }];
        match crate::core::access::apply(&blocked, &[]) {
            Ok(()) => println!("firewall apply: ok (rule Aelivrya Block 192.168.137.77)"),
            Err(message) => println!("firewall apply failed: {message}"),
        }
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--fw-clear") {
        match crate::core::access::clear(&["192.168.137.77".to_string()]) {
            Ok(()) => println!("firewall clear: ok"),
            Err(message) => println!("firewall clear failed: {message}"),
        }
        return Ok(());
    }
    if let Some(index) = args.iter().position(|arg| arg == "--relay-rule") {
        let port: u16 = args
            .get(index + 1)
            .and_then(|value| value.parse().ok())
            .unwrap_or(8888);
        match crate::core::access::allow_relay(port) {
            Ok(()) => println!("relay allow rule for {port}: ok"),
            Err(message) => println!("relay allow rule for {port} failed: {message}"),
        }
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--relay") {
        // Headless relay for debugging proxy mode: same config, same upstream forwarding, no UI.
        let cfg = crate::core::config::Config::load();
        match crate::core::relay::Relay::start(cfg.relay_port, &cfg.proxy_host, cfg.proxy_port) {
            Ok(relay) => {
                println!(
                    "relay listening on 0.0.0.0:{} -> upstream {} (clients: 192.168.137.1:{})",
                    relay.port(),
                    relay.upstream(),
                    relay.port()
                );
                loop {
                    std::thread::sleep(std::time::Duration::from_secs(3600));
                }
            }
            Err(message) => println!("relay failed: {message}"),
        }
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--start") {
        start_from_config();
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--check-update") {
        check_update();
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--download-update") {
        download_update();
        return Ok(());
    }
    if args.iter().any(|arg| arg == "--install-test") {
        install_test();
        return Ok(());
    }

    let forced_glow = args.iter().any(|arg| arg == "--glow")
        || std::env::var("AELIVRYA_RENDERER")
            .map(|value| value.eq_ignore_ascii_case("glow"))
            .unwrap_or(false);

    if forced_glow {
        return run_app(eframe::Renderer::Glow);
    }

    // DirectX 12 is the native path on Windows. The previous default (OpenGL via glow) goes
    // through AMD's OpenGL driver, which is the least robust one on RDNA cards and has been
    // implicated in display-driver timeouts. If DX12 cannot start at all, fall back to OpenGL.
    match run_app(eframe::Renderer::Wgpu) {
        Ok(()) => Ok(()),
        Err(error) => {
            eprintln!("Aelivrya: wgpu/DX12 could not start ({error}); retrying with OpenGL");
            run_app(eframe::Renderer::Glow)
        }
    }
}

/// Build the window with the chosen renderer. wgpu is pinned to the DX12 backend on Windows;
/// pass `--glow` (or set AELIVRYA_RENDERER=glow) to use OpenGL instead.
fn run_app(renderer: eframe::Renderer) -> eframe::Result {
    let name = match renderer {
        eframe::Renderer::Wgpu => "wgpu (DirectX 12)",
        eframe::Renderer::Glow => "glow (OpenGL)",
    };

    let mut options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_title("Aelivrya")
            .with_inner_size([1060.0, 744.0])
            .with_min_inner_size([960.0, 690.0])
            .with_decorations(false),
        renderer,
        ..Default::default()
    };

    if matches!(renderer, eframe::Renderer::Wgpu) {
        options.wgpu_options = eframe::egui_wgpu::WgpuConfiguration {
            supported_backends: eframe::wgpu::Backends::DX12,
            ..Default::default()
        };
    }

    eframe::run_native(
        "Aelivrya",
        options,
        Box::new(move |cc| Ok(Box::new(app::App::new(cc, name)))),
    )
}

/// The release build is a GUI-subsystem executable, so a CLI invocation has no console of
/// its own. Attach to the parent's so `--diagnose` / `--probe` can actually print.
fn attach_console() {
    use windows::Win32::System::Console::{AttachConsole, ATTACH_PARENT_PROCESS};
    unsafe {
        let _ = AttachConsole(ATTACH_PARENT_PROCESS);
    }
}

/// `--start`: run the same resolution and start path the UI uses, from `config.json`.
fn start_from_config() {
    use std::time::Instant;

    let cfg = crate::core::config::Config::load();
    println!("source mode: {:?}", cfg.source_mode());
    println!("source guid: {:?}", cfg.source_adapter_guid);
    println!("hotspot guid: {:?}", cfg.hotspot_adapter_guid);

    let hot = if cfg.hotspot_adapter_guid.is_empty() {
        None
    } else {
        Some(cfg.hotspot_adapter_guid.as_str())
    };
    let started = Instant::now();
    let result = if cfg.source_mode() == crate::core::config::SourceMode::Proxy {
        crate::core::tethering::start(
            None,
            hot,
            &cfg.hotspot_ssid,
            &cfg.hotspot_password,
            &cfg.hotspot_band,
        )
    } else {
        crate::core::tethering::start(
            Some(cfg.source_adapter_guid.as_str()),
            hot,
            &cfg.hotspot_ssid,
            &cfg.hotspot_password,
            &cfg.hotspot_band,
        )
    };

    match result {
        Ok(outcome) => {
            println!("started in {} ms", started.elapsed().as_millis());
            println!("ssid: {}", outcome.ssid);
            println!(
                "hotspot adapter: '{}' (requested '{}', match: {})",
                outcome.actual_adapter,
                if outcome.requested_adapter.is_empty() {
                    "Auto"
                } else {
                    &outcome.requested_adapter
                },
                outcome.matches_request
            );
        }
        Err(message) => println!("start failed: {message}"),
    }
}

/// `--probe`: the short version — adapters, hotspot state, clients, capabilities.
fn probe() {
    use std::time::Instant;

    println!("Aelivrya {} (probe)", env!("CARGO_PKG_VERSION"));

    let t = Instant::now();
    let elevated = crate::core::net::is_elevated();
    println!("elevated: {elevated}  ({} ms)", t.elapsed().as_millis());

    let t = Instant::now();
    let adapters = crate::core::net::adapters();
    println!("adapters: {}  ({} ms)", adapters.len(), t.elapsed().as_millis());
    for adapter in adapters.iter().take(10) {
        println!(
            "   {:<9} {:<26} {:<15} {}",
            adapter.kind.label(),
            adapter.name,
            adapter.ipv4.clone().unwrap_or_else(|| "-".into()),
            if adapter.up { "up" } else { "down" }
        );
    }

    let t = Instant::now();
    let on = crate::core::tethering::is_on();
    println!("hotspot on: {on}  ({} ms)", t.elapsed().as_millis());
    println!("tethering clients: {}", crate::core::tethering::client_count());

    let caps = crate::core::ics::capabilities();
    println!(
        "HNetCfg: available={} sharing_installed={} ({})",
        caps.available, caps.sharing_installed, caps.detail
    );
}

/// `--diagnose`: everything the resolution logic looks at, so a failure can be explained.
fn diagnose() {
    use std::time::Instant;

    println!("Aelivrya {} — diagnostics", env!("CARGO_PKG_VERSION"));
    println!("elevated: {}", crate::core::net::is_elevated());
    let hooks = crate::core::overlay::loaded();
    if hooks.is_empty() {
        println!("graphics overlay hooks: none detected");
    } else {
        println!(
            "graphics overlay hooks: {} (known display-driver-timeout trigger; close them when diagnosing)",
            hooks.join(", ")
        );
    }
    println!("renderer: wgpu (DirectX 12) by default; --glow forces OpenGL");

    println!("\nadapters (guid · kind · state · ipv4 · name - description):");
    for adapter in crate::core::net::adapters() {
        println!(
            "  {:<28} {:<9} {:<5} {:<15} {} - {}",
            adapter.guid,
            adapter.kind.label(),
            if adapter.up { "up" } else { "down" },
            adapter.ipv4.clone().unwrap_or_else(|| "-".into()),
            adapter.name,
            adapter.description
        );
    }

    println!("\nWinRT connection profiles (name · adapter guid):");
    let profiles = crate::core::tethering::profile_report();
    if profiles.is_empty() {
        println!("  (none)");
    }
    for (name, guid) in profiles {
        println!("  {:<28} {}", guid, name);
    }

    println!("\ntethering:");
    println!("  on: {}", crate::core::tethering::is_on());
    println!("  clients: {}", crate::core::tethering::client_count());
    if let Some(hotspot) = crate::core::net::hotspot_adapter() {
        println!("  gateway adapter: {} ({})", hotspot.name, hotspot.guid);
    }

    println!("\nICS:");
    let caps = crate::core::ics::capabilities();
    println!(
        "  available={} sharing_installed={} {}",
        caps.available, caps.sharing_installed, caps.detail
    );

    println!("\nrelay bind test:");
    let started = Instant::now();
    match crate::core::relay::Relay::start(0, "127.0.0.1", 0) {
        Ok(relay) => println!(
            "  ok on ephemeral port {} ({} ms)",
            relay.port(),
            started.elapsed().as_millis()
        ),
        Err(message) => println!("  failed: {message}"),
    }
}

/// `--check-update`: ask GitHub for the latest release and print what was parsed.
fn check_update() {
    use std::time::Instant;

    let started = Instant::now();
    match crate::core::update::check_result("0.0.0") {
        Ok(Some(release)) => {
            println!("release: {}", release.version);
            println!("tag:     {}", release.tag);
            println!("asset:   {}", release.asset_url);
            println!("size:    {} bytes", release.size);
            println!("digest:  {}", release.digest);
            println!("notes:   {} chars", release.notes.len());
        }
        Ok(None) => println!("no newer release"),
        Err(message) => println!("update check failed: {message}"),
    }
    println!("elapsed: {} ms", started.elapsed().as_millis());
}

/// `--download-update`: fetch the release asset and verify its published digest.
fn download_update() {
    use std::time::Instant;

    let Some(release) = crate::core::update::check("0.0.0") else {
        println!("no release to download");
        return;
    };

    let started = Instant::now();
    match crate::core::update::download(&release.asset_url) {
        Ok(path) => {
            let size = std::fs::metadata(&path).map(|m| m.len()).unwrap_or(0);
            println!("downloaded: {} ({} bytes)", path.display(), size);
            match crate::core::update::verify(&path, &release.digest) {
                Ok(true) => println!("digest:     OK"),
                Ok(false) => println!("digest:     MISMATCH"),
                Err(message) => println!("digest:     error {message}"),
            }
            println!("elapsed:    {} ms", started.elapsed().as_millis());
        }
        Err(message) => println!("download failed: {message}"),
    }
}

/// `--install-test`: exercise the swap helper against a sandbox file.
fn install_test() {
    let dir = std::env::temp_dir().join("aelivrya-install-test");
    let _ = std::fs::create_dir_all(&dir);
    let new_exe = dir.join("new.bin");
    let target = dir.join("target.bin");
    std::fs::write(&new_exe, b"NEW-BUILD").unwrap();
    std::fs::write(&target, b"OLD-BUILD").unwrap();

    println!(
        "before: {}",
        String::from_utf8_lossy(&std::fs::read(&target).unwrap())
    );
    match crate::core::update::install(&new_exe, &target) {
        Ok(()) => println!("helper spawned; this process now exits so it can swap"),
        Err(message) => println!("install failed: {message}"),
    }
}
