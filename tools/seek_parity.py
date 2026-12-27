"""Compare generated sequence search to Codex's Rust implementation."""

import json
import pathlib
import subprocess
import sys
import tempfile

source = (pathlib.Path(sys.argv[1]) / "apply-patch/src/seek_sequence.rs").resolve()
inputs = [
    ([], []),
    ([], ["x"]),
    (["a"], ["a", "b"]),
    (["foo", "bar", "baz"], ["bar", "baz"]),
    (["a", "b", "a"], ["a"]),
    (["a ", "a"], ["a"]),
    (["  a", "a  "], ["a"]),
    (["a", " b\t", " c "], ["b", "c"]),
    (["‘text’ — “cat”"], ["'text' - \"cat\""]),
    (["a\u00a0b"], ["a b"]),
    (["a\u3000"], ["a"]),
    (["\u2003a\u2003"], ["a"]),
    (["x", "a", "x"], ["a"]),
    (["猫", "a"], ["猫"]),
    (["", ""], [""]),
    (["a", "b"], ["a", "c"]),
]
cases = [(a, b, i, eof) for a, b in inputs for i in (0, 1, 4) for eof in (False, True)]
code = f"#[path={json.dumps(str(source))}] mod seek; fn main(){{\n"
calls = []
for a, b, i, e in cases:
    args = [json.dumps(x, ensure_ascii=False) for x in (a, b)]
    rust = ["&" + arg + ".map(|s:&str| s.to_string())" for arg in args]
    tail = f"{i}, {str(e).lower()}"
    code += f'println!("{{:?}}",seek::seek_sequence({rust[0]}, {rust[1]}, {tail}));\n'
    calls.append(f"seek_sequence({args[0]}, {args[1]}, {tail})")
with tempfile.TemporaryDirectory() as tmp:
    exe = pathlib.Path(tmp) / "ref"
    subprocess.run(
        ["rustc", "--edition=2021", "-o", exe, "-"],
        input=code + "}",
        text=True,
        check=True,
    )
    values = subprocess.check_output([exe], text=True).splitlines()
assert len(values) == len(calls)
lines = ["namespace codex_infinity_blood.patch"]
for i, (call, expected) in enumerate(zip(calls, values)):
    if i % 12 == 0:
        if i:
            lines.append("}")
        lines.extend(["", f'test "Rust patch matching group {i // 12}" {{'])
    lines.append(f"    assert {call} == .{expected}")
lines.append("}")
pathlib.Path("seek_parity.blood").write_text("\n".join(lines) + "\n")
