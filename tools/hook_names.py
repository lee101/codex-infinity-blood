"""Generate hook identities from Rust and compare canonical names and aliases."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def literal(value):
    return json.dumps(value, ensure_ascii=False).replace("$", "$$")


source = Path(sys.argv[1]).resolve() / "core/src/tools/hook_names.rs"
code = subprocess.check_output(
    [sys.argv[2], "module", source, "codex_infinity_blood.hooks"], text=True
)
calls = ["apply_patch()", "spawn_agent()", "bash()"]
for name in ["", "read_file", "Write", "$tool", "a.b", "猫"]:
    calls.append(f"new({json.dumps(name, ensure_ascii=False)})")
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    cases = ", ".join("HookToolName::" + c for c in calls)
    rust = (
        source.read_text()
        + """
fn main() {
    for tool in ["""
        + cases
        + """] {
        println!("{:?}",tool.name());
        println!("{:?}",tool.matcher_aliases());
    }
}
"""
    )
    (stage / "main.rs").write_text(rust)
    subprocess.run(["rustc", "--edition=2024", "main.rs"], cwd=stage, check=True)
    rows = subprocess.check_output([stage / "main"], text=True).splitlines()
    if len(rows) != 2 * len(calls):
        raise ValueError("incomplete Rust hook reference")
    for index, call in enumerate(calls):
        name, aliases = map(json.loads, rows[index * 2 : index * 2 + 2])
        code += f"""
test "hook identity {index}" {{
    let tool = HookToolName.{call.replace("$", "$$")}
    assert tool.name() == {literal(name)}
    let aliases = tool.matcher_aliases()
    assert aliases.len() == {len(aliases)}
"""
        for i, alias in enumerate(aliases):
            code += f"    assert aliases[{i}] == {literal(alias)}\n"
        code += "}\n"
Path("hook_names.blood").write_text(code)
