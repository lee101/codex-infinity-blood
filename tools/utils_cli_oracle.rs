use std::collections::HashMap;
use std::io::{self, BufRead, Write};
use std::path::PathBuf;

use clap::{CommandFactory, Parser, Subcommand, ValueEnum};
use codex_protocol::ThreadId;
use codex_protocol::config_types::{ProfileV2Name, SandboxMode};
use codex_protocol::protocol::AskForApproval;
use codex_utils_cli::{
    ApprovalModeCliArg, CliConfigOverrides, CloudOptions, OverrideUsage, SandboxModeCliArg,
    ServerStartupOptions, SharedCliOptions, collect_config_overrides, format_env_display,
    resume_command, resume_hint, sanitize_terminal_text,
};
use serde_json::{Value, json};

fn toml_to_json(v: &toml::Value) -> Value {
    match v {
        toml::Value::String(s) => Value::String(s.clone()),
        toml::Value::Integer(n) => json!(n),
        toml::Value::Float(f) => {
            if f.is_nan() {
                json!("nan")
            } else if *f == f64::INFINITY {
                json!("inf")
            } else if *f == f64::NEG_INFINITY {
                json!("-inf")
            } else {
                json!(f)
            }
        }
        toml::Value::Boolean(b) => Value::Bool(*b),
        toml::Value::Datetime(d) => json!({ "$datetime": d.to_string() }),
        toml::Value::Array(items) => Value::Array(items.iter().map(toml_to_json).collect()),
        toml::Value::Table(tbl) => {
            let mut m = serde_json::Map::new();
            for (k, val) in tbl {
                m.insert(k.clone(), toml_to_json(val));
            }
            Value::Object(m)
        }
    }
}

fn str_vec(v: &Value) -> Vec<String> {
    v.as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap().to_string())
        .collect()
}

fn opt_str(v: &Value, key: &str) -> Option<String> {
    v.get(key).and_then(|x| x.as_str()).map(|s| s.to_string())
}

fn parse_shared(v: &Value) -> SharedCliOptions {
    SharedCliOptions {
        override_usage: OverrideUsage::default(),
        images: v
            .get("images")
            .and_then(|x| x.as_array())
            .map(|a| a.iter().map(|s| PathBuf::from(s.as_str().unwrap())).collect())
            .unwrap_or_default(),
        model: opt_str(v, "model"),
        oss: v.get("oss").and_then(|x| x.as_bool()).unwrap_or(false),
        oss_provider: opt_str(v, "oss_provider"),
        config_profile_v2: opt_str(v, "config_profile_v2")
            .map(|s| s.parse::<ProfileV2Name>().unwrap()),
        sandbox_mode: opt_str(v, "sandbox_mode")
            .map(|s| SandboxModeCliArg::from_str(&s, true).unwrap()),
        auto_review: v.get("auto_review").and_then(|x| x.as_bool()).unwrap_or(false),
        dangerously_bypass_approvals_and_sandbox: v
            .get("yolo")
            .and_then(|x| x.as_bool())
            .unwrap_or(false),
        yolo2: v.get("yolo2").and_then(|x| x.as_bool()).unwrap_or(false),
        yolo3: v.get("yolo3").and_then(|x| x.as_bool()).unwrap_or(false),
        yolo4: v.get("yolo4").and_then(|x| x.as_bool()).unwrap_or(false),
        bypass_hook_trust: v
            .get("bypass_hook_trust")
            .and_then(|x| x.as_bool())
            .unwrap_or(false),
        cwd: opt_str(v, "cwd").map(PathBuf::from),
        worktree: v.get("worktree").and_then(|x| x.as_bool()).unwrap_or(false),
        add_dir: v
            .get("add_dir")
            .and_then(|x| x.as_array())
            .map(|a| a.iter().map(|s| PathBuf::from(s.as_str().unwrap())).collect())
            .unwrap_or_default(),
    }
}

fn shared_to_json(o: &SharedCliOptions) -> Value {
    let sm = o.sandbox_mode.map(|s| match s {
        SandboxModeCliArg::ReadOnly => "read-only",
        SandboxModeCliArg::WorkspaceWrite => "workspace-write",
        SandboxModeCliArg::DangerFullAccess => "danger-full-access",
    });
    let ym = o.yolo_mode();
    let ym_name = match ym {
        codex_utils_cli::YoloMode::None => "None",
        codex_utils_cli::YoloMode::Yolo => "Yolo",
        codex_utils_cli::YoloMode::Yolo2 => "Yolo2",
        codex_utils_cli::YoloMode::Yolo3 => "Yolo3",
        codex_utils_cli::YoloMode::Yolo4 => "Yolo4",
    };
    json!({
        "images": o.images.iter().map(|p| p.to_string_lossy().into_owned()).collect::<Vec<_>>(),
        "model": o.model,
        "oss": o.oss,
        "oss_provider": o.oss_provider,
        "config_profile_v2": o.config_profile_v2.as_ref().map(|p| p.as_str().to_string()),
        "sandbox_mode": sm,
        "auto_review": o.auto_review,
        "yolo": o.dangerously_bypass_approvals_and_sandbox,
        "yolo2": o.yolo2,
        "yolo3": o.yolo3,
        "yolo4": o.yolo4,
        "bypass_hook_trust": o.bypass_hook_trust,
        "cwd": o.cwd.as_ref().map(|p| p.to_string_lossy().into_owned()),
        "worktree": o.worktree,
        "add_dir": o.add_dir.iter().map(|p| p.to_string_lossy().into_owned()).collect::<Vec<_>>(),
        "yolo_mode": ym_name,
        "bypasses": ym.bypasses_approvals_and_sandbox(),
        "no_timeouts": ym.disables_command_timeouts(),
        "full_env": ym.uses_full_host_environment(),
        "stream_direct": ym.streams_command_output_directly(),
        "has_env_policy": ym.shell_environment_policy_override().is_some(),
    })
}

#[derive(Parser)]
struct CollectCli {
    #[clap(flatten)]
    overrides: CliConfigOverrides,
    #[command(subcommand)]
    cmd: Option<CollectSub>,
}

#[derive(Subcommand)]
enum CollectSub {
    Exec {
        #[clap(flatten)]
        overrides: CliConfigOverrides,
        rest: Vec<String>,
    },
    Resume {
        #[clap(flatten)]
        overrides: CliConfigOverrides,
    },
}

#[derive(Parser)]
struct ServerCli {
    #[clap(flatten)]
    opts: ServerStartupOptions,
}

fn dispatch(op: &str, data: &Value) -> Value {
    match op {
        "approval_mode" => {
            let s = data.as_str().unwrap();
            match ApprovalModeCliArg::from_str(s, false) {
                Ok(arg) => {
                    let proto: AskForApproval = arg.into();
                    let wire = match proto {
                        AskForApproval::OnRequest => "on-request",
                        AskForApproval::Never => "never",
                        _ => "other",
                    };
                    json!({ "ok": wire })
                }
                Err(_) => json!({ "err": true }),
            }
        }
        "sandbox_mode" => {
            let s = data.as_str().unwrap();
            match SandboxModeCliArg::from_str(s, false) {
                Ok(arg) => {
                    let proto: SandboxMode = arg.into();
                    let wire = match proto {
                        SandboxMode::ReadOnly => "read-only",
                        SandboxMode::WorkspaceWrite => "workspace-write",
                        SandboxMode::DangerFullAccess => "danger-full-access",
                    };
                    json!({ "ok": wire })
                }
                Err(_) => json!({ "err": true }),
            }
        }
        "format_env" => {
            let env: Option<HashMap<String, String>> = data.get("env").and_then(|v| {
                v.as_object().map(|obj| {
                    obj.iter()
                        .map(|(k, val)| (k.clone(), val.as_str().unwrap().to_string()))
                        .collect()
                })
            });
            let vars = str_vec(data.get("vars").unwrap());
            json!(format_env_display(env.as_ref(), &vars))
        }
        "resume" => {
            let name = opt_str(data, "name");
            let id = opt_str(data, "id").map(|s| ThreadId::from_string(&s).unwrap());
            json!({
                "command": resume_command(name.as_deref(), id),
                "hint": resume_hint(name.as_deref(), id),
            })
        }
        "sanitize" => {
            let s = data.as_str().unwrap();
            json!(sanitize_terminal_text(std::borrow::Cow::Borrowed(s)).into_owned())
        }
        "parse_overrides" => {
            let raw = str_vec(data);
            let ov = CliConfigOverrides { raw_overrides: raw };
            match ov.parse_overrides() {
                Ok(entries) => {
                    let arr: Vec<Value> = entries
                        .iter()
                        .map(|(k, v)| json!([k, toml_to_json(v)]))
                        .collect();
                    json!({ "ok": arr })
                }
                Err(e) => json!({ "err": e }),
            }
        }
        "legacy_keys" => {
            let raw = str_vec(data);
            let ov = CliConfigOverrides { raw_overrides: raw };
            match ov.legacy_keys() {
                Ok(keys) => json!({ "ok": keys.into_iter().collect::<Vec<_>>() }),
                Err(e) => json!({ "err": e }),
            }
        }
        "override_usage" => {
            let raw = str_vec(data.get("raw").unwrap());
            let analytics = data.get("analytics").and_then(|v| v.as_bool());
            let ov = CliConfigOverrides { raw_overrides: raw };
            match OverrideUsage::capture(&ov) {
                Ok(usage) => {
                    let mut events = Vec::new();
                    usage.record(analytics, "resume", "auto_start", |metric, tags| {
                        let t: Vec<Value> = tags.iter().map(|(k, v)| json!([k, v])).collect();
                        events.push(json!({ "metric": metric, "tags": t }));
                    });
                    json!({
                        "ok": {
                            "explicit_entries": usage.explicit_entries(),
                            "tui_hint": usage.tui_migration_hint(),
                            "events": events,
                        }
                    })
                }
                Err(e) => json!({ "err": e }),
            }
        }
        "cloud_validate" => {
            let cloud = CloudOptions {
                enabled: data.get("enabled").and_then(|v| v.as_bool()).unwrap_or(false),
                environment: opt_str(data, "environment"),
            };
            let shared = parse_shared(data.get("shared").unwrap());
            let overrides = CliConfigOverrides {
                raw_overrides: str_vec(data.get("overrides").unwrap()),
            };
            let saved = data.get("use_saved_settings").and_then(|v| v.as_bool()).unwrap_or(false);
            match cloud.validate(&shared, &overrides, saved) {
                Ok(()) => json!({ "ok": true }),
                Err(e) => json!({ "err": e }),
            }
        }
        "shared_merge" => {
            let mode = data.get("mode").unwrap().as_str().unwrap();
            let mut base = parse_shared(data.get("base").unwrap());
            let other = parse_shared(data.get("other").unwrap());
            let mut ov = CliConfigOverrides::default();
            if mode == "inherit" {
                base.inherit_exec_root_options(&other);
            } else if mode == "subcommand" {
                base.apply_subcommand_overrides(other);
            } else if mode == "auto_review" {
                base.take_auto_review_config_overrides(&mut ov);
            }
            json!({
                "shared": shared_to_json(&base),
                "overrides": ov.raw_overrides,
            })
        }
        "server_startup" => {
            let args = str_vec(data.get("args").unwrap());
            let raw = str_vec(data.get("overrides").unwrap());
            let mut full = vec!["server".to_string()];
            full.extend(args);
            match ServerCli::try_parse_from(full) {
                Ok(cli) => {
                    let log_req = cli.opts.log_dir_requested();
                    let mut ov = CliConfigOverrides { raw_overrides: raw };
                    let warnings = cli.opts.apply(&mut ov);
                    json!({
                        "ok": {
                            "log_dir_requested": log_req,
                            "warnings": warnings,
                            "overrides": ov.raw_overrides,
                        }
                    })
                }
                Err(_) => json!({ "err": true }),
            }
        }
        "collect_overrides" => {
            let args = str_vec(data);
            match collect_config_overrides(CollectCli::command(), args) {
                Ok(ov) => json!({ "ok": ov.raw_overrides }),
                Err(_) => json!({ "err": true }),
            }
        }
        other => panic!("unknown op: {other}"),
    }
}

fn main() {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let (op, rest) = line.split_once(' ').unwrap();
        let data: Value = serde_json::from_str(rest).unwrap();
        let res = dispatch(op, &data);
        serde_json::to_writer(&mut out, &res).unwrap();
        out.write_all(b"\n").unwrap();
    }
    out.flush().unwrap();
}
