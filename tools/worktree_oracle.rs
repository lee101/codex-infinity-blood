use std::collections::HashMap;
use std::io::{self, BufRead, Write};
use std::path::{Path, PathBuf};

use codex_worktree::{CreateWorktree, WorktreeManager, WorktreeSettings, default_worktree_base};
use serde_json::{Value, json};

fn parse_desktop_map(val: &Value) -> Option<HashMap<String, Value>> {
    let obj = val.as_object()?;
    let mut map = HashMap::new();
    for (k, v) in obj {
        map.insert(k.clone(), v.clone());
    }
    Some(map)
}

fn settings_json(res: anyhow::Result<WorktreeSettings>) -> Value {
    match res {
        Ok(s) => json!({
            "ok": true,
            "root": s.root.to_string_lossy(),
            "autoCleanup": s.auto_cleanup_enabled,
            "keepCount": s.keep_count,
        }),
        Err(_) => json!({ "ok": false }),
    }
}

fn normalize_worktree(wt: &codex_worktree::ManagedWorktree, wt_root: &Path) -> Value {
    let rel = wt.root.strip_prefix(wt_root).ok();
    let bucket_ok = rel
        .and_then(|r| r.components().next())
        .and_then(|c| c.as_os_str().to_str())
        .is_some_and(|b| b.len() == 4 && b.bytes().all(|x| x.is_ascii_hexdigit()));
    let repo_name = wt
        .root
        .file_name()
        .map(|s| s.to_string_lossy().into_owned())
        .unwrap_or_default();
    let cwd_rel = wt
        .cwd
        .strip_prefix(&wt.root)
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_else(|_| "OUTSIDE".to_string());
    let wire = serde_json::to_value(wt).unwrap();
    let wire_keys: Vec<String> = {
        let mut keys: Vec<String> = wire
            .as_object()
            .unwrap()
            .keys()
            .cloned()
            .collect();
        keys.sort();
        keys
    };
    json!({
        "bucketOk": bucket_ok,
        "repoName": repo_name,
        "cwdRel": cwd_rel,
        "sourceRootName": wt.source_root.file_name().map(|s| s.to_string_lossy().into_owned()),
        "headShaLen": wt.head_sha.len(),
        "branch": wt.branch,
        "wireKeys": wire_keys,
    })
}

fn handle(op: &str, data: &Value) -> Value {
    match op {
        "settings_desktop" => {
            let home = PathBuf::from(data["home"].as_str().unwrap());
            let desktop = parse_desktop_map(&data["desktop"]);
            settings_json(WorktreeSettings::from_desktop_config(&home, desktop.as_ref()))
        }
        "settings_cli" => {
            let home = PathBuf::from(data["home"].as_str().unwrap());
            let desktop = parse_desktop_map(&data["desktop"]);
            settings_json(WorktreeSettings::for_cli(&home, desktop.as_ref()))
        }
        "default_base" => {
            let cwd = PathBuf::from(data["cwd"].as_str().unwrap());
            match default_worktree_base(&cwd) {
                Ok(b) => json!({ "ok": true, "base": b }),
                Err(_) => json!({ "ok": false }),
            }
        }
        "lifecycle" => {
            let wt_root = PathBuf::from(data["wt_root"].as_str().unwrap());
            let source_cwd = PathBuf::from(data["source_cwd"].as_str().unwrap());
            let base = data["base"].as_str().map(str::to_owned);
            let mgr = WorktreeManager::new(WorktreeSettings {
                root: wt_root.clone(),
                auto_cleanup_enabled: false,
                keep_count: 15,
            });
            let created = match mgr.create(&CreateWorktree {
                source_cwd: source_cwd.clone(),
                base,
            }) {
                Ok(wt) => wt,
                Err(_) => return json!({ "createOk": false }),
            };
            let listed = mgr.list(&source_cwd).unwrap_or_default();
            let owner0 = mgr.owner(&created.root).ok().flatten();
            let bind1 = mgr.bind_thread(&created.root, "thread-1").is_ok();
            let bind1_again = mgr.bind_thread(&created.root, "thread-1").is_ok();
            let owner1 = mgr.owner(&created.root).ok().flatten();
            let bind2 = mgr.bind_thread(&created.root, "thread-2").is_ok();
            let bind_empty = mgr.bind_thread(&created.root, "").is_ok();
            let rm_self = mgr.remove(&created.cwd, &created.root).is_ok();

            let ignored_refused = if let Some(ign) = data["ignored_file"].as_str() {
                let p = created.root.join(ign);
                let _ = std::fs::write(&p, b"ignored\n");
                let r = mgr.remove(&source_cwd, &created.root).is_ok();
                let _ = std::fs::remove_file(&p);
                !r
            } else {
                true
            };

            let rm_ok = mgr.remove(&source_cwd, &created.root).is_ok();
            let listed_after = mgr.list(&source_cwd).map(|v| v.len()).unwrap_or(99);
            json!({
                "createOk": true,
                "created": normalize_worktree(&created, &wt_root),
                "listedLen": listed.len(),
                "listedMatches": listed.first() == Some(&created),
                "owner0": owner0,
                "bind1": bind1,
                "bind1Again": bind1_again,
                "owner1": owner1,
                "bind2": bind2,
                "bindEmpty": bind_empty,
                "rmSelf": rm_self,
                "ignoredRefused": ignored_refused,
                "rmOk": rm_ok,
                "listedAfter": listed_after,
            })
        }
        "create_err" => {
            let wt_root = PathBuf::from(data["wt_root"].as_str().unwrap());
            let source_cwd = PathBuf::from(data["source_cwd"].as_str().unwrap());
            let base = data["base"].as_str().map(str::to_owned);
            let mgr = WorktreeManager::new(WorktreeSettings {
                root: wt_root,
                auto_cleanup_enabled: false,
                keep_count: 15,
            });
            let ok = mgr
                .create(&CreateWorktree { source_cwd, base })
                .is_ok();
            json!({ "ok": ok })
        }
        "owner_corrupt" => {
            let wt_root = PathBuf::from(data["wt_root"].as_str().unwrap());
            let source_cwd = PathBuf::from(data["source_cwd"].as_str().unwrap());
            let payload = data["payload"].as_str().unwrap();
            let mgr = WorktreeManager::new(WorktreeSettings {
                root: wt_root,
                auto_cleanup_enabled: false,
                keep_count: 15,
            });
            let created = mgr
                .create(&CreateWorktree {
                    source_cwd: source_cwd.clone(),
                    base: None,
                })
                .unwrap();
            let out = std::process::Command::new("git")
                .current_dir(&created.root)
                .args(["rev-parse", "--git-path", "codex-thread.json"])
                .output()
                .unwrap();
            let rel = String::from_utf8(out.stdout).unwrap();
            let meta_path = created.root.join(rel.trim());
            std::fs::write(&meta_path, payload).unwrap();
            let res = mgr.owner(&created.root);
            let _ = std::fs::remove_file(&meta_path);
            let _ = mgr.remove(&source_cwd, &created.root);
            match res {
                Ok(v) => json!({ "ok": true, "owner": v }),
                Err(_) => json!({ "ok": false }),
            }
        }
        "isolation" => {
            let wt_root = PathBuf::from(data["wt_root"].as_str().unwrap());
            let source_cwd = PathBuf::from(data["source_cwd"].as_str().unwrap());
            let marker_hook = PathBuf::from(data["marker_hook"].as_str().unwrap());
            let marker_fsm = PathBuf::from(data["marker_fsm"].as_str().unwrap());
            let marker_filt = PathBuf::from(data["marker_filt"].as_str().unwrap());
            let mgr = WorktreeManager::new(WorktreeSettings {
                root: wt_root,
                auto_cleanup_enabled: false,
                keep_count: 15,
            });
            let created = mgr
                .create(&CreateWorktree {
                    source_cwd: source_cwd.clone(),
                    base: None,
                })
                .unwrap();
            let tracked = std::fs::read_to_string(created.root.join("tracked.txt")).unwrap_or_default();
            let _ = mgr.remove(&source_cwd, &created.root);
            json!({
                "hookRan": marker_hook.exists(),
                "fsmRan": marker_fsm.exists(),
                "filtRan": marker_filt.exists(),
                "tracked": tracked,
            })
        }
        other => panic!("unknown op {other}"),
    }
}

fn main() {
    let stdin = io::stdin();
    let mut stdout = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let (op, rest) = line.split_once(' ').unwrap();
        let data: Value = serde_json::from_str(rest).unwrap();
        let out = handle(op, &data);
        writeln!(stdout, "{out}").unwrap();
    }
    stdout.flush().unwrap();
}
