"""Check the full account/read response and each imported type against Rust."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler = sys.argv[1:]
src = Path(root)
ns = "codex_infinity_blood.account"
project = Path("tools/wire").resolve()
args = [
    src / "app-server-protocol/src/protocol/v2/account.rs",
    ns,
    "GetAccountResponse",
    "--import",
    "codex_protocol::account::PlanType",
    src / "protocol/src/account.rs",
]
code = subprocess.check_output([compiler, "wire", *args])
with tempfile.TemporaryDirectory() as temp:
    program = Path(temp) / "reference.rs"
    program.write_bytes(subprocess.check_output([compiler, "wire-probe", *args]))
    rows = subprocess.check_output(
        ["cargo", "run", "--quiet", "--locked"],
        cwd=project,
        env={
            **os.environ,
            "RUSTUP_TOOLCHAIN": "1.99.1",
            "CIB_WIRE_RS": str(program),
            "CARGO_TARGET_DIR": str(project / "target"),
            "RUSTC_WRAPPER": "",
        },
        text=True,
    ).splitlines()
tests = [f"namespace {ns}", "", 'test "Rust account response wire formats" {']
kinds = set()
for i, row in enumerate(rows):
    scope, kind, raw = row.split("\t", 2)
    if scope != ns or not kind.isidentifier():
        raise ValueError("Unexpected probe output")
    kinds.add(kind)
    json.loads(raw)
    value = json.dumps(raw, ensure_ascii=False).replace("$", "$$")
    tests.append(f"    let j{i} = {value}")
    tests.append(f"    assert std.json.encode(std.json.decode<{kind}>(j{i})?) == j{i}")
if kinds != {
    "GetAccountResponse",
    "Account",
    "PlanType",
    "WorkspaceRouting",
    "AccountRoutingOverride",
}:
    raise ValueError(f"Review account schema changes: {kinds}")
tests.extend(["}", ""])
Path("account.blood").write_bytes(code)
Path("account_parity.blood").write_text("\n".join(tests))
print(len(rows), "account response comparisons")
