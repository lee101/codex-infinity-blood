use codex_network_proxy::{
    CredentialProviderConfig, EnvironmentNetworkPolicy, HttpTransaction, LocalBindingPolicy,
    NetworkProxyAuditMetadata, NetworkProxyConfig, NetworkProxyConstraints, NetworkProxyState,
    Platform, RemoteNetworkProxyConfig, ShellStartupCredentials, StaticNetworkProxyConfig,
    apply_environment_policy, brokered_credential_dummy_env_keys,
    brokered_credential_marker_env_keys, brokered_credential_value_env_keys,
    canonical_allow_pattern, canonical_deny_pattern, canonical_review_pattern,
    environment_policy_from_config, has_proxy_url_env_vars, host_and_port_from_network_addr,
    is_credential_broker_provider_env_key, is_managed_proxy_env_var, is_non_public_ip,
    managed_proxy_ports, normalize_host, proxy_url_env_value, strip_managed_proxy_env,
    validate_credential_provider, validate_policy_against_constraints, write_attribution_frame,
    ConfigState,
};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::net::IpAddr;

fn run(op: &str, data: &str, rt: &tokio::runtime::Runtime) -> Option<Value> {
    let input: Value = serde_json::from_str(data).ok()?;
    match op {
        "normalize_host" => {
            let host = input.as_str()?;
            Some(json!(normalize_host(host)))
        }
        "is_non_public_ip" => {
            let raw = input.as_str()?;
            let ip: IpAddr = raw.parse().ok()?;
            Some(json!(is_non_public_ip(ip)))
        }
        "canonical_allow_pattern" => {
            let pat = input.as_str()?;
            let canon = canonical_allow_pattern(pat).ok()?;
            Some(json!(canon))
        }
        "canonical_deny_pattern" => {
            let pat = input.as_str()?;
            let canon = canonical_deny_pattern(pat).ok()?;
            Some(json!(canon))
        }
        "canonical_review_pattern" => {
            let pat = input.as_str()?;
            let canon = canonical_review_pattern(pat).ok()?;
            Some(json!(canon))
        }
        "host_and_port_from_network_addr" => {
            let value = input["value"].as_str()?;
            let default_port = u16::try_from(input["default_port"].as_u64()?).ok()?;
            Some(json!(host_and_port_from_network_addr(value, default_port)))
        }
        "managed_proxy_ports" => {
            let cfg: NetworkProxyConfig = serde_json::from_value(input).ok()?;
            let ports = managed_proxy_ports(&cfg).ok()?;
            Some(json!(ports))
        }
        "static_config_parse" => {
            let strict = input["strict"].as_bool()?;
            let raw = input["raw"].as_str()?;
            let parsed = if strict {
                StaticNetworkProxyConfig::from_slice_strict(raw.as_bytes()).ok()?
            } else {
                StaticNetworkProxyConfig::from_slice(raw.as_bytes()).ok()?
            };
            Some(json!({
                "enabled": parsed.network.enabled,
                "mode": parsed.network.mode,
                "mitm": parsed.network.mitm,
                "enable_socks5": parsed.network.enable_socks5,
                "allow_local_binding": parsed.network.allow_local_binding,
                "allowed_domains": parsed.network.allowed_domains(),
                "denied_domains": parsed.network.denied_domains(),
                "allow_unix_sockets": parsed.network.allow_unix_sockets(),
                "constraints": parsed.constraints,
            }))
        }
        "validate_policy_constraints" => {
            let cfg: NetworkProxyConfig = serde_json::from_value(input["config"].clone()).ok()?;
            let constraints: NetworkProxyConstraints =
                serde_json::from_value(input["constraints"].clone()).ok()?;
            validate_policy_against_constraints(&cfg, &constraints).ok()?;
            Some(json!({"valid": true}))
        }
        "environment_policy_roundtrip" => {
            let base: NetworkProxyConfig = serde_json::from_value(input["base"].clone()).ok()?;
            let policy: EnvironmentNetworkPolicy =
                serde_json::from_value(input["policy"].clone()).ok()?;
            let mut merged = base.clone();
            apply_environment_policy(&policy, &mut merged);
            let managed_only = input["managed_allowed_domains_only"]
                .as_bool()
                .unwrap_or(false);
            let extracted = environment_policy_from_config(&merged, managed_only);
            Some(json!({
                "enabled": merged.enabled,
                "allowed_domains": merged.allowed_domains(),
                "denied_domains": merged.denied_domains(),
                "allow_unix_sockets": merged.allow_unix_sockets(),
                "extracted": extracted,
            }))
        }
        "validate_credential_provider" => {
            let id = input["id"].as_str()?;
            let cfg: CredentialProviderConfig =
                serde_json::from_value(input["config"].clone()).ok()?;
            validate_credential_provider(id, &cfg).ok()?;
            Some(json!({"valid": true}))
        }
        "write_attribution_frame" => {
            let token = input.as_str()?;
            let mut buf = Vec::new();
            write_attribution_frame(&mut buf, token).ok()?;
            let hex: String = buf.iter().map(|b| format!("{b:02x}")).collect();
            Some(json!({"len": buf.len(), "hex": hex}))
        }
        "http_transaction_valid" => {
            let tx: HttpTransaction = serde_json::from_value(input).ok()?;
            if !tx.is_valid() {
                return None;
            }
            Some(json!({"valid": true, "method": tx.method, "body_bytes": tx.body_bytes}))
        }
        "remote_config_from_effective" => {
            let cfg: NetworkProxyConfig = serde_json::from_value(input).ok()?;
            let remote = RemoteNetworkProxyConfig::from_effective_config(&cfg).ok()?;
            let roundtrip: RemoteNetworkProxyConfig =
                serde_json::from_value(serde_json::to_value(&remote).ok()?).ok()?;
            serde_json::to_value(&roundtrip).ok()
        }
        "host_blocked" => {
            let cfg: NetworkProxyConfig = serde_json::from_value(input["config"].clone()).ok()?;
            let constraints: NetworkProxyConstraints =
                serde_json::from_value(input["constraints"].clone()).ok()?;
            let host = input["host"].as_str()?;
            let port = u16::try_from(input["port"].as_u64()?).ok()?;
            let config_state = ConfigState::new(cfg, constraints, Platform::Linux).ok()?;
            let state = NetworkProxyState::from_static_config(
                config_state,
                NetworkProxyAuditMetadata::default(),
                LocalBindingPolicy::DefaultFalse,
            );
            let decision = rt.block_on(state.host_blocked(host, port)).ok()?;
            Some(json!(format!("{decision:?}")))
        }
        "env_and_shell_helpers" => {
            let kind = input["kind"].as_str()?;
            match kind {
                "broker_keys" => {
                    let env: HashMap<String, String> =
                        serde_json::from_value(input["env"].clone()).ok()?;
                    let mut dummy = brokered_credential_dummy_env_keys(&env);
                    let mut marker = brokered_credential_marker_env_keys(&env);
                    let mut value = brokered_credential_value_env_keys(&env);
                    dummy.sort();
                    marker.sort();
                    value.sort();
                    Some(json!({
                        "dummy": dummy,
                        "marker": marker,
                        "value": value,
                    }))
                }
                "is_provider_key" => {
                    let key = input["key"].as_str()?;
                    Some(json!(is_credential_broker_provider_env_key(key)))
                }
                "proxy_env" => {
                    let mut env: HashMap<String, String> =
                        serde_json::from_value(input["env"].clone()).ok()?;
                    let key = input["key"].as_str()?;
                    let val = input["value"].as_str()?;
                    let has_urls = has_proxy_url_env_vars(&env);
                    let url_val = proxy_url_env_value(&env, key).map(str::to_owned);
                    let managed = is_managed_proxy_env_var(key, val);
                    strip_managed_proxy_env(&mut env);
                    let mut remaining: Vec<(String, String)> = env.into_iter().collect();
                    remaining.sort();
                    Some(json!({
                        "has_urls": has_urls,
                        "url_val": url_val,
                        "managed": managed,
                        "remaining": remaining,
                    }))
                }
                "shell_startup" => {
                    let argv: Vec<String> = serde_json::from_value(input["argv"].clone()).ok()?;
                    let arg0 = input["arg0"].as_str();
                    let snap_name = input["snap_name"].as_str();
                    let snap_path = input["snap_path"].as_str();
                    let env: HashMap<String, String> =
                        serde_json::from_value(input["env"].clone()).ok()?;
                    let supports = match (snap_name, snap_path) {
                        (Some(n), Some(p)) => {
                            ShellStartupCredentials::supports_snapshot(&argv, arg0, n, p)
                        }
                        _ => false,
                    };
                    let mode = ShellStartupCredentials::for_command(
                        &argv,
                        arg0,
                        snap_name.zip(snap_path),
                        &env,
                    );
                    let mode_str = match mode {
                        ShellStartupCredentials::ProtectedSnapshot => "ProtectedSnapshot",
                        ShellStartupCredentials::MaskedCommand => "MaskedCommand",
                        ShellStartupCredentials::UnmaskedCommand => "UnmaskedCommand",
                    };
                    Some(json!({
                        "supports": supports,
                        "mode": mode_str,
                    }))
                }
                _ => None,
            }
        }
        _ => panic!("unknown operation: {op}"),
    }
}

fn main() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data, &rt) {
            Some(value) => println!("{value}"),
            None => println!("!"),
        }
    }
}
