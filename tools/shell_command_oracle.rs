use std::collections::HashMap;
use std::path::PathBuf;

use codex_protocol::config_types::ShellEnvironmentPolicy;
use codex_protocol::parse_command::ParsedCommand;
use codex_shell_command::bash::{
    extract_bash_command, parse_shell_lc_plain_commands, parse_shell_script_into_commands,
};
use codex_shell_command::is_dangerous_command::{
    DangerousCommandMatch, DangerousCommandPlatform, dangerous_command_match_for_platform,
    dangerous_powershell_literal_words_match, dangerous_powershell_words_match,
    powershell_commands_are_independent,
};
use codex_shell_command::parse_command::{
    extract_shell_command, is_pathish, parse_command, parse_shell_script, shlex_join,
    tokenize_powershell_command,
};
use codex_shell_command::powershell::{
    extract_powershell_command, parse_powershell_command_into_plain_commands,
    parse_powershell_script_into_plain_commands, prefix_powershell_script_with_utf8,
};
use codex_shell_command::shell_detect::{ShellType, detect_shell_type};
use codex_shell_command::shell_snapshot::{
    CapturedSnapshot, SnapshotCaptureOptions, SnapshotCredentialEnvironment, SnapshotStartup,
    build_brokered_credential_exports, posix_env_path_expansion_function,
    prepare_snapshot_credentials, snapshot_capture_script, snapshot_source_capture_script,
};
use codex_shell_command::shell_startup_script;
use serde_json::{Value, json};

fn parse_shell_type(s: &str) -> ShellType {
    match s {
        "Zsh" => ShellType::Zsh,
        "Bash" => ShellType::Bash,
        "PowerShell" => ShellType::PowerShell,
        "Sh" => ShellType::Sh,
        "Cmd" => ShellType::Cmd,
        other => panic!("unknown shell type: {other}"),
    }
}

fn match_name(m: Option<DangerousCommandMatch>) -> Value {
    match m {
        None => Value::Null,
        Some(DangerousCommandMatch::ForcedRm) => json!("ForcedRm"),
        Some(DangerousCommandMatch::Other) => json!("Other"),
    }
}

fn parsed_to_json(cmds: Vec<ParsedCommand>) -> Value {
    Value::Array(
        cmds.into_iter()
            .map(|c| match c {
                ParsedCommand::Read { cmd, name, path } => json!({
                    "type": "read",
                    "cmd": cmd,
                    "name": name,
                    "path": path.to_string_lossy().into_owned(),
                }),
                ParsedCommand::ListFiles { cmd, path } => json!({
                    "type": "list_files",
                    "cmd": cmd,
                    "path": path,
                }),
                ParsedCommand::Search { cmd, query, path } => json!({
                    "type": "search",
                    "cmd": cmd,
                    "query": query,
                    "path": path,
                }),
                ParsedCommand::Unknown { cmd } => json!({
                    "type": "unknown",
                    "cmd": cmd,
                }),
            })
            .collect(),
    )
}

fn str_vec(v: &Value) -> Vec<String> {
    v.as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap().to_string())
        .collect()
}

fn str_map(v: &Value) -> HashMap<String, String> {
    v.as_object()
        .unwrap()
        .iter()
        .map(|(k, val)| (k.clone(), val.as_str().unwrap().to_string()))
        .collect()
}

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    let v: Value = serde_json::from_str(data)?;
    Ok(match op {
        "detect_shell_type" => {
            let s = v.as_str().unwrap();
            json!({
                "shell_type": detect_shell_type(PathBuf::from(s)).map(|t| format!("{t:?}")),
                "is_pathish": is_pathish(s),
            })
        }
        "startup_script" => {
            let st = parse_shell_type(v.as_str().unwrap());
            json!({ "script": shell_startup_script(st), "name": st.name() })
        }
        "bash_plain" => {
            let script = v.as_str().unwrap();
            json!({ "commands": parse_shell_script_into_commands(script) })
        }
        "bash_lc" => {
            let cmd = str_vec(&v);
            json!({
                "extracted": extract_bash_command(&cmd).map(|(a, b)| (a.to_string(), b.to_string())),
                "plain": parse_shell_lc_plain_commands(&cmd),
            })
        }
        "ps_script" => {
            let script = v.as_str().unwrap();
            json!({ "commands": parse_powershell_script_into_plain_commands(script) })
        }
        "ps_cmd" => {
            let cmd = str_vec(&v);
            json!({
                "extracted": extract_powershell_command(&cmd).map(|(a, b)| (a.to_string(), b.to_string())),
                "prefixed": prefix_powershell_script_with_utf8(&cmd),
                "plain": parse_powershell_command_into_plain_commands(&cmd),
                "shell_extracted": extract_shell_command(&cmd).map(|(a, b)| (a.to_string(), b.to_string())),
            })
        }
        "ps_tokenize" => {
            let s = v.as_str().unwrap();
            json!({ "tokens": tokenize_powershell_command(s) })
        }
        "shlex_join" => {
            let tokens = str_vec(&v);
            json!({ "joined": shlex_join(&tokens) })
        }
        "parse_command" => {
            let cmd = str_vec(&v);
            json!({ "parsed": parsed_to_json(parse_command(&cmd)) })
        }
        "parse_shell_script" => {
            let script = v.as_str().unwrap();
            json!({ "parsed": parsed_to_json(parse_shell_script(script)) })
        }
        "dangerous" => {
            let command = str_vec(&v["command"]);
            let platform = if v["platform"].as_str().unwrap() == "Windows" {
                DangerousCommandPlatform::Windows
            } else {
                DangerousCommandPlatform::Posix
            };
            json!({
                "match": match_name(dangerous_command_match_for_platform(&command, platform)),
                "ps_words": match_name(dangerous_powershell_words_match(&command, platform)),
                "ps_lit": match_name(dangerous_powershell_literal_words_match(&command)),
            })
        }
        "ps_independent" => {
            let script = v["script"].as_str().unwrap();
            let commands: Vec<Vec<String>> = v["commands"].as_array().unwrap().iter().map(str_vec).collect();
            json!({ "independent": powershell_commands_are_independent(script, &commands) })
        }
        "snapshot_script" => {
            let st = parse_shell_type(v["shell_type"].as_str().unwrap());
            let opts = SnapshotCaptureOptions {
                startup: if v["interactive"].as_bool().unwrap() {
                    SnapshotStartup::Interactive
                } else {
                    SnapshotStartup::NonInteractive
                },
                declarations: v["declarations"].as_bool().unwrap(),
                environment: v["environment"].as_bool().unwrap(),
            };
            let script = if v["source_mode"].as_bool().unwrap() {
                snapshot_source_capture_script(st, opts)
            } else {
                snapshot_capture_script(st, opts)
            };
            json!({ "script": script })
        }
        "posix_expand_fn" => {
            json!({ "fn": posix_env_path_expansion_function() })
        }
        "broker_exports" => {
            let env = str_map(&v["env"]);
            let remove = v["remove_copies"].as_bool().unwrap();
            json!({ "script": build_brokered_credential_exports(&env, remove) })
        }
        "snapshot_parse" => {
            let st = parse_shell_type(v["shell_type"].as_str().unwrap());
            let payload = v["payload"].as_str().unwrap();
            match CapturedSnapshot::parse(st, payload.as_bytes()) {
                Some(snap) => {
                    let policy = ShellEnvironmentPolicy::default();
                    json!({
                        "ok": true,
                        "state": snap.render_state(),
                        "script": snap.render_script(&policy),
                        "env_len": snap.environment.len(),
                        "startup_path": snap.startup_environment.as_ref().map(|s| s.path.as_ref()),
                    })
                }
                None => json!({ "ok": false }),
            }
        }
        "prepare_creds" => {
            let st = parse_shell_type(v["shell_type"].as_str().unwrap());
            let payload = v["payload"].as_str().unwrap();
            let Some(snap) = CapturedSnapshot::parse(st, payload.as_bytes()) else {
                return Ok(json!({ "ok": false }));
            };
            let original = str_map(&v["original"]);
            let restored = str_map(&v["restored"]);
            let configured = str_map(&v["configured"]);
            let discovered = str_map(&v["discovered"]);
            let allowed = str_map(&v["allowed"]);
            let brokered_keys = str_vec(&v["brokered_keys"]);
            let brokered_alias_keys = str_vec(&v["brokered_alias_keys"]);
            let allowed_brokered_keys = str_vec(&v["allowed_brokered_keys"]);
            let env = SnapshotCredentialEnvironment {
                original: &original,
                restored: &restored,
                configured: &configured,
                discovered: &discovered,
                allowed: &allowed,
                is_allowed_unset: &|_| false,
                brokered_keys: &brokered_keys,
                brokered_alias_keys: &brokered_alias_keys,
                allowed_brokered_keys: &allowed_brokered_keys,
            };
            let secret = v["secret"].as_str().unwrap().to_string();
            let dummy = v["dummy"].as_str().unwrap().to_string();
            match prepare_snapshot_credentials(&snap, env, |text| {
                if !secret.is_empty() && text.contains(&secret) {
                    *text = text.replace(&secret, &dummy);
                }
                true
            }) {
                Some(mut prep) => {
                    prep.rejected_alias_keys.sort();
                    json!({
                        "ok": true,
                        "script": prep.script,
                        "aliases": prep.aliases,
                        "rejected": prep.rejected_alias_keys,
                    })
                }
                None => json!({ "ok": false }),
            }
        }
        _ => panic!("unknown op: {op}"),
    })
}

fn main() {
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
