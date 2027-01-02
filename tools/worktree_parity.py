"""Compare codex-worktree against Rust codex-worktree across settings, Git base, lifecycle, and isolation."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import caps_for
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


def _write_exec(path: Path, body: str):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def build_fixtures(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    fx = {}

    # 1. Standard repo with subdir + .gitignore + two commits (first lacks subdir)
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "tracked.txt").write_text("base\n")
    (repo / ".gitignore").write_text("*.local\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "root only")
    _git(repo, "tag", "v0-no-sub")
    (repo / "sub").mkdir()
    (repo / "sub" / "hello.txt").write_text("hello\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "with sub")
    fx["repo"] = str(repo)
    fx["repo_sub"] = str(repo / "sub")

    # 2. Default base test repos
    b_origin_head = root / "b_origin_head"
    b_origin_head.mkdir()
    _git(b_origin_head, "init", "-q", "-b", "main")
    (b_origin_head / "f").write_text("x\n")
    _git(b_origin_head, "add", "f")
    _git(b_origin_head, "commit", "-q", "-m", "init")
    _git(b_origin_head, "update-ref", "refs/remotes/origin/release/stable", "HEAD")
    _git(b_origin_head, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/release/stable")
    _git(b_origin_head, "update-ref", "refs/remotes/upstream/dev", "HEAD")
    _git(b_origin_head, "symbolic-ref", "refs/remotes/upstream/HEAD", "refs/remotes/upstream/dev")
    fx["b_origin_head"] = str(b_origin_head)

    b_upstream_head = root / "b_upstream_head"
    b_upstream_head.mkdir()
    _git(b_upstream_head, "init", "-q", "-b", "main")
    (b_upstream_head / "f").write_text("x\n")
    _git(b_upstream_head, "add", "f")
    _git(b_upstream_head, "commit", "-q", "-m", "init")
    _git(b_upstream_head, "update-ref", "refs/remotes/zeta/z", "HEAD")
    _git(b_upstream_head, "symbolic-ref", "refs/remotes/zeta/HEAD", "refs/remotes/zeta/z")
    _git(b_upstream_head, "update-ref", "refs/remotes/alpha/a", "HEAD")
    _git(b_upstream_head, "symbolic-ref", "refs/remotes/alpha/HEAD", "refs/remotes/alpha/a")
    fx["b_upstream_head"] = str(b_upstream_head)

    b_origin_master = root / "b_origin_master"
    b_origin_master.mkdir()
    _git(b_origin_master, "init", "-q", "-b", "custom")
    (b_origin_master / "f").write_text("x\n")
    _git(b_origin_master, "add", "f")
    _git(b_origin_master, "commit", "-q", "-m", "init")
    _git(b_origin_master, "update-ref", "refs/remotes/origin/master", "HEAD")
    fx["b_origin_master"] = str(b_origin_master)

    b_local_main_nonutf8 = root / "b_local_main_nonutf8"
    b_local_main_nonutf8.mkdir()
    _git(b_local_main_nonutf8, "init", "-q", "-b", "main")
    (b_local_main_nonutf8 / "f").write_text("x\n")
    _git(b_local_main_nonutf8, "add", "f")
    _git(b_local_main_nonutf8, "commit", "-q", "-m", "init")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=b_local_main_nonutf8).strip()
    (b_local_main_nonutf8 / ".git" / "packed-refs").write_bytes(head + b" refs/heads/bad-\xff\n")
    fx["b_local_main_nonutf8"] = str(b_local_main_nonutf8)

    b_none = root / "b_none"
    b_none.mkdir()
    _git(b_none, "init", "-q", "-b", "feature-only")
    (b_none / "f").write_text("x\n")
    _git(b_none, "add", "f")
    _git(b_none, "commit", "-q", "-m", "init")
    fx["b_none"] = str(b_none)

    non_repo = root / "non_repo"
    non_repo.mkdir()
    fx["non_repo"] = str(non_repo)

    # 3. Repo with configured hook, fsmonitor, and filter
    iso = root / "iso_repo"
    iso.mkdir()
    _git(iso, "init", "-q", "-b", "main")
    (iso / "tracked.txt").write_text("tracked\n")
    (iso / ".gitattributes").write_text("*.txt filter=x=y -text\n")
    _git(iso, "add", ".")
    _git(iso, "commit", "-q", "-m", "init")
    hooks_dir = root / "iso_hooks"
    hooks_dir.mkdir()
    m_hook = root / "hook-ran"
    m_fsm = root / "fsm-ran"
    m_filt = root / "filt-ran"
    _write_exec(hooks_dir / "post-checkout", f"#!/bin/sh\nprintf x > '{m_hook}'\n")
    _write_exec(root / "fsm.sh", f"#!/bin/sh\nprintf x > '{m_fsm}'\n")
    _write_exec(root / "filt.sh", f"#!/bin/sh\nprintf x > '{m_filt}'\ncat\n")
    _git(iso, "config", "core.hooksPath", str(hooks_dir))
    _git(iso, "config", "core.fsmonitor", str(root / "fsm.sh"))
    for attr in ("clean", "smudge", "process"):
        _git(iso, "config", f"filter.x=y.{attr}", str(root / "filt.sh"))
    _git(iso, "config", "filter.x=y.required", "true")
    fx["iso_repo"] = str(iso)
    fx["m_hook"] = str(m_hook)
    fx["m_fsm"] = str(m_fsm)
    fx["m_filt"] = str(m_filt)

    fx["wt_root"] = str(root / "managed_wt")
    return fx


def cases(fx: dict):
    desktop_cases = [
        None,
        {},
        {"git-worktree-root": None},
        {"git-worktree-root": "   "},
        {"git-worktree-root": "/srv/worktrees"},
        {"git-worktree-root": "  /srv/worktrees  "},
        {"git-worktree-root": "relative/wt"},
        {"git-worktree-root": 42},
        {"worktree-auto-cleanup-enabled": False},
        {"worktree-auto-cleanup-enabled": True},
        {"worktree-auto-cleanup-enabled": "true"},
        {"worktree-keep-count": 1},
        {"worktree-keep-count": 25},
        {"worktree-keep-count": 0},
        {"worktree-keep-count": -3},
        {"worktree-keep-count": 2.5},
        {"worktree-keep-count": "15"},
        {
            "git-worktree-root": "/opt/wt",
            "worktree-auto-cleanup-enabled": False,
            "worktree-keep-count": 9,
        },
        {
            "git-worktree-root": "/opt/wt",
            "worktree-auto-cleanup-enabled": "invalid",
            "worktree-keep-count": 0,
        },
    ]
    for d in desktop_cases:
        yield ("settings_desktop", {"home": "/home/test/.codex", "desktop": d})
        yield ("settings_cli", {"home": "/home/test/.codex", "desktop": d})

    for key in [
        "b_origin_head",
        "b_upstream_head",
        "b_origin_master",
        "b_local_main_nonutf8",
        "b_none",
        "non_repo",
    ]:
        yield ("default_base", {"cwd": fx[key]})

    yield (
        "lifecycle",
        {
            "wt_root": fx["wt_root"],
            "source_cwd": fx["repo"],
            "base": None,
            "ignored_file": "temp.local",
        },
    )
    yield (
        "lifecycle",
        {
            "wt_root": fx["wt_root"],
            "source_cwd": fx["repo_sub"],
            "base": "main",
            "ignored_file": None,
        },
    )

    yield (
        "create_err",
        {"wt_root": "relative/root", "source_cwd": fx["repo"], "base": None},
    )
    yield (
        "create_err",
        {"wt_root": fx["wt_root"], "source_cwd": fx["repo"], "base": "no-such-ref"},
    )
    yield (
        "create_err",
        {"wt_root": fx["wt_root"], "source_cwd": fx["non_repo"], "base": None},
    )
    yield (
        "create_err",
        {"wt_root": fx["wt_root"], "source_cwd": fx["repo_sub"], "base": "v0-no-sub"},
    )

    for payload in [
        '{"version":1,"ownerThreadId":"valid-thread"}',
        '{"version":1,"ownerThreadId":"valid-thread","extra":1}',
        '{"version":2,"ownerThreadId":"valid-thread"}',
        '{"version":1,"ownerThreadId":""}',
        'not json',
    ]:
        yield (
            "owner_corrupt",
            {"wt_root": fx["wt_root"], "source_cwd": fx["repo"], "payload": payload},
        )

    yield (
        "isolation",
        {
            "wt_root": fx["wt_root"],
            "source_cwd": fx["iso_repo"],
            "marker_hook": fx["m_hook"],
            "marker_fsm": fx["m_fsm"],
            "marker_filt": fx["m_filt"],
        },
    )


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_worktree").exists() and caps_for("codex_worktree") != "[]":
        return build_consumer(
            stage,
            compiler,
            "worktree_consumer.blood.in",
            "codex_worktree",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_sws"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace("members: [", 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_worktree", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        "] }\n"
    )
    shutil.copyfile(Path(__file__).parent / "worktree_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="worktree-parity-") as path:
        stage = Path(path).resolve()
        fx = build_fixtures(stage / "fixtures")
        rows = [op + " " + compact(data) for op, data in cases(fx)]
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-worktree", "codex-secrets"],
            Path(__file__).resolve().with_name("worktree_oracle.rs"),
            oracle,
            extra=("anyhow", "serde_json"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.environ.get("PATH", os.defpath))
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"worktree: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"worktree: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
