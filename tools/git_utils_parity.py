"""Compare codex-git-utils against Rust codex-git-utils across pure and live Git operations."""

import os
import subprocess
import tempfile
from pathlib import Path
import sys

from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def _git(cwd: Path, *args: str):
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(cwd),
        "LANG": "C",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    subprocess.run(
        [
            "git",
            "-c", "user.name=Codex Parity",
            "-c", "user.email=parity@example.com",
            "-c", "commit.gpgsign=false",
            "-c", "core.autocrlf=false",
            "-c", "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=cwd,
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def build_fixtures(root: Path) -> dict:
    fx = {}

    # 1. Non-repo directory
    non_repo = root / "non_repo"
    non_repo.mkdir()
    fx["non_repo"] = str(non_repo)

    # 2. Unborn repo with credential-bearing insteadOf rewrite
    unborn = root / "unborn"
    unborn.mkdir()
    _git(unborn, "init", "-q", "-b", "main")
    _git(unborn, "config", "url.https://alice:secret@example.invalid/.insteadOf", "https://short.invalid/")
    _git(unborn, "remote", "add", "origin", "https://short.invalid/org/repo.git")
    fx["unborn"] = str(unborn)

    # 3. Main multi-branch repo with remote refs, dirty tracked + untracked files, and complex remotes
    repo = root / "repo"
    (repo / "nested").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "base.txt").write_text("base\n")
    _git(repo, "add", "base.txt")
    _git(repo, "commit", "-q", "-m", "base commit")
    _git(repo, "config", "url.https://alice:secret@example.invalid/.insteadOf", "short:")
    _git(repo, "remote", "add", "origin", "short:org/repo.git")
    _git(repo, "remote", "add", "upstream", "git@github.com:OpenAI/upstream.git")
    _git(repo, "config", "remote.local.url", "/a repo (fetch) [archive]")
    _git(repo, "config", "remote.reset.url", "https://old.invalid/repo")
    _git(repo, "config", "--add", "remote.reset.url", "")
    _git(repo, "config", "remote.bad.url", "https://alice:secret@[invalid")
    _git(repo, "update-ref", "refs/remotes/origin/release/stable", "HEAD")
    _git(repo, "remote", "set-head", "origin", "release/stable")

    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "feature.txt").write_text("feature line\n")
    _git(repo, "add", "feature.txt")
    _git(repo, "commit", "-q", "-m", "feature commit")

    _git(repo, "checkout", "-q", "main")
    (repo / "main.txt").write_text("main line\n")
    _git(repo, "add", "main.txt")
    _git(repo, "commit", "-q", "-m", "main commit")

    _git(repo, "checkout", "-q", "feature")
    _git(repo, "branch", "alpha")
    _git(repo, "branch", "zeta")

    fx["repo"] = str(repo)
    fx["repo_nested"] = str(repo / "nested")
    fx["repo_file"] = str(repo / "base.txt")

    # 4. Dirty repo for status / probe / diff_to_remote
    dirty = root / "dirty"
    dirty.mkdir()
    _git(dirty, "init", "-q", "-b", "main")
    (dirty / "tracked.txt").write_text("before\n")
    _git(dirty, "add", "tracked.txt")
    _git(dirty, "commit", "-q", "-m", "seed")
    _git(dirty, "remote", "add", "origin", "https://example.invalid/dirty.git")
    _git(dirty, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(dirty, "remote", "set-head", "origin", "main")
    (dirty / "tracked.txt").write_text("after\n")
    (dirty / "-dash.txt").write_text("leading dash\n")
    (dirty / "[recent]").mkdir()
    (dirty / "[recent]" / "leaf.txt").write_text("untracked\n")
    (dirty / "clean_sub").mkdir()
    fx["dirty"] = str(dirty)
    fx["dirty_sub"] = str(dirty / "clean_sub")

    # 5. Detached HEAD repo
    detached = root / "detached"
    detached.mkdir()
    _git(detached, "init", "-q", "-b", "main")
    (detached / "f.txt").write_text("hello\n")
    _git(detached, "add", "f.txt")
    _git(detached, "commit", "-q", "-m", "first")
    _git(detached, "checkout", "--detach", "-q")
    fx["detached"] = str(detached)

    # 6. Worktree + symlink alias + broken gitfile layout
    wt_primary = root / "wt_primary"
    wt_linked = root / "wt_linked"
    wt_broken = root / "wt_broken"
    admin = wt_primary / ".git" / "worktrees" / "wt_linked"
    (wt_primary / "sub").mkdir(parents=True)
    (wt_linked / "sub").mkdir(parents=True)
    admin.mkdir(parents=True)
    wt_broken.mkdir()
    (wt_primary / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (admin / "commondir").write_text("../..\n")
    (admin / "gitdir").write_text(f"{wt_linked / '.git'}\n")
    (wt_linked / ".git").write_text(f"gitdir: {admin}\n")
    (wt_broken / ".git").write_text("gitdir: /nonexistent/worktree\n")
    wt_alias = root / "wt_alias"
    os.symlink(wt_primary, wt_alias)
    fx["wt_primary_sub"] = str(wt_primary / "sub")
    fx["wt_linked_sub"] = str(wt_linked / "sub")
    fx["wt_alias_sub"] = str(wt_alias / "sub")
    fx["wt_broken"] = str(wt_broken)

    # 7. Seed repo for isolated apply_git_patch tests
    apply_seed = root / "apply_seed"
    apply_seed.mkdir()
    _git(apply_seed, "init", "-q", "-b", "main")
    (apply_seed / "file.txt").write_text("line1\norig\nline3\n")
    _git(apply_seed, "add", "file.txt")
    _git(apply_seed, "commit", "-q", "-m", "seed")
    fx["apply_seed"] = str(apply_seed)

    return fx


def cases(fx: dict):
    # 1. decode_git_path
    for s in [
        "plain/path.txt",
        "dir with spaces/file.rs",
        '"hello\\tworld.txt"',
        '"a\\nb\\rc\\"d\\\\e"',
        '"bell\\a\\b\\f\\v"',
        '"caf\\303\\251.txt"',
        '"check\\342\\234\\223.txt"',
        '"\\377"',
        '"\\300\\200"',
        '"\\400"',
        '"\\12"',
        '"unterminated',
        '"ok"trailing',
        '"bad\\xescape"',
        '"\\177"',
        '"\\001\\002"',
        "",
        '""',
    ]:
        yield "decode_git_path", s

    # 2. git_config_override_env
    yield "git_config_override_env", []
    yield "git_config_override_env", [["user.name", "Codex"]]
    yield "git_config_override_env", [
        ["url.https://example.invalid/.insteadOf", "short="],
        ["core.hooksPath", "/dev/null"],
        ["safe.bareRepository", "explicit"],
    ]

    # 3. canonicalize_git_remote_url
    for url in [
        "git@github.com:OpenAI/Codex.git",
        "ssh://git@github.com/openai/codex.git",
        "ssh://git@github.com:22/OpenAI/Codex.git",
        "https://github.com/openai/codex.git",
        "https://github.com:443/openai/codex.git",
        "https://token@github.com/openai/codex/",
        "http://github.com:80/OpenAI/Codex?foo=bar#frag",
        "git://github.com:9418/OpenAI/Codex.git",
        "github.com/OpenAI/Codex.git",
        "git@ghe.company.com:Org/Repo.git",
        "ssh://git@ghe.company.com:2222/Org/Repo.git",
        "https://gitlab.com/group/sub/project.git",
        "",
        "file:///tmp/repo",
        "ftp://github.com/openai/codex.git",
        "github.com/openai",
        "/tmp/repo",
        "github.com/../repo",
        "github.com/owner/.",
    ]:
        yield "canonicalize_git_remote_url", url

    # 4. extract_paths_from_patch
    for diff in [
        "",
        "diff --git a/foo.txt b/foo.txt\n--- a/foo.txt\n+++ b/foo.txt\n",
        'diff --git "a/hello world.txt" "b/hello world.txt"\nnew file mode 100644\n',
        'diff --git "a/hello\\tworld.txt" "b/hello\\tworld.txt"\n',
        "diff --git a/dev/null b/ok.txt\n",
        "diff --git a/old.txt b/new.txt\nrename from old.txt\nrename to new.txt\n",
        "diff --git a/b.txt b/b.txt\n\ndiff --git a/a.txt b/a.txt\n",
    ]:
        yield "extract_paths_from_patch", diff

    # 5. parse_git_apply_output
    for stdout, stderr in [
        ("", ""),
        ("", 'error: patch failed: "hello\\tworld.txt":1\n'),
        ("Applied patch to a.txt cleanly.\n", ""),
        ("Applied patch b.txt cleanly\n", ""),
        ("", "Applied patch to c.txt with conflicts.\n"),
        ("", "Applying patch d.txt with 2 rejects...\n"),
        ("U e.txt\n", ""),
        ("", "error: f.txt: patch does not apply\n"),
        ("", "Checking patch g.txt...\nFalling back to three-way merge...\nFailed to perform three-way merge...\n"),
        ("", "Checking patch h.txt...\nerror: repository lacks the necessary blob to perform 3-way merge.\n"),
        ("", "error: i.txt: does not match index\n"),
        ("", "error: j.txt: does not exist in index\n"),
        ("", "error: k.txt already exists in working directory\n"),
        ("", "error: l.txt already exists in the working directory\n"),
        ("", "error: path m.txt has been renamed/deleted\n"),
        ("", "error: cannot apply binary patch to 'n.bin' without full index line\n"),
        ("", "error: binary patch does not apply to 'o.bin'\n"),
        ("", "error: binary patch to 'p.bin' creates incorrect result (blah)\n"),
        ("", "error: cannot read the current contents of 'q.bin'\n"),
        ("", "Skipped patch 'r.txt'.\n"),
        ("", "warning: Cannot merge binary files: s.png (ours vs. theirs)\n"),
        ("", "error: patch failed: f2.txt File exists\n"),
        ("", "ERROR: PATCH FAILED: Foo.txt:42\n"),
        ("APPLIED PATCH TO Upper.txt CLEANLY\n", ""),
        (
            "Applied patch to x.txt cleanly.\n",
            "Checking patch x.txt...\nApplied patch to x.txt with conflicts.\nSkipped patch 'y.txt'.\n",
        ),
    ]:
        yield "parse_git_apply_output", [stdout, stderr]

    # 6. fsmonitor (all 8 cases from fsmonitor_tests.rs)
    cfg = ["config", "--null", "--get", "core.fsmonitor"]
    cap = ["version", "--build-options"]
    def typed(v):
        return ["config", "--null", "--type=bool", "--fixed-value", "--get", "core.fsmonitor", v]
    for probes in [
        [[cfg, None]],
        [[cfg, list(b"/tmp/fsmonitor-helper\0")], [typed("/tmp/fsmonitor-helper"), None]],
        [[cfg, list(b"OFF\0")]],
        [[cfg, list(b"yes\0")], [cap, list(b"")]],
        [[cfg, list(b"On\0")], [cap, list(b"feature: fsmonitor--daemon\n")]],
        [[cfg, list(b"2k\0")], [typed("2k"), list(b"true\0")], [cap, list(b"feature: fsmonitor--daemon\n")]],
        [[cfg, list(b"\0")], [typed(""), list(b"true\0")], [cap, list(b"feature: fsmonitor--daemon\n")]],
        [[cfg, list(b"\0")], [typed(""), list(b"false\0")]],
    ]:
        yield "fsmonitor", probes

    # 7. Live Git discovery, HEAD, info, remotes, branches, commits
    for p in [fx["non_repo"], fx["unborn"], fx["repo"], fx["repo_nested"], fx["repo_file"], fx["detached"]]:
        yield "get_git_repo_root", p
    for p in [fx["non_repo"], fx["unborn"], fx["repo"], fx["detached"]]:
        yield "get_head_state", p
        yield "get_head_commit_hash", p
        yield "collect_git_info", p
        yield "get_git_origin_url", p
        yield "get_git_remote_urls", p
        yield "current_branch_name", p
        yield "default_branch_name", p
        yield "local_git_branches", p
    for p in [fx["unborn"], fx["repo"]]:
        yield "get_git_remote_urls_assume_git_repo", p
    for p, lim in [(fx["non_repo"], 5), (fx["repo"], 0), (fx["repo"], 1), (fx["repo"], 5)]:
        yield "recent_commits", [p, lim]

    # 8. merge_base_with_head
    for p, br in [
        (fx["non_repo"], "main"),
        (fx["unborn"], "main"),
        (fx["repo"], "main"),
        (fx["repo"], "missing-branch"),
    ]:
        yield "merge_base_with_head", [p, br]

    # 9. git_diff_to_remote
    for p in [fx["non_repo"], fx["repo"], fx["dirty"]]:
        yield "git_diff_to_remote", p

    # 10. status & probe_worktree_changes
    for cwd, root in [
        (fx["repo"], fx["repo"]),
        (fx["dirty"], fx["dirty"]),
        (fx["dirty_sub"], fx["dirty"]),
        (fx["non_repo"], fx["non_repo"]),
    ]:
        yield "get_worktree_status_in_repo", [cwd, root]
        yield "get_has_changes_in_repo", [cwd, root]
        yield "probe_worktree_changes", [cwd, root]

    # 11. worktree identity & linked_worktree_cwds
    for p in [fx["non_repo"], fx["wt_primary_sub"], fx["wt_linked_sub"], fx["wt_alias_sub"], fx["wt_broken"]]:
        yield "repository_identity", p
        yield "linked_worktree_cwds", p

    # 12. trust resolution
    for p in [fx["non_repo"], fx["wt_primary_sub"], fx["wt_linked_sub"], fx["wt_broken"]]:
        yield "trust_check", p

    # 13. apply_git_patch (isolated scratch copies)
    add_diff = "diff --git a/hello.txt b/hello.txt\nnew file mode 100644\n--- /dev/null\n+++ b/hello.txt\n@@ -0,0 +1,2 @@\n+hello\n+world\n"
    mod_diff = "diff --git a/file.txt b/file.txt\n--- a/file.txt\n+++ b/file.txt\n@@ -1,3 +1,3 @@\n line1\n-orig\n+UPDATED\n line3\n"
    bad_diff = "diff --git a/ghost.txt b/ghost.txt\n--- a/ghost.txt\n+++ b/ghost.txt\n@@ -1,1 +1,1 @@\n-old\n+new\n"
    yield "apply_patch_isolated", [fx["apply_seed"], add_diff, False, False, "hello.txt"]
    yield "apply_patch_isolated", [fx["apply_seed"], add_diff, False, True, "hello.txt"]
    yield "apply_patch_isolated", [fx["apply_seed"], mod_diff, False, False, "file.txt"]
    yield "apply_patch_isolated", [fx["apply_seed"], bad_diff, False, True, "ghost.txt"]

    # 14. baseline (reset + diff + unified_diff + mode change + recovery)
    yield "baseline_roundtrip", [
        [["MEMORY.md", "line1\nold\nline3\n"], ["sub/del.md", "gone\n"]],
        [["MEMORY.md", "line1\nnew\nline3\n"], ["added.md", "hello\nworld\n"]],
        ["sub/del.md"],
        [],
        False,
    ]
    yield "baseline_roundtrip", [
        [["MEMORY.md", "no trailing newline"]],
        [["MEMORY.md", "updated no newline"]],
        [],
        [],
        False,
    ]
    yield "baseline_roundtrip", [
        [["script.sh", "#!/bin/sh\necho hi\n"]],
        [],
        [],
        ["script.sh"],
        False,
    ]
    # Multi-hunk diff (> 6 unchanged context lines separating two edits)
    before_multi = "".join(f"line{i}\n" for i in range(1, 21))
    after_multi = "".join(
        f"EDIT{i}\n" if i in (2, 18) else f"line{i}\n" for i in range(1, 21)
    )
    yield "baseline_roundtrip", [
        [["multi.txt", before_multi]],
        [["multi.txt", after_multi]],
        [],
        [],
        False,
    ]
    yield "baseline_roundtrip", [
        [["MEMORY.md", "before\n"]],
        [["MEMORY.md", "pending\n"]],
        [],
        [],
        True,
    ]


if __name__ == "__main__":
    root, compiler = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="git-utils-fx-") as fx_tmp:
        fx = build_fixtures(Path(fx_tmp).resolve())
        rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases(fx)))
        if not rows:
            raise ValueError("No git_utils parity inputs")
        with tempfile.TemporaryDirectory(prefix="git-utils-stage-") as stage_tmp:
            stage = Path(stage_tmp).resolve()
            oracle = stage / "reference"
            compile_oracle(
                root,
                ["codex-git-utils", "codex-plugin-host"],
                Path(__file__).resolve().with_name("git_utils_oracle.rs"),
                oracle,
                extra=(
                    "serde_json",
                    "tokio",
                    "tempfile",
                    "codex-file-system",
                    "codex-utils-absolute-path",
                    "codex-utils-path-uri",
                ),
            )
            blood = build_consumer(
                stage / "client",
                compiler,
                "git_utils_consumer.blood.in",
                "codex_git_utils",
                "codex_file_system",
                "codex_protocol",
                "codex_utils_absolute_path",
                "codex_utils_path_uri",
            )
            env = dict(HOME=str(stage), LANG="C", PATH=os.environ.get("PATH", os.defpath))
            failures, size, counts = compare_batch(oracle, blood, rows, env)
            if failures:
                for row, expected, result in failures[:8]:
                    print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
                raise ValueError(f"git_utils: {len(failures)} of {size} checks differ")
            accepted = sum(counts.values())
            if not accepted:
                raise ValueError("No git_utils reference acceptances")
            print(f"git_utils: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")
