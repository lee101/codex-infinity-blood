"""Replay the upstream test pairs, plus boundary and invalid inputs, in both languages."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
ns = "codex_utils_json_equality"
generated = subprocess.check_output(
    [compiler, "package", root, ns.replace("_", "-"), ns]
)
if generated != Path("crates", ns, "lib.blood").read_bytes():
    raise SystemExit("Stale generated JSON comparison")

driver = r"""
namespace codex_utils_json_equality
pub fn main() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    let bytes = std.sys.Stdio.read_all_bytes(16777216)?
    let raw = bytes.to_str() catch { _ => { return 1 } }
    let cases = std.json.decode<Vec<Vec<str>>>(raw) catch { _ => { return 2 } }
    for pair in cases {
        if equivalent(pair[0], pair[1]) { std.sys.Stdio.write_out("1\n")? }
        else { std.sys.Stdio.write_out("0\n")? }
    }
    0
}
"""
oracle = r"""
use serde_json::value::RawValue;
use codex_utils_json_equality::equivalent;
fn main() {
    let pairs: Vec<[String; 2]> = serde_json::from_reader(std::io::stdin()).unwrap();
    for [a, b] in pairs {
        let matched = match (serde_json::from_str::<&RawValue>(&a), serde_json::from_str::<&RawValue>(&b)) {
            (Ok(x), Ok(y)) => equivalent(x,y),
            _ => false,
        };
        println!("{}", u8::from(matched));
    }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    (stage / "Cargo.toml").write_text(f"""
[package]
name="json-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-utils-json-equality={{path={json.dumps(str(root / "utils/json-equality"))}}}
serde_json={{version="1",features=["raw_value"]}}
""")
    tests = (root / "utils/json-equality/src/tests.rs").read_text()
    body = tests[tests.index("#[test]") :].replace("#[test]", "")
    functions = re.findall(r"^fn (\w+)\(\) \{", body, re.MULTILINE)
    assert len(functions) == tests.count("#[test]") >= 6
    capture = r"""
fn equivalent(left: &str, right: &str) -> bool {
    println!("{}", serde_json::to_string(&[left,right]).unwrap());
    codex_utils_json_equality::equivalent(serde_json::from_str(left).unwrap(), serde_json::from_str(right).unwrap())
}
"""
    (stage / "src/main.rs").write_text(oracle)
    (stage / "src/bin").mkdir()
    (stage / "src/bin/capture.rs").write_text(
        capture + body + "fn main() {" + "".join(f"{f}();" for f in functions) + "}"
    )
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", "target"], cwd=stage, check=True
    )
    cases = [
        json.loads(line)
        for line in subprocess.check_output(
            [stage / "target/debug/capture"]
        ).splitlines()
    ]
    cases.extend(
        [
            ("1e-9223372036854775808", "1.0e-9223372036854775808"),
            ("1e+00002", "100.00"),
            ("0.00123", "123e-5"),
            ("-0e99999999999999999999", "-0"),
            (r'"\ud83d\ude80"', '"🚀"'),
            ('{"a":2,"a":3}', '{"a":2,"a":3.0}'),
            ('{"x":true,"b":0}', '{"b":0,"x":false}'),
        ]
    )
    for n in [62, 63, 64, 65, 1000]:
        cases.append(("[" * n + "1" + "]" * n, "[" * n + "1.0" + "]" * n))
    for bad in [
        "",
        " ",
        "[",
        "]",
        "1.",
        "-01",
        "1e",
        "+1",
        "[1,]",
        "[1 2]",
        "true false",
        '{"a":}',
        '{"a":1,}',
        r'"\uabcd',
        r'"\z"',
        '"\n"',
        "[}",
    ]:
        cases.append((bad, bad))
    cases += [(b, a) for a, b in cases]
    payload = json.dumps(cases, ensure_ascii=False).encode()
    (stage / "package.blood").write_text(
        f'Package {{ name: "{ns}", version: "0.1.0", entry: "{ns}.main" }}\n'
    )
    (stage / "library.blood").write_bytes(generated)
    (stage / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)

    def run(path):
        return subprocess.check_output(
            [stage / path], input=payload, timeout=45
        ).splitlines()

    for pair, expected, actual in zip(
        cases, run("target/debug/json-oracle"), run("probe"), strict=True
    ):
        if expected != actual:
            raise ValueError(f"{str(pair)[:180]} Rust {expected!r} Blood {actual!r}")
    print(
        f"{len(cases)} JSON comparisons matched, including all {len(functions)} upstream tests"
    )
