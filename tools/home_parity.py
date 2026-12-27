"""Compare Rust and Blood in fresh, isolated working directories using inert fixtures."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
binary = Path(sys.argv[2]).resolve()
oracle = r"""
use codex_utils_home_dir::{find_codex_home,find_legacy_codex_home};
fn main(){
    let path=if std::env::args().nth(1).as_deref()==Some("--legacy"){
        find_legacy_codex_home()
    } else {
        find_codex_home().map(|p|p.into_path_buf())
    };
    match path{
        Ok(path)=>println!("{}",path.display()),
        Err(e)=>{eprintln!("{:?}",e.kind());std::process::exit(1)}
    }
}
"""


def snapshot(home):
    entries = {}
    for p in sorted(home.rglob("*")):
        key = str(p.relative_to(home))
        if p.is_symlink():
            entries[key] = ("link", os.readlink(p))
        elif p.is_dir():
            entries[key] = ("dir",)
        else:
            entries[key] = ("file", p.read_bytes(), p.stat().st_mode & 0o777)
    return entries


def exercise(program, home, fixture, primary, secondary):
    legacy = home / ".codex"
    new = home / ".codexinfinity"
    home.mkdir()
    (home / "over ride").mkdir()
    (home / "alias").symlink_to("over ride")
    (home / "file").write_bytes(b"unrelated")
    if fixture != "empty":
        legacy.mkdir()
        (legacy / "config.toml").write_bytes(b"fixture = true\n")
        (legacy / "config.toml").chmod(0o600)
        (legacy / "ignore").touch()
        if fixture != "config":
            (legacy / "auth.json").write_bytes(b"synthetic")
            (legacy / ".credentials.json").write_bytes(b"inert")
        if fixture == "existing":
            new.mkdir()
            (new / "config.toml").write_bytes(b"existing")
        if fixture == "dangling":
            (legacy / "auth.json").unlink()
            (legacy / "auth.json").symlink_to("missing")
        if fixture == "linked":
            new.symlink_to("over ride")
        if fixture == "broken-destination":
            new.symlink_to("absent")
        if fixture == "blocked":
            new.touch()
    env = {"HOME": str(home), "PATH": str(home / "empty-path")}
    for name, value in [("CODEX_INFINITY_HOME", primary), ("CODEX_HOME", secondary)]:
        if value is not None:
            env[name] = value
    outputs = []
    for flag in ["--legacy", "--migrate", "--migrate"]:
        run = subprocess.run(
            [*program, flag],
            cwd=home,
            env=env,
            check=False,
            capture_output=True,
            timeout=5,
        )
        outputs.append(
            (
                run.returncode,
                run.stdout,
                b"Migrated config" in run.stderr,
                snapshot(home),
            )
        )
    shutil.rmtree(home)
    return outputs


with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    (stage / "src/main.rs").write_text(oracle)
    (stage / "Cargo.toml").write_text(f"""
[package]
name="home-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-utils-home-dir={{path={json.dumps(str(root / "utils/home-dir"))}}}
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", "target"], cwd=stage, check=True
    )
    total = 0
    for fixture in [
        "empty",
        "config",
        "full",
        "existing",
        "dangling",
        "linked",
        "broken-destination",
        "blocked",
    ]:
        for primary, secondary in [
            (None, None),
            ("", ""),
            ("alias", "missing"),
            ("", "alias"),
            ("missing", "alias"),
            (None, "file"),
            ("over ride", None),
            ("alias/../alias", None),
        ]:
            args = (stage / "home", fixture, primary, secondary)
            rust = exercise([stage / "target/debug/home-oracle"], *args)
            blood = exercise([binary, "home"], *args)
            for i, (left, right) in enumerate(zip(rust, blood, strict=True)):
                if left != right:
                    raise ValueError((fixture, primary, secondary, i, left, right))
                total += 1
    print(
        f"{total} home resolutions matched Rust including filesystem state after each call"
    )
