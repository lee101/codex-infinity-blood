use codex_file_system::*;
use codex_git_utils::*;
use codex_utils_absolute_path::AbsolutePathBuf;
use codex_utils_path_uri::PathUri;
use serde_json::{Value, json};
use std::collections::VecDeque;
use std::future::Future;
use std::io;
use std::path::{Path, PathBuf};

struct LocalFs;

impl ExecutorFileSystem for LocalFs {
    fn canonicalize<'a>(
        &'a self,
        path: &'a PathUri,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, PathUri> {
        Box::pin(async move {
            let abs = path
                .to_abs_path()
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidInput, e.to_string()))?;
            let canon = abs.canonicalize()?;
            Ok(PathUri::from_abs_path(&canon))
        })
    }

    fn read_file<'a>(
        &'a self,
        path: &'a PathUri,
        _options: ReadFileOptions,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, Vec<u8>> {
        Box::pin(async move {
            let abs = path
                .to_abs_path()
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidInput, e.to_string()))?;
            std::fs::read(abs.as_path())
        })
    }

    fn read_file_stream<'a>(
        &'a self,
        _path: &'a PathUri,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, FileSystemReadStream> {
        Box::pin(async { Err(io::Error::from(io::ErrorKind::Unsupported)) })
    }

    fn write_file<'a>(
        &'a self,
        _path: &'a PathUri,
        _contents: Vec<u8>,
        _options: WriteFileOptions,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, ()> {
        Box::pin(async { Err(io::Error::from(io::ErrorKind::Unsupported)) })
    }

    fn create_directory<'a>(
        &'a self,
        _path: &'a PathUri,
        _options: CreateDirectoryOptions,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, ()> {
        Box::pin(async { Err(io::Error::from(io::ErrorKind::Unsupported)) })
    }

    fn get_metadata<'a>(
        &'a self,
        path: &'a PathUri,
        _options: GetMetadataOptions,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, FileMetadata> {
        Box::pin(async move {
            let abs = path
                .to_abs_path()
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidInput, e.to_string()))?;
            let lmeta = std::fs::symlink_metadata(abs.as_path())?;
            let is_symlink = lmeta.file_type().is_symlink();
            let meta = if is_symlink {
                std::fs::metadata(abs.as_path()).unwrap_or(lmeta)
            } else {
                lmeta
            };
            Ok(FileMetadata {
                is_directory: meta.is_dir(),
                is_file: meta.is_file(),
                is_symlink,
                size: meta.len(),
                created_at_ms: 0,
                modified_at_ms: 0,
            })
        })
    }

    fn read_directory<'a>(
        &'a self,
        _path: &'a PathUri,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, Vec<ReadDirectoryEntry>> {
        Box::pin(async { Err(io::Error::from(io::ErrorKind::Unsupported)) })
    }

    fn walk<'a>(
        &'a self,
        _path: &'a PathUri,
        _options: WalkOptions,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, WalkOutcome> {
        Box::pin(async { Err(io::Error::from(io::ErrorKind::Unsupported)) })
    }

    fn remove<'a>(
        &'a self,
        _path: &'a PathUri,
        _options: RemoveOptions,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, ()> {
        Box::pin(async { Err(io::Error::from(io::ErrorKind::Unsupported)) })
    }

    fn copy<'a>(
        &'a self,
        _source_path: &'a PathUri,
        _destination_path: &'a PathUri,
        _options: CopyOptions,
        _sandbox: Option<&'a FileSystemSandboxContext>,
    ) -> ExecutorFileSystemFuture<'a, ()> {
        Box::pin(async { Err(io::Error::from(io::ErrorKind::Unsupported)) })
    }
}

struct FakeProbeRunner {
    responses: VecDeque<(Vec<String>, Option<Vec<u8>>)>,
}

impl FsmonitorProbeRunner for FakeProbeRunner {
    fn run_probe(&mut self, args: &[&str]) -> impl Future<Output = Option<Vec<u8>>> + Send {
        let out = if let Some((expected, output)) = self.responses.pop_front() {
            let expected_refs: Vec<&str> = expected.iter().map(String::as_str).collect();
            if args == expected_refs.as_slice() {
                output
            } else {
                None
            }
        } else {
            None
        };
        std::future::ready(out)
    }
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> io::Result<()> {
    std::fs::create_dir_all(dst)?;
    for entry in std::fs::read_dir(src)? {
        let entry = entry?;
        let ft = entry.file_type()?;
        let to = dst.join(entry.file_name());
        if ft.is_dir() {
            copy_dir_recursive(&entry.path(), &to)?;
        } else if ft.is_file() {
            std::fs::copy(entry.path(), to)?;
        } else if ft.is_symlink() {
            #[cfg(unix)]
            {
                let target = std::fs::read_link(entry.path())?;
                std::os::unix::fs::symlink(target, to)?;
            }
        }
    }
    Ok(())
}

fn run(rt: &tokio::runtime::Runtime, op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "decode_git_path" => {
            let s: String = serde_json::from_str(data)?;
            json!(decode_git_path(&s))
        }
        "git_config_override_env" => {
            let pairs: Vec<(String, String)> = serde_json::from_str(data)?;
            json!(git_config_override_env(pairs))
        }
        "canonicalize_git_remote_url" => {
            let s: String = serde_json::from_str(data)?;
            json!(canonicalize_git_remote_url(&s))
        }
        "extract_paths_from_patch" => {
            let diff: String = serde_json::from_str(data)?;
            json!(extract_paths_from_patch(&diff))
        }
        "parse_git_apply_output" => {
            let (stdout, stderr): (String, String) = serde_json::from_str(data)?;
            let (a, s, c) = parse_git_apply_output(&stdout, &stderr);
            json!([a, s, c])
        }
        "fsmonitor" => {
            let items: Vec<(Vec<String>, Option<Vec<u8>>)> = serde_json::from_str(data)?;
            let mut runner = FakeProbeRunner {
                responses: items.into(),
            };
            let res = rt.block_on(detect_fsmonitor_override(&mut runner));
            json!([res.git_config_arg(), runner.responses.len()])
        }
        "get_git_repo_root" => {
            let p: String = serde_json::from_str(data)?;
            json!(get_git_repo_root(Path::new(&p)).map(|pb| pb.to_string_lossy().into_owned()))
        }
        "get_head_state" => {
            let p: String = serde_json::from_str(data)?;
            match rt.block_on(get_head_state(Path::new(&p))) {
                GitHeadState::Commit(sha) => json!(["commit", sha.0]),
                GitHeadState::Missing => json!(["missing", null]),
                GitHeadState::Unavailable => json!(["unavailable", null]),
            }
        }
        "get_head_commit_hash" => {
            let p: String = serde_json::from_str(data)?;
            json!(rt.block_on(get_head_commit_hash(Path::new(&p))).map(|s| s.0))
        }
        "collect_git_info" => {
            let p: String = serde_json::from_str(data)?;
            json!(rt.block_on(collect_git_info(Path::new(&p))))
        }
        "get_git_origin_url" => {
            let p: String = serde_json::from_str(data)?;
            json!(rt.block_on(get_git_origin_url(Path::new(&p))).map(|u| u.as_str().to_owned()))
        }
        "get_git_remote_urls" => {
            let p: String = serde_json::from_str(data)?;
            let out = rt.block_on(get_git_remote_urls(Path::new(&p))).map(|m| {
                m.into_iter()
                    .map(|(k, v)| (k, v.as_str().to_owned()))
                    .collect::<Vec<_>>()
            });
            json!(out)
        }
        "get_git_remote_urls_assume_git_repo" => {
            let p: String = serde_json::from_str(data)?;
            let out = rt.block_on(get_git_remote_urls_assume_git_repo(Path::new(&p))).map(|m| {
                m.into_iter()
                    .map(|(k, v)| (k, v.as_str().to_owned()))
                    .collect::<Vec<_>>()
            });
            json!(out)
        }
        "current_branch_name" => {
            let p: String = serde_json::from_str(data)?;
            json!(rt.block_on(current_branch_name(Path::new(&p))))
        }
        "default_branch_name" => {
            let p: String = serde_json::from_str(data)?;
            json!(rt.block_on(default_branch_name(Path::new(&p))))
        }
        "local_git_branches" => {
            let p: String = serde_json::from_str(data)?;
            json!(rt.block_on(local_git_branches(Path::new(&p))))
        }
        "recent_commits" => {
            let (p, limit): (String, usize) = serde_json::from_str(data)?;
            json!(rt.block_on(recent_commits(Path::new(&p), limit)))
        }
        "merge_base_with_head" => {
            let (p, branch): (String, String) = serde_json::from_str(data)?;
            match merge_base_with_head(Path::new(&p), &branch) {
                Ok(v) => json!(["ok", v]),
                Err(GitToolingError::NotAGitRepository { .. }) => json!(["err", "not_a_git_repo"]),
                Err(_) => json!(["err", "other"]),
            }
        }
        "git_diff_to_remote" => {
            let p: String = serde_json::from_str(data)?;
            json!(rt.block_on(git_diff_to_remote(Path::new(&p))))
        }
        "get_worktree_status_in_repo" => {
            let (cwd, root): (String, String) = serde_json::from_str(data)?;
            let out = rt
                .block_on(get_worktree_status_in_repo(Path::new(&cwd), Path::new(&root)))
                .map(|s| json!({"head_commit_hash": s.head_commit_hash.map(|h| h.0), "has_changes": s.has_changes}));
            json!(out)
        }
        "get_has_changes_in_repo" => {
            let (cwd, root): (String, String) = serde_json::from_str(data)?;
            json!(rt.block_on(get_has_changes_in_repo(Path::new(&cwd), Path::new(&root))))
        }
        "probe_worktree_changes" => {
            let (cwd, root): (String, String) = serde_json::from_str(data)?;
            let out = rt
                .block_on(probe_worktree_changes(Path::new(&cwd), Path::new(&root)))
                .map(|(r, s)| {
                    json!([
                        r.to_string_lossy(),
                        {"head_commit_hash": s.head_commit_hash.map(|h| h.0), "has_changes": s.has_changes}
                    ])
                });
            json!(out)
        }
        "repository_identity" => {
            let p: String = serde_json::from_str(data)?;
            let out = repository_identity(Path::new(&p)).map(|id| {
                json!([
                    id.common_dir.display().to_string(),
                    id.relative_cwd.to_string_lossy(),
                    id.primary_root.display().to_string()
                ])
            });
            json!(out)
        }
        "linked_worktree_cwds" => {
            let p: String = serde_json::from_str(data)?;
            let out = linked_worktree_cwds(Path::new(&p)).map(|v| {
                v.into_iter()
                    .map(|pb| pb.to_string_lossy().into_owned())
                    .collect::<Vec<_>>()
            });
            json!(out)
        }
        "trust_check" => {
            let p: String = serde_json::from_str(data)?;
            let abs = AbsolutePathBuf::from_absolute_path_checked(PathBuf::from(&p)).unwrap();
            let uri = PathUri::from_abs_path(&abs);
            let fs = LocalFs;
            let ck = rt.block_on(discover_git_checkout(&fs, &abs)).map(|c| {
                json!([
                    c.root.display().to_string(),
                    c.trust_root.map(|r| r.display().to_string())
                ])
            });
            let tr = rt
                .block_on(resolve_root_git_project_for_trust(&fs, &abs))
                .map(|r| r.display().to_string());
            let tru = rt
                .block_on(resolve_root_git_project_uri_for_trust(&fs, &uri))
                .map(|u| u.to_string());
            json!([ck, tr, tru])
        }
        "apply_patch_isolated" => {
            let (seed_dir, diff, revert, preflight, check_file): (
                String,
                String,
                bool,
                bool,
                String,
            ) = serde_json::from_str(data)?;
            let tmp = tempfile::tempdir().unwrap();
            copy_dir_recursive(Path::new(&seed_dir), tmp.path()).unwrap();
            let req = ApplyGitRequest {
                cwd: tmp.path().to_path_buf(),
                diff,
                revert,
                preflight,
            };
            let res = apply_git_patch(&req).unwrap();
            let file_content = std::fs::read_to_string(tmp.path().join(&check_file)).ok();
            json!([
                res.exit_code == 0,
                res.applied_paths,
                res.skipped_paths,
                res.conflicted_paths,
                res.cmd_for_log.contains("--check"),
                file_content
            ])
        }
        "baseline_roundtrip" => {
            let (initial, edits, deletes, chmod_exec, recover_unversioned): (
                Vec<(String, String)>,
                Vec<(String, String)>,
                Vec<String>,
                Vec<String>,
                bool,
            ) = serde_json::from_str(data)?;
            let tmp = tempfile::tempdir().unwrap();
            let root = tmp.path().join("repo");
            std::fs::create_dir_all(&root).unwrap();
            for (rel, body) in &initial {
                let p = root.join(rel);
                if let Some(parent) = p.parent() {
                    std::fs::create_dir_all(parent).unwrap();
                }
                std::fs::write(&p, body).unwrap();
            }
            rt.block_on(reset_git_repository(&root)).unwrap();
            let clean = rt.block_on(diff_since_latest_init(&root)).unwrap();
            if recover_unversioned {
                let _ = std::fs::remove_file(root.join(".git/codex-baseline-version"));
                rt.block_on(ensure_git_baseline_repository(&root)).unwrap();
            }
            for (rel, body) in &edits {
                let p = root.join(rel);
                if let Some(parent) = p.parent() {
                    std::fs::create_dir_all(parent).unwrap();
                }
                std::fs::write(&p, body).unwrap();
            }
            for rel in &deletes {
                let _ = std::fs::remove_file(root.join(rel));
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                for rel in &chmod_exec {
                    let p = root.join(rel);
                    let mut perms = std::fs::metadata(&p).unwrap().permissions();
                    perms.set_mode(perms.mode() | 0o111);
                    std::fs::set_permissions(&p, perms).unwrap();
                }
            }
            let diff = rt.block_on(diff_since_latest_init(&root)).unwrap();
            let changes: Vec<_> = diff
                .changes
                .iter()
                .map(|c| json!([c.status.label(), c.path]))
                .collect();
            json!([clean.has_changes(), diff.has_changes(), changes, diff.unified_diff])
        }
        _ => panic!("unknown op: {op}"),
    })
}

fn main() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(&rt, op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
