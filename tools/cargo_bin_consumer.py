"""Check Cargo and Bazel test helpers on disk, optionally against the Rust crate."""

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


def oracle(root, base, dest):
    env = {**os.environ, "REPOSITORY_NAME": "pkg+test",
           "CODEX_REPO_ROOT_MARKER": "_main/root.marker"}
    output = subprocess.check_output(
        ["cargo", "build", "--offline", "--locked", "--message-format=json",
         "-p", "codex-utils-cargo-bin"], cwd=root, env=env)
    [lib] = [Path(path) for item in map(json.loads, output.splitlines())
             if item.get("target", {}).get("name") == "codex_utils_cargo_bin"
             for path in item.get("filenames", []) if path.endswith(".rlib")]
    src = base / "oracle.rs"
    src.write_text("""
use codex_utils_cargo_bin::{self as cb, CargoBinError::*};
use std::process::exit;
fn main() {
    let args: Vec<_> = std::env::args().collect();
    let name = args[2].as_str();
    let p = match args[1].as_str() {
        "bin" => cb::cargo_bin(name).unwrap_or_else(|e| exit(match e {
            CurrentExe{..} => 2, CurrentDir{..} => 3,
            ResolvedPathDoesNotExist{..} => 4, NotFound{..} => 5,
        })),
        "root" => cb::repo_root().unwrap_or_else(|_| exit(6)),
        "lookup" => cb::runfiles::Runfiles::create().unwrap_or_else(|_| exit(6))
            .rlocation_from(name, "pkg+test").unwrap_or_else(|| "missing".into()),
        "bazel" => cb::resolve_bazel_runfile(Some("codex-rs/caller"),name.as_ref())
            .unwrap_or_else(|_| exit(6)),
        _ => cb::find_resource!(name).unwrap_or_else(|_| exit(6)),
    };
    println!("{}",p.display());
}
""")
    subprocess.run(["rustc", "--edition=2024", src, "-L", f"dependency={lib.parent / 'deps'}",
                    "--extern", f"codex_utils_cargo_bin={lib}", "-o", dest],
                   cwd=root, env={**env, "CARGO_MANIFEST_DIR": "/workspace/caller",
                        "BAZEL_PACKAGE": "codex-rs/caller"}, check=True)


blood = shutil.which(sys.argv[1])
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp).resolve()
    stage = base / "app"
    dep = Path("crates/codex_utils_cargo_bin")
    shutil.copytree(dep, stage / dep)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile("tools/cargo_bin_consumer.blood.in", stage / "main.blood")
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", '
        'deps: [Dep { name: "codex_utils_cargo_bin", caps: [] }] }\n'
    )
    exe = base / "deps/probe"
    exe.parent.mkdir()
    subprocess.run([blood, "build", "-o", exe], cwd=stage, check=True)
    rust = exe.with_name("oracle")
    if len(sys.argv) > 2:
        oracle(Path(sys.argv[2]).resolve(), base, rust)
    target = ("aarch64" if os.uname().machine in ("arm64", "aarch64") else "x86_64")
    target += "-apple-darwin" if sys.platform == "darwin" else "-unknown-linux-gnu"
    checked = []

    def check(operation, arg, expected, env=None, extra=target):
        args = [operation, str(arg), str(extra)]
        want = (expected, b"") if isinstance(expected, int) else (0, f"{expected}\n".encode())
        for binary in ([exe, rust] if rust.exists() and operation not in ("copy", "write") else [exe]):
            result = subprocess.run([binary, *args], cwd=base, env={"HOME": tmp, **(env or {})},
                                    timeout=8, capture_output=True, umask=0o077)
            assert (result.returncode, result.stdout) == want, (binary, args, result, want)
        checked.append(operation)

    script = base / "fixture with spaces"
    other = base / "second"
    text = "#!/bin/sh\nprintf '%s' 'literal $HOME $(false)'\n"
    check("write", script, 0, extra=text)
    assert script.read_text() == text and stat.S_IMODE(script.stat().st_mode) == 0o755
    script.chmod(0o751)
    check("copy", script, 0, extra=other)
    assert other.read_text() == text and stat.S_IMODE(other.stat().st_mode) == 0o751
    assert subprocess.check_output([other], timeout=3) == b"literal $HOME $(false)"
    check("bin", "second", other)
    check("bin", "absent", 5)
    check("bin", "second", script, {"CARGO_BIN_EXE_second":str(script)})
    runner = base / "runner"
    runner.touch()
    runner_key = "CARGO_TARGET_" + target.replace("-", "_").upper() + "_RUNNER"
    check("bin", "second", runner, {runner_key: "runner --arg"})
    check("bin", "second", 4, {runner_key: "missing --arg"})
    dashed = "CARGO_BIN_EXE_one-two"
    under = "CARGO_BIN_EXE_one_two"
    check("bin", "one-two", other, {under:str(other)})
    check("bin", "one-two", script, {under:str(other), dashed:str(script)})
    check("bin", "one-two", 4, {under:str(other), dashed:"second"})
    check("bin", "one-two", 4, {dashed:str(base / "missing")})
    check("resource", "../fixture", "/workspace/caller/../fixture")
    manifest = base / "MANIFEST"
    mapping = base / "mapping"
    mapping.write_text("pkg*,dep,wild\npkg+test,dep,exact\npkg*,alt,long\np*,alt,short\n")
    manifest.write_text(f"_repo_mapping {mapping}\n_main/root.marker {base}/a/b/c/marker\n"
                        f"_main/codex-rs/fixture {script}\nexact/bin second\n"
                        f"wild/bin {script}\nlong/file wrong\nshort/file chosen\n")
    env = {"RUNFILES_MANIFEST_ONLY":"", "RUNFILES_MANIFEST_FILE":str(manifest)}
    check("resource", "../fixture", script, env)
    check("bazel", "../fixture", script, {"RUNFILES_MANIFEST_FILE":str(manifest)})
    check("resource", "../missing", 6, env)
    check("root", "unused", base, env)
    check("bin", "one-two", other, {**env, dashed:"dep/bin"})
    check("bin", "one-two", 4, {**env, dashed:"missing"})
    check("bin", "one-two", 2, {**env, dashed:"dep/bin","RUNFILES_MANIFEST_FILE":"bad"})
    check("lookup", "alt/file", "chosen", env)
    check("lookup", "unknown", "missing", env)
    check("lookup", script, script, env)
    directory = base / "tree"
    directory.mkdir()
    for key in ["RUNFILES_DIR", "TEST_SRCDIR"]:
        check("lookup", "test/data", directory / "test/data", {key:str(directory)})
    (directory / "MANIFEST").symlink_to(manifest)
    check("lookup", "dep/bin", "second", {"RUNFILES_DIR": str(directory)})
    mapping.write_text("malformed\n")
    check("lookup", "dep/bin", 6, env)
    print(f"{len(checked)} Cargo/Bazel and executable fixture cases passed; Rust comparison: {rust.exists()}")
