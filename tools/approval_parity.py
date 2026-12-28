"""Compare the native CLI with Codex's actual approval presets and protocol."""

import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, cli = map(Path, sys.argv[1:])
root, cli = root.resolve(), cli.resolve()
packages = ["codex-protocol", "codex-utils-approval-presets"]
artifacts = subprocess.check_output(
    [
        "cargo",
        "build",
        "--offline",
        "--locked",
        "--message-format=json",
        *itertools.chain.from_iterable(("-p", name) for name in packages),
    ],
    cwd=root,
)
libs = {}
for line in artifacts.splitlines():
    event = json.loads(line)
    if event["reason"] == "compiler-artifact":
        for name in event["filenames"]:
            if name.endswith(".rlib"):
                libs[event["target"]["name"]] = Path(name)

with tempfile.TemporaryDirectory() as tmp:
    oracle = Path(tmp) / "oracle"
    src = oracle.with_suffix(".rs")
    src.write_text("""

use codex_utils_approval_presets::*;
fn main() {
    for p in builtin_approval_presets() {
        let mut active = p.active_permission_profile;
        assert_eq!(builtin_permission_profile_for_active_permission_profile(&active),Some(p.permission_profile.clone()));
        println!("{}",serde_json::json!({"id": p.id,"label": p.label, "description": p.description, "approval": p.approval,"active_permission_profile": active, "permission_profile": p.permission_profile}));
        active.extends = Some(String::new());
        assert!(builtin_permission_profile_for_active_permission_profile(&active).is_none());
    }
}
""")
    cmd = [
        "rustc",
        "--edition=2024",
        src,
        "-o",
        oracle,
        "-L",
        f"dependency={libs['codex_protocol'].parent / 'deps'}",
    ]
    for package in packages:
        name = package.replace("-", "_")
        cmd += ["--extern", f"{name}={libs[name]}"]
    cmd += ["--extern", f"serde_json={libs['serde_json']}"]
    subprocess.run(cmd, cwd=root, check=True)
    expected = [json.loads(row) for row in subprocess.check_output([oracle]).splitlines()]
    actual = json.loads(subprocess.check_output([cli, "approval-presets"], timeout=10))
    if not expected or actual != expected:
        raise SystemExit(f"Approval presets differ: {actual!r} != {expected!r}")
    print(f"Matched {len(expected)} approval presets and their permission profiles")
