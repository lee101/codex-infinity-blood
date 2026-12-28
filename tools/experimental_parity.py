"""Compare the linked Rust protocol inventory and the method table to Blood."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from libraries import experimental_inventory

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
common = root / "app-server-protocol/src/protocol/common.rs"
macros = "codex_experimental_api_macros"
dispatch = subprocess.check_output([
    compiler, "dispatch", common, "codex_infinity_blood.rpc",
    "client_request_definitions", "--experimental", macros,
], text=True)
assert Path("rpc.blood").read_text().startswith(dispatch)
inventory = experimental_inventory(root, compiler)
assert inventory == Path("experimental_inventory.blood").read_text()

table = common.read_text().split("\nclient_request_definitions! {", 1)[1].split("\n}", 1)[0]
methods = {}
reason = None
for line in table.splitlines():
    if match := re.fullmatch(r'    #\[experimental\("([^"]+)"\)\]', line):
        reason = match[1]
    if match := re.fullmatch(r'    \w+ => "([^"]+)" \{', line):
        methods[match[1]] = reason
        reason = None
assert len(methods) == dispatch.count("=> .Some(Method.") > 0

with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    dep = Path("crates", macros)
    shutil.copytree(dep, stage / dep)
    (stage / "package.blood").write_text(
        'Package { name:"codex_infinity_blood", entry:"codex_infinity_blood.main", '
        'deps:[Dep { name:"codex_experimental_api_macros", caps:[] }] }\n'
    )
    (stage / "dispatch.blood").write_text(dispatch)
    (stage / "inventory.blood").write_text(inventory)
    (stage / "main.blood").write_text(r"""
namespace codex_infinity_blood
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    for field in codex_infinity_blood.rpc.experimental_fields() {
        std.sys.Stdio.write_out("${field.type_name}\t${field.field_name}\t${field.reason}\n")?
    }
    for wire in METHODS {
        let .Some(method) = codex_infinity_blood.rpc.lookup(wire) else { assert false; return }
        let reason = codex_experimental_api_macros.ExperimentalApi.experimental_reason(method)
        std.sys.Stdio.write_out("${std.json.encode(reason)}\n")?
    }
}
""".replace("METHODS", json.dumps(list(methods))))
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    rows = subprocess.check_output([stage / "probe"], text=True).splitlines()
    for name, actual in zip(methods, rows[-len(methods):], strict=True):
        assert json.loads(actual) == methods[name], (name, actual, methods[name])
    fields = rows[:-len(methods)]

    build = subprocess.check_output([
        "cargo", "build", "--locked", "--offline", "-j2",
        "-p", "codex-app-server-protocol", "--message-format=json",
    ], cwd=root, text=True)
    [lib] = [Path(p) for msg in map(json.loads, build.splitlines())
             if msg.get("target", {}).get("name") == "codex_app_server_protocol"
             for p in msg.get("filenames", []) if p.endswith(".rlib")]
    source = stage / "oracle.rs"
    source.write_text(r"""
fn main() {
    for f in codex_app_server_protocol::experimental_fields() {
        println!("{}\t{}\t{}", f.type_name, f.field_name, f.reason);
    }
}
""")
    oracle = stage / "oracle"
    subprocess.run([
        "rustc", "--edition=2024", source, "--extern", f"codex_app_server_protocol={lib}",
        "-L", f"dependency={lib.parent / 'deps'}", "-o", oracle,
    ], cwd=root, check=True)
    expected = subprocess.check_output([oracle], text=True).splitlines()
    assert fields and sorted(expected) == sorted(fields), set(expected) ^ set(fields)
    print(f"{len(fields)} Rust inventory entries and {len(methods)} method gates matched Blood")
