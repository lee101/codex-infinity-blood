"""Compare the native CLI with Codex's actual approval presets and protocol."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from rust_oracle import compile_oracle

root, cli = map(Path, sys.argv[1:])
root, cli = root.resolve(), cli.resolve()
packages = ["codex-protocol", "codex-utils-approval-presets"]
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
    compile_oracle(root, packages, src, oracle)
    expected = [json.loads(row) for row in subprocess.check_output([oracle]).splitlines()]
    actual = json.loads(subprocess.check_output([cli, "approval-presets"], timeout=10))
    if not expected or actual != expected:
        raise SystemExit(f"Approval presets differ: {actual!r} != {expected!r}")
    print(f"Matched {len(expected)} approval presets and their permission profiles")
