//! Native Windows networking: adapter enumeration, client discovery, elevation.
//!
//! Adapters are identified by interface **GUID**, never by display name: names are localised,
//! can collide, and change when a driver is reinstalled.

use std::ffi::c_void;

use windows::core::PWSTR;
use windows::Win32::Foundation::ERROR_BUFFER_OVERFLOW;
use windows::Win32::NetworkManagement::IpHelper::{
    GetAdaptersAddresses, GetIpNetTable, GAA_FLAG_SKIP_ANYCAST, GAA_FLAG_SKIP_DNS_SERVER,
    GAA_FLAG_SKIP_MULTICAST, IP_ADAPTER_ADDRESSES_LH, MIB_IPNETTABLE,
};
use windows::Win32::NetworkManagement::Ndis::IfOperStatusUp;
use windows::Win32::Networking::WinSock::{AF_INET, AF_UNSPEC, SOCKADDR_IN};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum AdapterKind {
    Wlan,
    Ethernet,
    Vpn,
    Virtual,
    Other,
}

impl AdapterKind {
    fn from_if_type(if_type: u32) -> Self {
        match if_type {
            6 => Self::Ethernet,
            71 => Self::Wlan,
            23 | 131 => Self::Vpn,
            24 | 53 => Self::Virtual,
            _ => Self::Other,
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Wlan => "wi-fi",
            Self::Ethernet => "ethernet",
            Self::Vpn => "vpn",
            Self::Virtual => "virtual",
            Self::Other => "other",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Adapter {
    /// Interface GUID, hyphens and braces removed, uppercase.
    pub guid: String,
    pub name: String,
    pub description: String,
    pub up: bool,
    pub kind: AdapterKind,
    pub ipv4: Option<String>,
}

impl Adapter {
    pub fn is_wifi(&self) -> bool {
        self.kind == AdapterKind::Wlan
    }

    pub fn display(&self) -> String {
        let dot = if self.up { "\u{25cf}" } else { "\u{25cb}" };
        format!(
            "{dot} {} [{}]",
            self.name,
            if self.up { "Up" } else { "Down" }
        )
    }
}

/// Canonical form so a WinRT `GUID` and a `GetAdaptersAddresses` name compare equal.
pub fn normalise_guid(value: &str) -> String {
    value
        .trim()
        .chars()
        .filter(|c| c.is_ascii_hexdigit())
        .map(|c| c.to_ascii_uppercase())
        .collect()
}

pub fn guid_string(guid: &windows::core::GUID) -> String {
    format!(
        "{:08X}{:04X}{:04X}{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}{:02X}",
        guid.data1,
        guid.data2,
        guid.data3,
        guid.data4[0],
        guid.data4[1],
        guid.data4[2],
        guid.data4[3],
        guid.data4[4],
        guid.data4[5],
        guid.data4[6],
        guid.data4[7]
    )
}

fn wide(ptr: PWSTR) -> String {
    if ptr.is_null() {
        return String::new();
    }
    unsafe { ptr.to_string() }.unwrap_or_default()
}

/// Every adapter with its GUID, state and IPv4 address.
pub fn adapters() -> Vec<Adapter> {
    let flags = GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_SKIP_DNS_SERVER;
    let mut size: u32 = 16 * 1024;
    let mut buffer: Vec<u64>;

    loop {
        buffer = vec![0u64; (size as usize).div_ceil(8)];
        let rc = unsafe {
            GetAdaptersAddresses(
                AF_UNSPEC.0 as u32,
                flags,
                None,
                Some(buffer.as_mut_ptr() as *mut IP_ADAPTER_ADDRESSES_LH),
                &mut size,
            )
        };
        if rc == ERROR_BUFFER_OVERFLOW.0 {
            continue;
        }
        if rc != 0 {
            return Vec::new();
        }
        break;
    }

    let mut out = Vec::new();
    let mut cursor = buffer.as_ptr() as *const IP_ADAPTER_ADDRESSES_LH;

    while !cursor.is_null() {
        let entry = unsafe { &*cursor };
        let mut ipv4 = None;

        let mut unicast = entry.FirstUnicastAddress;
        while !unicast.is_null() {
            let address = unsafe { &*unicast };
            let sockaddr = address.Address.lpSockaddr;
            if !sockaddr.is_null() {
                let family = unsafe { (*sockaddr).sa_family };
                if family == AF_INET {
                    let v4 = unsafe { &*(sockaddr as *const SOCKADDR_IN) };
                    let raw = unsafe { v4.sin_addr.S_un.S_addr };
                    ipv4 = Some(std::net::Ipv4Addr::from(raw.to_ne_bytes()).to_string());
                    break;
                }
            }
            unicast = address.Next;
        }

        out.push(Adapter {
            guid: normalise_guid(&unsafe { entry.AdapterName.to_string() }.unwrap_or_default()),
            name: wide(entry.FriendlyName),
            description: wide(entry.Description),
            up: entry.OperStatus == IfOperStatusUp,
            kind: AdapterKind::from_if_type(entry.IfType),
            ipv4,
        });

        cursor = entry.Next;
    }

    out.sort_by(|a, b| a.name.to_lowercase().cmp(&b.name.to_lowercase()));
    out
}

/// Find an adapter by its canonical GUID.
pub fn find(guid: &str) -> Option<Adapter> {
    let wanted = normalise_guid(guid);
    adapters().into_iter().find(|a| a.guid == wanted)
}

/// The adapter holding the hotspot gateway address, once tethering is up.
pub fn hotspot_adapter() -> Option<Adapter> {
    adapters()
        .into_iter()
        .find(|a| a.ipv4.as_deref() == Some("192.168.137.1"))
}

#[derive(Clone, Debug)]
pub struct Client {
    pub ip: String,
    pub mac: String,
}

#[derive(Clone, Debug, Default)]
pub struct IfStats {
    pub guid: String,
    pub in_bytes: u64,
    pub out_bytes: u64,
}

/// Per-interface byte counters (`GetIfTable2`). Windows exposes totals per interface only —
/// there is no per-client counter for hotspot clients.
pub fn interface_stats() -> Vec<IfStats> {
    use windows::Win32::NetworkManagement::IpHelper::{FreeMibTable, GetIfTable2, MIB_IF_TABLE2};

    let mut table: *mut MIB_IF_TABLE2 = std::ptr::null_mut();
    let rc = unsafe { GetIfTable2(&mut table) };
    if rc.0 != 0 || table.is_null() {
        return Vec::new();
    }

    let mut out = Vec::new();
    unsafe {
        let entries = &*table;
        let rows = std::slice::from_raw_parts(entries.Table.as_ptr(), entries.NumEntries as usize);
        for row in rows {
            out.push(IfStats {
                guid: guid_string(&row.InterfaceGuid),
                in_bytes: row.InOctets,
                out_bytes: row.OutOctets,
            });
        }
        FreeMibTable(table as *const _);
    }
    out
}

/// Totals for one interface, by canonical GUID.
pub fn stats_for(guid: &str) -> Option<IfStats> {
    let wanted = normalise_guid(guid);
    interface_stats().into_iter().find(|s| s.guid == wanted)
}

/// A row is a real client only if it is a unicast address that is neither the gateway nor a
/// broadcast/multicast entry — ARP tables contain all of those, and showing them as "devices"
/// is wrong.
pub fn is_valid_client(ip: &str, mac: &str, gateway: &str) -> bool {
    if ip.is_empty() || ip == "0.0.0.0" {
        return false;
    }
    if ip == gateway {
        return false;
    }
    if ip.ends_with(".255") || ip.ends_with(".0") {
        return false;
    }
    if mac == "00:00:00:00:00:00" || mac == "FF:FF:FF:FF:FF:FF" {
        return false;
    }
    // The low bit of the first octet marks multicast/broadcast.
    let first = u8::from_str_radix(mac.get(0..2).unwrap_or("00"), 16).unwrap_or(0);
    first & 0x01 == 0
}

/// Neighbours on the hotspot subnet — Windows has no client-list API above ARP.
pub fn clients(subnet_prefix: &str) -> Vec<Client> {
    let mut size: u32 = 0;
    unsafe {
        GetIpNetTable(None, &mut size, false);
    }
    if size == 0 {
        return Vec::new();
    }

    let mut buffer = vec![0u64; (size as usize).div_ceil(8) + 8];
    let rc = unsafe {
        GetIpNetTable(
            Some(buffer.as_mut_ptr() as *mut MIB_IPNETTABLE),
            &mut size,
            false,
        )
    };
    if rc != 0 {
        return Vec::new();
    }

    let table = unsafe { &*(buffer.as_ptr() as *const MIB_IPNETTABLE) };
    let rows =
        unsafe { std::slice::from_raw_parts(table.table.as_ptr(), table.dwNumEntries as usize) };

    let mut out = Vec::new();
    for row in rows {
        let ip = std::net::Ipv4Addr::from(row.dwAddr.to_ne_bytes()).to_string();
        if ip == "0.0.0.0" || !ip.starts_with(subnet_prefix) {
            continue;
        }
        let len = (row.dwPhysAddrLen as usize).min(8);
        if len < 6 {
            continue;
        }
        let mac = row.bPhysAddr[..len]
            .iter()
            .map(|b| format!("{b:02X}"))
            .collect::<Vec<_>>()
            .join(":");
        let gateway = format!("{subnet_prefix}1");
        if !is_valid_client(&ip, &mac, &gateway) {
            continue;
        }
        out.push(Client { ip, mac });
    }

    out.sort_by_key(|c| {
        c.ip.split('.')
            .filter_map(|p| p.parse::<u32>().ok())
            .collect::<Vec<_>>()
    });
    out
}

/// True when the process token is elevated — firewall and ICS need it.
pub fn is_elevated() -> bool {
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::Security::{
        GetTokenInformation, TokenElevation, TOKEN_ELEVATION, TOKEN_QUERY,
    };
    use windows::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};

    unsafe {
        let mut token = HANDLE::default();
        if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token).is_err() {
            return false;
        }
        let mut elevation = TOKEN_ELEVATION::default();
        let mut returned = 0u32;
        let ok = GetTokenInformation(
            token,
            TokenElevation,
            Some(&mut elevation as *mut _ as *mut c_void),
            std::mem::size_of::<TOKEN_ELEVATION>() as u32,
            &mut returned,
        )
        .is_ok();
        let _ = windows::Win32::Foundation::CloseHandle(token);
        ok && elevation.TokenIsElevated != 0
    }
}
#[cfg(test)]
mod tests {
    use super::is_valid_client;

    const GW: &str = "192.168.137.1";

    #[test]
    fn rejects_gateway_broadcast_and_multicast() {
        assert!(!is_valid_client("192.168.137.255", "FF:FF:FF:FF:FF:FF", GW));
        assert!(!is_valid_client("192.168.137.1", "AA:BB:CC:DD:EE:FF", GW));
        assert!(!is_valid_client("192.168.137.0", "AA:BB:CC:DD:EE:FF", GW));
        assert!(!is_valid_client("192.168.137.7", "01:00:5E:00:00:FB", GW));
        assert!(!is_valid_client("224.0.0.22", "01:00:5E:00:00:16", GW));
        assert!(!is_valid_client("192.168.137.9", "33:33:00:00:00:01", GW));
    }

    #[test]
    fn accepts_a_real_client() {
        assert!(is_valid_client("192.168.137.42", "3C:5A:B4:11:22:33", GW));
        assert!(is_valid_client("192.168.137.100", "AA:BB:CC:DD:EE:FF", GW));
    }
}