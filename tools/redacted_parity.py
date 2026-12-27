"""Check transparent and constant JSON encoders with synthetic input only."""

import json
import os
import subprocess
import sys
from pathlib import Path

root, compiler = sys.argv[1:]
tool = Path("tools/redacted").resolve()
src = Path(root).resolve() / "utils/redacted-string/src/lib.rs"
env = {
    **os.environ,
    "CIB_REDACTED_RS": str(src),
    "CARGO_TARGET_DIR": str(tool / "target"),
    "RUSTUP_TOOLCHAIN": "1.99.1",
    "RUSTC_WRAPPER": "",
}
code = subprocess.check_output(
    [
        compiler,
        "package",
        root,
        "codex-utils-redacted-string",
        "codex_utils_redacted_string",
    ]
)
oracle = json.loads(
    subprocess.check_output(["cargo", "run", "--locked", "--quiet"], cwd=tool, env=env)
)
if (
    oracle["inner"] != "fixture-only 猫"
    or oracle["outer"] != "[redacted]"
    or oracle["debugInner"] != "<redacted>"
):
    raise ValueError("review changed Rust redaction policy")


def q(x):
    return json.dumps(x, ensure_ascii=False)


schema = json.dumps(oracle["schema"], separators=(",", ":"), sort_keys=True)
test = f'''namespace codex_utils_redacted_string

test "transparent JSON and hidden debug output match Rust" {{
    let sample = {q(oracle["inner"])}
    let inner = RedactedString.from_str(sample)
    assert std.text.show(inner) == {q(oracle["debugInner"])}
    assert std.json.encode(inner) == {q(q(oracle["inner"]))}
    assert RedactedString.json_schema() == r#"{schema}"#
    let changed = RedactedString.default()
    changed.replace(sample.clone())
    assert changed == inner
    assert changed.deref() == sample
    assert RedactedString.into_inner(move changed) == sample
    let outer = SerdeRedactedString.wrap(move inner)
    assert SerdeRedactedString.placeholder() == {q(oracle["placeholder"])}
    assert std.text.show(outer) == {q(oracle["debugOuter"])}
    assert std.json.encode(outer) == {q(q(oracle["outer"]))}
    let input = std.json.decode<SerdeRedactedString>({q(q(oracle["inner"]))})?
    assert input == outer
    assert std.json.encode(input) == {q(q(oracle["outer"]))}
}}

@derive(std.Json)
priv struct Envelope {{ value: SerdeRedactedString }}

test "custom serialization is preserved inside another record" {{
    let item = std.json.decode<Envelope>(r#"{{"value":"fixture"}}"#)?
    assert std.json.encode(item) == r#"{{"value":"[redacted]"}}"#
}}
'''
out = Path("crates/codex_utils_redacted_string")
(out / "lib.blood").write_bytes(code)
(out / "parity.blood").write_text(test)
