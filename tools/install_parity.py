"""Compare POSIX package discovery to the pinned Rust implementation in isolation."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
binary = Path(sys.argv[2]).resolve()
# Include production source so the same simulated current_exe reaches the private
# host fallback. All discovery, lookup, manifest and timestamp logic stays Rust.
oracle = r"""
use serde_json::json;
fn main() {
    let arg = std::env::args().nth(1).unwrap();
    let exe = Path::new(&arg);
    let managed = match InstallContext::current().method {
        InstallMethod::Npm|InstallMethod::Pnpm|InstallMethod::Bun|InstallMethod::VitePlus =>
            Some(InstallContext::current().method.clone()),
        _ => None,
    };
    let c = InstallContext::from_exe(cfg!(target_os="macos"),Some(exe),managed);
    let layout = c.package_layout.as_ref().map(|p|json!({
        "package_dir":p.package_dir,"bin_dir":p.bin_dir,
        "resources_dir":p.resources_dir,"path_dir":p.path_dir
    }));
    let (method,release,resources)=match &c.method {
        InstallMethod::Standalone{release_dir,resources_dir,..} =>
            (String::from("Standalone"),Some(release_dir),resources_dir.as_ref()),
        other => (format!("{other:?}"),None,None),
    };
    let stamp=c.executable_stamp.map(|(size,time)|json!({
        "size":size,"modified_ns":time.duration_since(SystemTime::UNIX_EPOCH).unwrap().as_nanos()
    }));
    let host=c.bundled_resource(CODE_MODE_HOST_EXECUTABLE_NAME)
        .map(|p|p.into_path_buf()).unwrap_or_else(||c.code_mode_host_program_from_exe(Some(exe)));
    println!("{}",json!({
        "context":{"method":method,"package_layout":layout,"release_dir":release,
            "resources_dir":resources,"executable_stamp":stamp},
        "manifest":c.package_manifest().map(|m|json!({"version":m.version})),
        "host":host,"rg":c.rg_command(),"unchanged":c.matches_executable_stamp(exe)
    }));
}
"""


def compare(exe, managers=()):
    env = {**base, **{"CODEX_MANAGED_BY_" + key: "" for key in managers}}

    def run(*command):
        return json.loads(subprocess.check_output([*command, exe], env=env, timeout=5))

    rust = run(stage / "target/debug/install-oracle")
    blood = run(binary, "install-info")
    if rust != blood:
        raise ValueError((exe, managers, rust, blood))
    return 1


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp).resolve()
    home = stage / "isolated home"
    home.mkdir()
    base = {"HOME": str(home), "CODEX_HOME": str(home)}
    (stage / "src").mkdir()
    (stage / "src/main.rs").write_text(
        (root / "install-context/src/lib.rs").read_text() + "\n" + oracle
    )
    (stage / "Cargo.toml").write_text(f"""
[package]
name="install-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-utils-absolute-path={{path={json.dumps(str(root / "utils/absolute-path"))}}}
codex-utils-home-dir={{path={json.dumps(str(root / "utils/home-dir"))}}}
serde={{version="1",features=["derive"]}}
serde_json="1"
semver={{version="1",features=["serde"]}}
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", "target"], cwd=stage, check=True
    )
    total = 0
    releases = home / "packages/standalone/releases"
    for package in [
        releases / "v1",
        releases.with_name("releases-old") / "v1",
        stage / "other",
    ]:
        resources = package / "codex-resources"
        path = package / "codex-path"
        for d in [resources, path, package / "bin"]:
            d.mkdir(parents=True)
        manifest = package / "codex-package.json"
        for entry in [
            "codex",
            "bin/codex",
            "codex-resources/helper",
            "CodexCLI.app/Contents/MacOS/codex",
            "Other.app/Contents/MacOS/codex",
        ]:
            exe = package / entry
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_bytes(b"fixture")
            alias = stage / "alias"
            alias.symlink_to(exe)
            for item in [
                manifest,
                resources / "rg",
                path / "rg",
                resources / "codex-code-mode-host",
                package / "bin/codex-code-mode-host",
            ]:
                item.unlink(missing_ok=True)
            total += compare(exe)
            manifest.write_text('{"version":"1.2.3-beta.4+009","extra":true}')
            total += compare(exe)
            (resources / "rg").touch()
            (package / "bin/codex-code-mode-host").touch()
            total += compare(alias)
            (path / "rg").touch()
            (resources / "codex-code-mode-host").touch()
            flags = ["BUN", "NPM", "PNPM", "VITE_PLUS"]
            for count in range(5):
                total += compare(exe, flags[:count])
            alias.unlink()
    exe = package / "bin/codex"
    for version in [
        "0.0.0",
        "1.2.3",
        "1.2.3-01",
        "1.2.3+01",
        "1.2.3-a.1-2+b.0",
        "1.2.3-",
        "1.2.3+",
        "1.2.3-1.",
        "1.2.3+a..b",
        "1.2.3-β",
        "1.2.3\n",
        "1.2.3.",
        "01.2.3",
        "1.2",
        "1.2.3+z+z",
        "18446744073709551615.0.0",
        "18446744073709551616.0.0",
        "1.2.3-18446744073709551616",
        None,
        3,
        {},
    ]:
        manifest.write_text(json.dumps({"version": version}))
        total += compare(exe)
    for raw in [
        b'["1.2.3"]',
        b'["1.2.3","other"]',
        b"[]",
        b"{}",
        b"{",
        b'{"version":"1.2.3","version":"4.5.6"}',
        b"\xff",
    ]:
        manifest.write_bytes(raw)
        total += compare(exe)
    for name in [
        stage / "absent",
        "/opt/homebrew/bin/absent-cib",
        "/usr/locality/bin/absent-cib",
        "/usr/./local/bin/absent-cib",
        "/opt//homebrew/tool",
        "/usr/../usr/local/bin/absent-cib",
    ]:
        total += compare(name)
    print(f"{total} installation reports matched Rust")
