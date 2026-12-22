//! Device access control: who may stay on the hotspot.
//!
//! The policy itself is pure and unit-tested; enforcement talks to the Windows Firewall
//! (`INetFwPolicy2`) directly rather than spawning `New-NetFirewallRule`.
//!
//! Limitation worth knowing: Windows Firewall filters traffic to and from the host. Packets the
//! host *forwards* between hotspot clients and the uplink are not filtered by these rules, so a
//! block is enforced for host-level traffic and re-evaluated as clients move. A hard per-client
//! block needs a WFP filter at the forwarding layer, which is a later step.

use windows::core::BSTR;
use windows::Win32::Foundation::VARIANT_TRUE;
use windows::Win32::NetworkManagement::WindowsFirewall::{
    INetFwPolicy2, INetFwRule, INetFwRules, NetFwPolicy2, NetFwRule, NET_FW_ACTION_ALLOW,
    NET_FW_ACTION_BLOCK, NET_FW_IP_PROTOCOL_ANY, NET_FW_IP_PROTOCOL_TCP, NET_FW_PROFILE2_ALL,
    NET_FW_RULE_DIR_IN,
};
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CLSCTX_ALL, COINIT_APARTMENTTHREADED,
};

use super::net::Client;

pub const RULE_PREFIX: &str = "Aelivrya Block ";
pub const RELAY_RULE: &str = "Aelivrya Proxy Relay ";

/// `aa-bb-cc-dd-ee-ff` / `aabbccddeeff` -> `AA:BB:CC:DD:EE:FF`
pub fn normalise_mac(value: &str) -> String {
    let hex: String = value
        .chars()
        .filter(|c| c.is_ascii_hexdigit())
        .map(|c| c.to_ascii_uppercase())
        .collect();
    if hex.len() != 12 {
        return value.trim().to_uppercase();
    }
    hex.as_bytes()
        .chunks(2)
        .map(|pair| String::from_utf8_lossy(pair).to_string())
        .collect::<Vec<_>>()
        .join(":")
}

/// Comma, semicolon or newline separated MAC list.
pub fn parse_list(value: &str) -> Vec<String> {
    value
        .split([',', ';', '\n', '\r'])
        .map(str::trim)
        .filter(|item| !item.is_empty())
        .map(normalise_mac)
        .collect()
}

#[derive(Clone, Debug, Default)]
pub struct Policy {
    pub max_devices: u32,
    pub whitelist_only: bool,
    pub whitelist: Vec<String>,
    pub banned: Vec<String>,
    /// Kicked devices: blocked until they leave, but not remembered across sessions.
    pub kicked: Vec<String>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Blocked {
    pub ip: String,
    pub mac: String,
    pub reason: String,
}

/// Decide which clients must be blocked, in the order that matters: an explicit ban wins over a
/// whitelist miss, and the device limit only counts clients that are otherwise allowed.
pub fn decide(policy: &Policy, clients: &[Client]) -> Vec<Blocked> {
    let mut blocked = Vec::new();
    let mut allowed = 0u32;

    for client in clients {
        let mac = normalise_mac(&client.mac);

        if policy.banned.iter().any(|b| b == &mac) {
            blocked.push(Blocked {
                ip: client.ip.clone(),
                mac,
                reason: "banned".into(),
            });
            continue;
        }

        if policy.kicked.iter().any(|k| k == &mac) {
            blocked.push(Blocked {
                ip: client.ip.clone(),
                mac,
                reason: "kicked".into(),
            });
            continue;
        }

        if policy.whitelist_only && !policy.whitelist.iter().any(|w| w == &mac) {
            blocked.push(Blocked {
                ip: client.ip.clone(),
                mac,
                reason: "not allowed".into(),
            });
            continue;
        }

        if policy.max_devices > 0 && allowed >= policy.max_devices {
            blocked.push(Blocked {
                ip: client.ip.clone(),
                mac,
                reason: "over the limit".into(),
            });
            continue;
        }

        allowed += 1;
    }

    blocked
}

/// COM reports access denial as a bare HRESULT, and the message Windows attaches to it
/// ("Fast Cache data not found") means nothing to a user. Translate once, here.
fn friendly(message: String) -> String {
    if message.contains("0x80070005") || message.contains("Access is denied") {
        "NotElevated: firewall rules need administrator rights (restart Aelivrya as admin)"
            .to_string()
    } else {
        message
    }
}

fn firewall() -> Result<(INetFwPolicy2, INetFwRules), String> {
    const E_ACCESSDENIED: u32 = 0x8007_0005;

    let denied = || {
        "NotElevated: firewall rules need administrator rights (restart Aelivrya as admin)"
            .to_string()
    };

    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let policy: INetFwPolicy2 = CoCreateInstance(&NetFwPolicy2, None, CLSCTX_ALL)
            .map_err(|e| {
                if e.code().0 as u32 == E_ACCESSDENIED {
                    denied()
                } else {
                    format!("firewall unavailable: {e}")
                }
            })?;
        let rules = policy.Rules().map_err(|e| {
            if e.code().0 as u32 == E_ACCESSDENIED {
                denied()
            } else {
                format!("firewall rules unavailable: {e}")
            }
        })?;
        Ok((policy, rules))
    }
}

fn remove_rule(rules: &INetFwRules, ip: &str) {
    let name = BSTR::from(format!("{RULE_PREFIX}{ip}"));
    unsafe {
        let _ = rules.Remove(&name);
    }
}

fn add_rule(rules: &INetFwRules, ip: &str) -> Result<(), String> {
    unsafe {
        let rule: INetFwRule =
            CoCreateInstance(&NetFwRule, None, CLSCTX_ALL).map_err(|e| e.to_string())?;
        rule.SetName(&BSTR::from(format!("{RULE_PREFIX}{ip}")))
            .map_err(|e| e.to_string())?;
        rule.SetDescription(&BSTR::from("Blocked by Aelivrya device access controls"))
            .map_err(|e| e.to_string())?;
        rule.SetDirection(NET_FW_RULE_DIR_IN)
            .map_err(|e| e.to_string())?;
        rule.SetAction(NET_FW_ACTION_BLOCK)
            .map_err(|e| e.to_string())?;
        rule.SetProtocol(NET_FW_IP_PROTOCOL_ANY.0)
            .map_err(|e| e.to_string())?;
        rule.SetRemoteAddresses(&BSTR::from(ip))
            .map_err(|e| e.to_string())?;
        rule.SetProfiles(NET_FW_PROFILE2_ALL.0)
            .map_err(|e| e.to_string())?;
        rule.SetEnabled(VARIANT_TRUE).map_err(|e| e.to_string())?;
        rules.Add(&rule).map_err(|e| e.to_string())?;
        Ok(())
    }
}

/// Permit hotspot clients to reach the relay port.
pub fn allow_relay(port: u16) -> Result<(), String> {
    allow_relay_inner(port).map_err(friendly)
}

fn allow_relay_inner(port: u16) -> Result<(), String> {
    let (_policy, rules) = firewall()?;
    let name = BSTR::from(format!("{RELAY_RULE}{port}"));
    unsafe {
        let _ = rules.Remove(&name);
        let rule: INetFwRule =
            CoCreateInstance(&NetFwRule, None, CLSCTX_ALL).map_err(|e| e.to_string())?;
        rule.SetName(&name).map_err(|e| e.to_string())?;
        rule.SetDescription(&BSTR::from("Aelivrya proxy relay for hotspot clients"))
            .map_err(|e| e.to_string())?;
        rule.SetDirection(NET_FW_RULE_DIR_IN)
            .map_err(|e| e.to_string())?;
        rule.SetAction(NET_FW_ACTION_ALLOW).map_err(|e| e.to_string())?;
        rule.SetProtocol(NET_FW_IP_PROTOCOL_TCP.0)
            .map_err(|e| e.to_string())?;
        rule.SetLocalPorts(&BSTR::from(port.to_string()))
            .map_err(|e| e.to_string())?;
        rule.SetRemoteAddresses(&BSTR::from("192.168.137.0/24"))
            .map_err(|e| e.to_string())?;
        rule.SetProfiles(NET_FW_PROFILE2_ALL.0)
            .map_err(|e| e.to_string())?;
        rule.SetEnabled(VARIANT_TRUE).map_err(|e| e.to_string())?;
        rules.Add(&rule).map_err(|e| e.to_string())?;
    }
    Ok(())
}

/// Bring the firewall in line with `blocked`, removing rules for addresses that are now allowed.
pub fn apply(blocked: &[Blocked], previously_blocked: &[String]) -> Result<(), String> {
    apply_inner(blocked, previously_blocked).map_err(friendly)
}

fn apply_inner(blocked: &[Blocked], previously_blocked: &[String]) -> Result<(), String> {
    let (_policy, rules) = firewall()?;

    for ip in previously_blocked {
        if !blocked.iter().any(|b| &b.ip == ip) {
            remove_rule(&rules, ip);
        }
    }

    for entry in blocked {
        remove_rule(&rules, &entry.ip);
        add_rule(&rules, &entry.ip)?;
    }

    Ok(())
}

/// Remove every rule we know about.
pub fn clear(ips: &[String]) -> Result<(), String> {
    clear_inner(ips).map_err(friendly)
}

fn clear_inner(ips: &[String]) -> Result<(), String> {
    let (_policy, rules) = firewall()?;
    for ip in ips {
        remove_rule(&rules, ip);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn client(ip: &str, mac: &str) -> Client {
        Client {
            ip: ip.into(),
            mac: mac.into(),
        }
    }

    #[test]
    fn normalises_mac_separators() {
        assert_eq!(normalise_mac("aa-bb-cc-dd-ee-ff"), "AA:BB:CC:DD:EE:FF");
        assert_eq!(normalise_mac("aabbccddeeff"), "AA:BB:CC:DD:EE:FF");
        assert_eq!(normalise_mac("AA:BB:CC:DD:EE:FF"), "AA:BB:CC:DD:EE:FF");
    }

    #[test]
    fn parses_lists_in_any_separator() {
        let parsed = parse_list("aa:bb:cc:dd:ee:ff, 11-22-33-44-55-66;\n77:88:99:AA:BB:CC");
        assert_eq!(parsed.len(), 3);
        assert_eq!(parsed[0], "AA:BB:CC:DD:EE:FF");
    }

    #[test]
    fn bans_win_over_whitelist() {
        let policy = Policy {
            whitelist_only: true,
            whitelist: vec!["AA:BB:CC:DD:EE:FF".into()],
            banned: vec!["AA:BB:CC:DD:EE:FF".into()],
            ..Default::default()
        };
        let clients = [client("192.168.137.2", "aa:bb:cc:dd:ee:ff")];
        let blocked = decide(&policy, &clients);
        assert_eq!(blocked.len(), 1);
        assert_eq!(blocked[0].reason, "banned");
    }

    #[test]
    fn whitelist_blocks_the_unlisted() {
        let policy = Policy {
            whitelist_only: true,
            whitelist: vec!["11:22:33:44:55:66".into()],
            ..Default::default()
        };
        let clients = [
            client("192.168.137.2", "11:22:33:44:55:66"),
            client("192.168.137.3", "AA:BB:CC:DD:EE:FF"),
        ];
        let blocked = decide(&policy, &clients);
        assert_eq!(blocked.len(), 1);
        assert_eq!(blocked[0].ip, "192.168.137.3");
        assert_eq!(blocked[0].reason, "not allowed");
    }

    #[test]
    fn kicked_blocks_without_consuming_a_slot() {
        let policy = Policy {
            max_devices: 1,
            kicked: vec!["AA:BB:CC:DD:EE:FF".into()],
            ..Default::default()
        };
        let clients = [
            client("192.168.137.2", "AA:BB:CC:DD:EE:FF"),
            client("192.168.137.3", "11:22:33:44:55:66"),
        ];
        let blocked = decide(&policy, &clients);
        assert_eq!(blocked.len(), 1);
        assert_eq!(blocked[0].reason, "kicked");
    }

    #[test]
    fn limit_counts_only_allowed_clients() {
        let policy = Policy {
            max_devices: 1,
            whitelist_only: true,
            whitelist: vec!["11:22:33:44:55:66".into(), "99:88:77:66:55:44".into()],
            banned: vec!["AA:BB:CC:DD:EE:FF".into()],
            ..Default::default()
        };
        let clients = [
            client("192.168.137.2", "AA:BB:CC:DD:EE:FF"), // banned, must not use a slot
            client("192.168.137.3", "11:22:33:44:55:66"), // allowed, takes the only slot
            client("192.168.137.4", "99:88:77:66:55:44"), // listed, but the limit is reached
        ];
        let blocked = decide(&policy, &clients);
        assert_eq!(blocked.len(), 2);
        assert_eq!(blocked[0].reason, "banned");
        assert_eq!(blocked[1].ip, "192.168.137.4");
        assert_eq!(blocked[1].reason, "over the limit");
    }

    #[test]
    fn zero_limit_means_unlimited() {
        let policy = Policy {
            max_devices: 0,
            ..Default::default()
        };
        let clients = [
            client("192.168.137.2", "AA:BB:CC:DD:EE:FF"),
            client("192.168.137.3", "11:22:33:44:55:66"),
        ];
        assert!(decide(&policy, &clients).is_empty());
    }
}
