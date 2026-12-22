//! HNetCfg — Internet Connection Sharing readiness probe.
//!
//! ## What was measured (Windows 10, elevated)
//!
//! * `HNetCfg.HNetShare` is late-bound; `SharingInstalled` reads by name and is **`False`
//!   unelevated**, `True` elevated. ICS is present — this is a permission boundary, not a
//!   missing feature.
//! * `EnumEveryConnection` returns an automation **collection** (`VT_DISPATCH`) with `_NewEnum`
//!   (DISPID -4) and `Count`.
//! * `_NewEnum` yields a real **IEnumVARIANT**; `Next()` returns elements that are `VT_UNKNOWN`
//!   `INetConnection`s and do **not** support `IDispatch`.
//! * `INetConnection::GetProperties` — vtable slot 7, confirmed against the SDK's `netcon.h` —
//!   returns `RPC_E_WRONG_THREAD` on a shared STA thread and `E_NOINTERFACE` on an MTA thread.
//! * Running the whole sequence on a **dedicated STA thread with a message pump** removed those
//!   errors but still faulted (`0xC0000005`) inside the enumeration, i.e. the proxies are not
//!   stable under this process's COM usage.
//!
//! ## Consequence
//!
//! Enabling a share is therefore **not implemented**. A wrong attempt here does not fail politely:
//! it either faults or silently mis-shares a machine's networking. This module deliberately stops
//! at reporting capability, and sharing runs through the WinRT tethering manager, which is verified
//! end to end (start, SSID applied, clients counted, clean stop).
//!
//! A separate process with its own apartment was also tried and faults the same way, so this is
//! not an apartment problem: this COM surface is simply not usable from this codebase. Revisiting
//! it means either a native C/C++ helper using the SDK headers directly, or a different sharing
//! API entirely.

use windows::core::{GUID, HSTRING, PCWSTR};
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CLSIDFromProgID, CLSCTX_ALL, COINIT_APARTMENTTHREADED,
    DISPATCH_PROPERTYGET, DISPPARAMS, IDispatch,
};
use windows::Win32::System::Variant::{VariantClear, VariantToBoolean, VARIANT};

pub const PROG_ID: &str = "HNetCfg.HNetShare.1";

fn manager() -> Result<IDispatch, String> {
    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let clsid = CLSIDFromProgID(&HSTRING::from(PROG_ID))
            .map_err(|e| format!("HNetCfg ProgID: {e}"))?;
        let object: IDispatch = CoCreateInstance(&clsid, None, CLSCTX_ALL).map_err(|error| {
            if error.code().0 as u32 == 0x8007_0005 {
                "NotElevated: ICS needs administrator rights".to_string()
            } else {
                format!("HNetCfg is not available: {error}")
            }
        })?;
        Ok(object)
    }
}

fn get_bool(object: &IDispatch, name: &str) -> Result<bool, String> {
    let wide = HSTRING::from(name);
    let names = [PCWSTR(wide.as_ptr())];
    let mut id = 0i32;
    unsafe {
        object
            .GetIDsOfNames(&GUID::zeroed(), names.as_ptr(), 1, 0, &mut id)
            .map_err(|e| format!("{name}: {e}"))?;
    }

    let mut result = VARIANT::default();
    let params = DISPPARAMS::default();
    unsafe {
        object
            .Invoke(
                id,
                &GUID::zeroed(),
                0,
                DISPATCH_PROPERTYGET,
                &params,
                Some(&mut result),
                None,
                None,
            )
            .map_err(|e| format!("{name}: {e}"))?;
        let value = VariantToBoolean(&result).map_err(|e| format!("{name}: {e}"))?;
        let _ = VariantClear(&mut result);
        Ok(value.as_bool())
    }
}

#[derive(Clone, Debug, Default)]
pub struct Capabilities {
    pub available: bool,
    pub sharing_installed: bool,
    pub detail: String,
}

pub fn capabilities() -> Capabilities {
    match manager() {
        Ok(object) => match get_bool(&object, "SharingInstalled") {
            Ok(installed) => Capabilities {
                available: true,
                sharing_installed: installed,
                detail: if installed {
                    "HNetCfg reachable; ICS available".into()
                } else {
                    "HNetCfg reachable; ICS not visible to this process (needs admin)".into()
                },
            },
            Err(message) => Capabilities {
                available: true,
                sharing_installed: false,
                detail: message,
            },
        },
        Err(message) => Capabilities {
            available: false,
            sharing_installed: false,
            detail: message,
        },
    }
}
