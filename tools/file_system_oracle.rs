use codex_file_system::*;
use codex_protocol::config_types::WindowsSandboxLevel;
use codex_utils_path_uri::PathUri;
use serde_json::{Value, json};
use std::path::Path;

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "constants" => json!([
            FILE_READ_CHUNK_SIZE,
            FILE_WRITE_CHUNK_SIZE,
            MAX_WALK_DEPTH,
            MAX_WALK_DIRECTORIES,
            MAX_WALK_ENTRIES,
            MAX_WALK_RESPONSE_BYTES,
            WALK_RESPONSE_ITEM_OVERHEAD_BYTES,
            MAX_METADATA_BATCH_PROBES,
            MAX_METADATA_BATCH_BYTES
        ]),
        "metadata" => {
            let value: FileMetadata = serde_json::from_str(data)?;
            serde_json::to_value(&value)?
        }
        "walk_options" => {
            let value: WalkOptions = serde_json::from_str(data)?;
            serde_json::to_value(&value)?
        }
        "walk_outcome" => {
            let value: WalkOutcome = serde_json::from_str(data)?;
            serde_json::to_value(&value)?
        }
        "exec_profile" => {
            let value: ExecPermissionProfile = serde_json::from_str(data)?;
            let round: ExecPermissionProfile =
                codex_protocol::models::PermissionProfile::from(value.clone()).into();
            json!([value, round == value])
        }
        "windows_selection" => {
            let level: WindowsSandboxLevel = serde_json::from_str(data)?;
            serde_json::to_value(WindowsSandboxSelection::from(level))?
        }
        "sandbox_context" => {
            let ctx: FileSystemSandboxContext = serde_json::from_str(data)?;
            let wire = WireFileSystemSandboxContext::from(ctx.clone());
            let wire_cwd = wire.cwd().cloned();
            let requires_cwd = wire.requires_cwd();
            let wire_json = serde_json::to_value(&wire)?;
            let wire_back: WireFileSystemSandboxContext =
                serde_json::from_value(wire_json.clone())?;
            let resolved_cwd = wire_back.cwd().cloned().unwrap_or_else(|| ctx.cwd.clone());
            let rebuilt = wire_back.into_context(resolved_cwd);
            let valid_host = ctx.validate_file_system_paths_for_current_host().is_ok();
            json!([
                ctx,
                ctx.should_read_from_sandbox(),
                ctx.should_write_into_sandbox(),
                ctx.windows_sandbox_is_requested(),
                valid_host,
                wire_json,
                wire_cwd,
                requires_cwd,
                rebuilt == ctx
            ])
        }
        "wire_context" => {
            let (wire_val, fallback_cwd): (Value, PathUri) = serde_json::from_str(data)?;
            let wire: WireFileSystemSandboxContext = serde_json::from_value(wire_val)?;
            let cwd = wire.cwd().cloned();
            let req = wire.requires_cwd();
            let ctx = wire.into_context(cwd.clone().unwrap_or(fallback_cwd));
            json!([cwd, req, ctx])
        }
        "batch_fits" => {
            let paths: Vec<PathUri> = serde_json::from_str(data)?;
            json!(metadata_batch_fits(&paths))
        }
        "is_nfs" => {
            let path: String = serde_json::from_str(data)?;
            match is_nfs(Path::new(&path)) {
                Ok(v) => json!(["ok", v]),
                Err(_) => json!(["err"]),
            }
        }
        _ => panic!("unknown operation"),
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
