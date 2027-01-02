use codex_config::config_toml::{ConfigToml, effective_sandbox_mode};
use codex_config::permissions_toml::PermissionsToml;
use codex_config::types::{
    KeybindingSpec, MemoriesConfig, MemoriesToml, ShellEnvironmentPolicyToml,
};
use codex_config::{
    AbsolutePathBuf, CONFIG_TOML_FILE, ConfigLayerEntry, ConfigLayerSource, ConfigLayerStack,
    ConfigRequirements, ConfigRequirementsToml, MarketplaceConfigUpdate, McpServerConfig,
    ProjectTrustLookup, ProjectTrustPath, RemoveMarketplaceConfigOutcome,
    RequirementsExecPolicyToml, RequirementsLayerEntry, RequirementSource,
    build_cli_overrides_layer, bundled_skills_enabled_from_stack, clear_user_plugin,
    compose_requirements_for_hostname, format_config_layer_source, merge_toml_values,
    record_user_marketplace, remove_user_marketplace_config, set_user_plugin_enabled,
    version_for_toml,
};
use codex_protocol::config_types::{ForcedLoginMethod, SandboxMode, WindowsSandboxLevel};
use codex_utils_path_uri::{PathConvention, Platform};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::io::{self, BufRead, Write};
use toml::Value as TomlValue;

fn toml_to_sorted_json(v: &TomlValue) -> Value {
    let raw = serde_json::to_value(v).unwrap_or(Value::Null);
    sort_json(raw)
}

fn sort_json(v: Value) -> Value {
    match v {
        Value::Object(map) => {
            let mut btree = BTreeMap::new();
            for (k, val) in map {
                btree.insert(k, sort_json(val));
            }
            let mut out = serde_json::Map::new();
            for (k, val) in btree {
                out.insert(k, val);
            }
            Value::Object(out)
        }
        Value::Array(arr) => Value::Array(arr.into_iter().map(sort_json).collect()),
        other => other,
    }
}

fn parse_layer_source(v: &Value) -> Option<ConfigLayerSource> {
    let kind = v["kind"].as_str()?;
    match kind {
        "packaged_defaults" => Some(ConfigLayerSource::PackagedDefaults {
            file: AbsolutePathBuf::try_from(v["file"].as_str()?).ok()?,
        }),
        "mdm" => Some(ConfigLayerSource::Mdm {
            domain: v["domain"].as_str()?.to_string(),
            key: v["key"].as_str()?.to_string(),
        }),
        "system" => Some(ConfigLayerSource::System {
            file: AbsolutePathBuf::try_from(v["file"].as_str()?).ok()?,
        }),
        "enterprise_managed" => Some(ConfigLayerSource::EnterpriseManaged {
            id: v["id"].as_str()?.to_string(),
            name: v["name"].as_str()?.to_string(),
        }),
        "user" => Some(ConfigLayerSource::User {
            file: AbsolutePathBuf::try_from(v["file"].as_str()?).ok()?,
            profile: v.get("profile").and_then(|p| p.as_str()).map(String::from),
        }),
        "project" => Some(ConfigLayerSource::Project {
            dot_codex_folder: AbsolutePathBuf::try_from(v["dot_codex_folder"].as_str()?).ok()?,
        }),
        "session_flags" => Some(ConfigLayerSource::SessionFlags),
        "legacy_file" => Some(ConfigLayerSource::LegacyManagedConfigTomlFromFile {
            file: AbsolutePathBuf::try_from(v["file"].as_str()?).ok()?,
        }),
        "legacy_mdm" => Some(ConfigLayerSource::LegacyManagedConfigTomlFromMdm),
        _ => None,
    }
}

fn parse_req_source(v: &Value) -> Option<RequirementSource> {
    let kind = v["kind"].as_str()?;
    match kind {
        "system" => Some(RequirementSource::SystemRequirementsToml {
            file: AbsolutePathBuf::try_from(v["file"].as_str()?).ok()?,
        }),
        "enterprise_managed" => Some(RequirementSource::EnterpriseManaged {
            id: v["id"].as_str()?.to_string(),
            name: v["name"].as_str()?.to_string(),
        }),
        "mdm" => Some(RequirementSource::MdmManagedPreferences {
            domain: v["domain"].as_str()?.to_string(),
            key: v["key"].as_str()?.to_string(),
        }),
        "unknown" => Some(RequirementSource::Unknown),
        _ => None,
    }
}

fn run(op: &str, data: &str, rt: &tokio::runtime::Runtime) -> Option<Value> {
    let input: Value = serde_json::from_str(data).ok()?;
    match op {
        "version_for_toml" => {
            let raw = input.as_str()?;
            let val: TomlValue = toml::from_str(raw).ok()?;
            Some(json!(version_for_toml(&val)))
        }
        "merge_toml_values" => {
            let base_raw = input["base"].as_str()?;
            let overlay_raw = input["overlay"].as_str()?;
            let mut base: TomlValue = toml::from_str(base_raw).ok()?;
            let overlay: TomlValue = toml::from_str(overlay_raw).ok()?;
            merge_toml_values(&mut base, &overlay);
            Some(json!({
                "version": version_for_toml(&base),
                "merged": toml_to_sorted_json(&base),
            }))
        }
        "build_cli_overrides_layer" => {
            let arr = input.as_array()?;
            let mut pairs = Vec::with_capacity(arr.len());
            for item in arr {
                let k = item["key"].as_str()?.to_string();
                let v_raw = item["toml"].as_str()?;
                let wrapped = format!("v = {v_raw}");
                let parsed: TomlValue = toml::from_str(&wrapped).ok()?;
                let val = parsed.get("v")?.clone();
                pairs.push((k, val));
            }
            let layer = build_cli_overrides_layer(&pairs);
            Some(json!({
                "version": version_for_toml(&layer),
                "layer": toml_to_sorted_json(&layer),
            }))
        }
        "config_layer_source" => {
            let src = parse_layer_source(&input["source"])?;
            let formatted = format_config_layer_source(&src, CONFIG_TOML_FILE);
            let prec = src.precedence();
            let raw = input.get("toml").and_then(|v| v.as_str()).unwrap_or("");
            let val: TomlValue = toml::from_str(raw).ok()?;
            let stack = ConfigLayerStack::new(
                vec![ConfigLayerEntry::new(src, val)],
                ConfigRequirements::default(),
                ConfigRequirementsToml::default(),
            )
            .ok()?;
            let eff = stack.effective_config();
            Some(json!({
                "precedence": prec,
                "formatted": formatted,
                "effective": toml_to_sorted_json(&eff),
            }))
        }
        "parse_config_toml" => {
            let raw = input.as_str()?;
            let val: TomlValue = toml::from_str(raw).ok()?;
            let cfg: ConfigToml = val.try_into().ok()?;
            let forced_ws = cfg
                .forced_chatgpt_workspace_id
                .as_ref()
                .map(|w| w.clone().into_vec());
            let max_w = cfg.tui.as_ref().and_then(|t| t.max_conversation_width);
            let scroll = cfg.tui.as_ref().and_then(|t| t.mouse_scroll_speed);
            let mut providers: Vec<String> = cfg.model_providers.keys().cloned().collect();
            providers.sort();
            Some(json!({
                "model": cfg.model,
                "model_provider": cfg.model_provider,
                "profile": cfg.profile,
                "sandbox_mode": cfg.sandbox_mode,
                "forced_chatgpt_workspace_id": forced_ws,
                "tui_max_width": max_w,
                "tui_scroll_speed": scroll,
                "provider_keys": providers,
            }))
        }
        "keybinding_spec" => {
            let raw = input.as_str()?;
            let spec: KeybindingSpec = serde_json::from_value(json!(raw)).ok()?;
            Some(json!(spec.as_str()))
        }
        "mcp_server_config" => {
            let raw = input.as_str()?;
            let cfg: McpServerConfig = toml::from_str(raw).ok()?;
            let transport_kind = match &cfg.transport {
                codex_config::McpServerTransportConfig::Stdio { .. } => "stdio",
                codex_config::McpServerTransportConfig::StreamableHttp { .. } => "streamable_http",
            };
            Some(json!({
                "transport": transport_kind,
                "enabled": cfg.enabled,
                "required": cfg.required,
                "environment_id": cfg.environment_id,
                "can_defer": cfg.can_defer_stdio_startup(),
                "is_local": cfg.is_local_environment(),
            }))
        }
        "shell_env_policy" => {
            let raw = input.as_str()?;
            let parsed: ShellEnvironmentPolicyToml = toml::from_str(raw).ok()?;
            let pol: codex_protocol::config_types::ShellEnvironmentPolicy = parsed.into();
            let mut excl: Vec<String> = pol.exclude.iter().map(|p| p.to_string()).collect();
            excl.sort();
            let mut incl: Vec<String> = pol.include_only.iter().map(|p| p.to_string()).collect();
            incl.sort();
            Some(json!({
                "inherit": pol.inherit,
                "ignore_default_excludes": pol.ignore_default_excludes,
                "exclude": excl,
                "include_only": incl,
                "use_profile": pol.use_profile,
            }))
        }
        "resolve_permission_profile" => {
            let raw = input["toml"].as_str()?;
            let name = input["profile"].as_str()?;
            let perms: PermissionsToml = toml::from_str(raw).ok()?;
            let resolved = perms.resolve_profile(name, |_| None).ok()?;
            let mut allowed = resolved
                .network
                .as_ref()
                .and_then(|n| n.domains.as_ref())
                .and_then(|d| d.allowed_domains())
                .unwrap_or_default();
            allowed.sort();
            let mut denied = resolved
                .network
                .as_ref()
                .and_then(|n| n.domains.as_ref())
                .and_then(|d| d.denied_domains())
                .unwrap_or_default();
            denied.sort();
            Some(json!({
                "allowed_domains": allowed,
                "denied_domains": denied,
            }))
        }
        "compose_requirements" => {
            let arr = input["layers"].as_array()?;
            let hostname = input.get("hostname").and_then(|v| v.as_str());
            let mut entries = Vec::with_capacity(arr.len());
            for item in arr {
                let src = parse_req_source(&item["source"])?;
                let raw = item["toml"].as_str()?;
                entries.push(RequirementsLayerEntry::from_toml(src, raw.to_string()));
            }
            let composed = compose_requirements_for_hostname(entries, hostname).ok()?;
            match composed {
                None => Some(json!({ "empty": true })),
                Some(ws) => {
                    let merged_toml = ws.clone().into_toml();
                    let reqs = ConfigRequirements::try_from(ws).ok()?;
                    let exact_check = input
                        .get("check_path")
                        .and_then(|v| v.as_array())
                        .map(|segs| {
                            let v: Vec<String> = segs
                                .iter()
                                .filter_map(|s| s.as_str().map(String::from))
                                .collect();
                            merged_toml.exact_requirement_for_config_path(&v)
                        })
                        .unwrap_or(None);
                    let auth = reqs.managed_auth_policy();
                    let allow_chatgpt = auth.allows_login_method(ForcedLoginMethod::Chatgpt, None, None);
                    let allow_api = auth.allows_login_method(ForcedLoginMethod::Api, None, None);
                    let forced_vec: Option<Vec<String>> = input
                        .get("forced_workspaces")
                        .and_then(|v| v.as_array())
                        .map(|a| {
                            a.iter()
                                .filter_map(|s| s.as_str().map(String::from))
                                .collect()
                        });
                    let eff_ws = auth.effective_chatgpt_workspaces(forced_vec.as_deref());
                    Some(json!({
                        "empty": false,
                        "approval_default": reqs.approval_policy.value.value(),
                        "has_sandbox_modes": merged_toml.allowed_sandbox_modes.is_some(),
                        "exact_path_req": exact_check,
                        "allow_chatgpt": allow_chatgpt,
                        "allow_api": allow_api,
                        "effective_workspaces": eff_ws,
                    }))
                }
            }
        }
        "exec_policy_rules" => {
            let raw = input.as_str()?;
            let parsed: RequirementsExecPolicyToml = toml::from_str(raw).ok()?;
            let _pol = parsed.to_policy().ok()?;
            Some(json!({ "valid": true }))
        }
        "config_layer_stack" => {
            let arr = input["layers"].as_array()?;
            let mut entries = Vec::with_capacity(arr.len());
            for item in arr {
                let src = parse_layer_source(&item["source"])?;
                let raw = item["toml"].as_str()?;
                let val: TomlValue = toml::from_str(raw).ok()?;
                if let Some(reason) = item.get("disabled_reason").and_then(|r| r.as_str()) {
                    entries.push(ConfigLayerEntry::new_disabled(
                        src,
                        val,
                        reason.to_string(),
                    ));
                } else {
                    entries.push(ConfigLayerEntry::new(src, val));
                }
            }
            let stack = ConfigLayerStack::new(
                entries,
                ConfigRequirements::default(),
                ConfigRequirementsToml::default(),
            )
            .ok()?;
            let eff = stack.effective_config();
            let origins = stack.origins();
            let mut orig_map = serde_json::Map::new();
            let mut keys: Vec<&String> = origins.keys().collect();
            keys.sort();
            for k in keys {
                let meta = &origins[k];
                orig_map.insert(k.clone(), json!(format_config_layer_source(&meta.name, CONFIG_TOML_FILE)));
            }
            Some(json!({
                "effective": toml_to_sorted_json(&eff),
                "version": version_for_toml(&eff),
                "origins": Value::Object(orig_map),
                "bundled_skills": bundled_skills_enabled_from_stack(&stack),
            }))
        }
        "project_trust_lookup" => {
            let raw = input["toml"].as_str()?;
            let cfg: ConfigToml = toml::from_str(raw).ok()?;
            let cwd = ProjectTrustPath {
                original: input["cwd"].as_str()?.to_string(),
                canonical: input.get("cwd_canon").and_then(|v| v.as_str()).map(String::from),
            };
            let repo = input.get("repo").and_then(|v| v.as_str()).map(|r| {
                ProjectTrustPath {
                    original: r.to_string(),
                    canonical: input.get("repo_canon").and_then(|v| v.as_str()).map(String::from),
                }
            });
            let lookup = ProjectTrustLookup::from_paths(PathConvention::Posix, cwd, repo);
            let proj = cfg.get_active_project_for_lookup(&lookup);
            Some(json!({
                "found": proj.is_some(),
                "trusted": proj.as_ref().map(|p| p.is_trusted()).unwrap_or(false),
                "untrusted": proj.as_ref().map(|p| p.is_untrusted()).unwrap_or(false),
            }))
        }
        "effective_sandbox_mode" => {
            let mode: SandboxMode = serde_json::from_value(input["mode"].clone()).ok()?;
            let platform = match input["platform"].as_str()? {
                "linux" => Platform::Linux,
                "macos" => Platform::Macos,
                "windows" => Platform::Windows,
                _ => return None,
            };
            let win_lvl: WindowsSandboxLevel =
                serde_json::from_value(input["win_level"].clone()).ok()?;
            Some(json!(effective_sandbox_mode(mode, platform, win_lvl)))
        }
        "memories_config" => {
            let raw = input.as_str()?;
            let parsed: MemoriesToml = toml::from_str(raw).ok()?;
            let cfg = MemoriesConfig::from(parsed);
            Some(json!({
                "disable_on_external_context": cfg.disable_on_external_context,
                "max_rollouts_per_startup": cfg.max_rollouts_per_startup,
                "max_rollout_age_days": cfg.max_rollout_age_days,
                "min_rollout_idle_hours": cfg.min_rollout_idle_hours,
                "min_rate_limit_remaining_percent": cfg.min_rate_limit_remaining_percent,
                "max_raw_memories_for_consolidation": cfg.max_raw_memories_for_consolidation,
                "max_unused_days": cfg.max_unused_days,
            }))
        }
        "marketplace_plugin_edit" => {
            let tmp = std::env::temp_dir().join(format!(
                "codex-config-oracle-edit-{}-{}",
                std::process::id(),
                input["case_id"].as_str()?
            ));
            let _ = std::fs::remove_dir_all(&tmp);
            std::fs::create_dir_all(&tmp).ok()?;
            if let Some(seed) = input.get("seed").and_then(|v| v.as_str()) {
                std::fs::write(tmp.join("config.toml"), seed).ok()?;
            }
            let action = input["action"].as_str()?;
            let result = match action {
                "record_marketplace" => {
                    let name = input["name"].as_str()?;
                    let sparse: Vec<String> = input["sparse_paths"]
                        .as_array()
                        .map(|a| a.iter().filter_map(|s| s.as_str().map(String::from)).collect())
                        .unwrap_or_default();
                    let upd = MarketplaceConfigUpdate {
                        source_type: input["source_type"].as_str()?,
                        source: input["source"].as_str()?,
                        ref_name: input.get("ref_name").and_then(|v| v.as_str()),
                        sparse_paths: &sparse,
                    };
                    if record_user_marketplace(&tmp, name, &upd).is_err() {
                        let _ = std::fs::remove_dir_all(&tmp);
                        return None;
                    }
                    let raw = std::fs::read_to_string(tmp.join("config.toml")).ok()?;
                    let parsed: TomlValue = toml::from_str(&raw).ok()?;
                    json!({
                        "outcome": "ok",
                        "has_comment": raw.contains("# Keep comment"),
                        "parsed": toml_to_sorted_json(&parsed),
                    })
                }
                "remove_marketplace" => {
                    let name = input["name"].as_str()?;
                    let outcome = remove_user_marketplace_config(&tmp, name).ok()?;
                    let tag = match outcome {
                        RemoveMarketplaceConfigOutcome::Removed => "removed".to_string(),
                        RemoveMarketplaceConfigOutcome::NotFound => "not_found".to_string(),
                        RemoveMarketplaceConfigOutcome::NameCaseMismatch { configured_name } => {
                            format!("case_mismatch:{configured_name}")
                        }
                    };
                    let parsed = std::fs::read_to_string(tmp.join("config.toml"))
                        .ok()
                        .and_then(|r| toml::from_str::<TomlValue>(&r).ok())
                        .map(|v| toml_to_sorted_json(&v))
                        .unwrap_or(Value::Null);
                    json!({ "outcome": tag, "parsed": parsed })
                }
                "set_plugin" => {
                    let key = input["key"].as_str()?;
                    let enabled = input["enabled"].as_bool()?;
                    if rt.block_on(set_user_plugin_enabled(&tmp, key.to_string(), enabled)).is_err() {
                        let _ = std::fs::remove_dir_all(&tmp);
                        return None;
                    }
                    let raw = std::fs::read_to_string(tmp.join("config.toml")).ok()?;
                    let parsed: TomlValue = toml::from_str(&raw).ok()?;
                    json!({
                        "outcome": "ok",
                        "has_comment": raw.contains("# Keep comment"),
                        "parsed": toml_to_sorted_json(&parsed),
                    })
                }
                "clear_plugin" => {
                    let key = input["key"].as_str()?;
                    if rt.block_on(clear_user_plugin(&tmp, key.to_string())).is_err() {
                        let _ = std::fs::remove_dir_all(&tmp);
                        return None;
                    }
                    let parsed = std::fs::read_to_string(tmp.join("config.toml"))
                        .ok()
                        .and_then(|r| toml::from_str::<TomlValue>(&r).ok())
                        .map(|v| toml_to_sorted_json(&v))
                        .unwrap_or(Value::Null);
                    json!({ "outcome": "ok", "parsed": parsed })
                }
                _ => {
                    let _ = std::fs::remove_dir_all(&tmp);
                    return None;
                }
            };
            let _ = std::fs::remove_dir_all(&tmp);
            Some(result)
        }
        _ => None,
    }
}

fn main() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    let stdin = io::stdin();
    let mut stdout = io::BufWriter::new(io::stdout());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let Some((op, data)) = trimmed.split_once(' ') else {
            let _ = writeln!(stdout, "!");
            continue;
        };
        match run(op, data, &rt) {
            Some(v) => {
                let _ = writeln!(stdout, "{}", serde_json::to_string(&v).unwrap());
            }
            None => {
                let _ = writeln!(stdout, "!");
            }
        }
        let _ = stdout.flush();
    }
}
