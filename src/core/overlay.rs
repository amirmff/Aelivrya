//! Detection of third-party graphics hooks loaded into this process.
//!
//! Overlay/OSD injectors (RivaTuner Statistics Server as used by MSI Afterburner, the Steam
//! overlay, …) hook the rendering path. On a marginal display driver they are a common trigger
//! for TDRs ("AMD software detected a driver timeout"), and in an elevated process they may be
//! only partially initialised. The app cannot disable them, but it can say they are there.

use windows::Win32::Foundation::HMODULE;
use windows::Win32::System::ProcessStatus::{K32EnumProcessModules, K32GetModuleBaseNameW};
use windows::Win32::System::Threading::GetCurrentProcess;

const HOOK_HINTS: [&str; 8] = [
    "rtss",
    "afterburner",
    "gameoverlayrenderer",
    "discord",
    "overlay",
    "obs",
    "nahimic",
    "msi",
];

/// Base names of the loaded modules that look like graphics hooks or overlays.
pub fn loaded() -> Vec<String> {
    let mut names = Vec::new();
    let mut modules = [HMODULE::default(); 1024];
    let mut needed = 0u32;
    unsafe {
        let process = GetCurrentProcess();
        let ok = K32EnumProcessModules(
            process,
            modules.as_mut_ptr(),
            std::mem::size_of_val(&modules) as u32,
            &mut needed,
        );
        if !ok.as_bool() {
            return names;
        }
        let count = (needed as usize / std::mem::size_of::<HMODULE>()).min(modules.len());
        for module in &modules[..count] {
            let mut buffer = [0u16; 260];
            let len = K32GetModuleBaseNameW(process, Some(*module), &mut buffer) as usize;
            if len == 0 {
                continue;
            }
            let name = String::from_utf16_lossy(&buffer[..len]);
            let lower = name.to_ascii_lowercase();
            if HOOK_HINTS.iter().any(|hint| lower.contains(hint)) {
                names.push(name);
            }
        }
    }
    names
}
