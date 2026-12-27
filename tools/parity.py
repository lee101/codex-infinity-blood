"""Compile trusted original Codex functions with rustc and snapshot their results as Blood tests."""

import json
import pathlib
import re
import subprocess
import sys
import tempfile

root = pathlib.Path(sys.argv[1])
calls = []
oracle = []
nums = [0, 1, 2, 3, 4, 5, 15, 16, 17, 127, 4097, 2**32, 2**63, 2**64 - 4, 2**64 - 1]
for index, row in enumerate(pathlib.Path("port.tsv").read_text().splitlines()):
    file, name = row.split("\t")
    namespace = file.removesuffix(".rs").replace("/", "_").replace("-", "_")
    namespace = (
        "codex_utils_string"
        if file == "utils/string/src/truncate.rs"
        else f"codex_infinity_blood.{namespace}"
    )
    src = (root / file).read_text()
    # These reviewed fixtures have top-level functions ending on their own line.
    fn = re.search(
        r"(?ms)^(?:const )?fn " + name + r"\b.*?^\}",
        re.sub(r"(?m)^pub(?:\(\w+\))? (?:const )?fn ", "fn ", src),
    )
    if not fn:
        raise ValueError(f"Review changed fixture {file} {name}")
    body = fn.group()
    constants = []
    for symbol in sorted(set(re.findall(r"\b[A-Z][A-Z_]*\b", body))):
        constants.append(
            re.search(r"(?m)^.*?\b(const " + symbol + r":[^;]+;)", src).group(1)
        )
    oracle.append(f"mod m{index} {{\n" + "\n".join(constants) + "\npub " + body + "\n}")
    if "()" in body.split("->")[0]:
        inputs = [""]
    elif name == "pluralize":
        inputs = [f'{n}, "item", "items"' for n in (0, 1, 2)]
    elif name == "exceeds_highlight_limits":
        inputs = ["524288, 10000", "524289, 1", "0, 10001"]
    elif name == "approx_token_count":
        inputs = [
            json.dumps(s, ensure_ascii=False)
            for s in ("", "a", "abcd", "é猫", "💡abcde")
        ]
    else:
        inputs = list(map(str, nums))
    for args in inputs:
        calls.append(
            (
                name,
                f"m{index}::{name}({args})",
                f"{namespace}.{name}({args})",
            )
        )
oracle.append("fn main() {")
oracle.extend('println!("{:?}", ' + call + ");" for _, call, _ in calls)
oracle.append("}")
with tempfile.TemporaryDirectory() as tmp:
    binary = pathlib.Path(tmp) / "reference"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", binary, "-"],
        input="\n".join(oracle),
        text=True,
        check=True,
    )
    expected = subprocess.check_output([binary], text=True).splitlines()
assert len(expected) == len(calls)
lines = [
    "// Results from the original 64-bit Rust implementation. See tools/parity.py.",
    "namespace codex_infinity_blood",
    "",
    'test "Codex Rust parity" {',
]
for value, (name, _, blood) in zip(expected, calls):
    if name == "split_budget":
        left, right = value[1:-1].split(", ")
        lines.extend(
            [f"    assert {blood}.0 == {left}", f"    assert {blood}.1 == {right}"]
        )
    else:
        lines.append(f"    assert {blood} == {value}")
lines.append("}")
pathlib.Path("parity.blood").write_text("\n".join(lines) + "\n")
print(f"{len(calls)} Rust reference cases")
