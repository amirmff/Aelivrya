//! Embed the icon, version resource and UAC manifest into the executable.

fn main() {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }

    println!("cargo:rerun-if-env-changed=AELIVRYA_NO_MANIFEST");
    println!("cargo:rerun-if-changed=assets/app.ico");
    println!("cargo:rerun-if-changed=assets/app.manifest");

    let mut resource = winres::WindowsResource::new();
    resource.set_icon("assets/app.ico");

    // Debug builds skip the admin manifest so the UI can be driven without a UAC prompt.
    // Release builds always embed it; the CI check fails if it is missing.
    let elevated = std::env::var("AELIVRYA_NO_MANIFEST").is_err();
    if elevated {
        resource.set_manifest_file("assets/app.manifest");
    } else {
        println!("cargo:warning=building without the admin manifest (dev only)");
    }
    resource.set("FileDescription", "Aelivrya - VPN Share");
    resource.set("ProductName", "Aelivrya");
    resource.set("OriginalFilename", "Aelivrya.exe");
    resource.set("LegalCopyright", "MIT - amirmff");

    if let Ok(version) = std::env::var("CARGO_PKG_VERSION") {
        resource.set("FileVersion", &version);
        resource.set("ProductVersion", &version);
    }

    if let Err(error) = resource.compile() {
        // Packaging must not silently lose the admin manifest: that would leave a binary that
        // cannot configure ICS. Fail loudly instead.
        panic!("failed to embed Windows resources: {error}");
    }
}
