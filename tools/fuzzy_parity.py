"""Build Unicode case-fold data and sample outputs from the trusted Codex crate."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
tool = Path("tools/fuzzy").resolve()
env = {
    **os.environ,
    "CIB_FUZZY_RS": str(root / "utils/fuzzy-match/src/lib.rs"),
    "CARGO_TARGET_DIR": str(tool / "target"),
    "RUSTC_WRAPPER": "",
    "RUSTUP_TOOLCHAIN": "1.99.1",
}
subprocess.run(["cargo", "build", "--locked"], cwd=tool, env=env, check=True)
binary = tool / "target/debug/cib-fuzzy-reference"
table = [
    tuple(map(int, row.split()))
    for row in subprocess.check_output([binary, "--table"], text=True).splitlines()
]
out = [
    "// Generated from the Codex fuzzy matcher. Rebuild with tools/fuzzy_parity.py.",
    "namespace codex_infinity_blood.fuzzy",
    "",
    "fn fold_scalar(c: u32) -> u32 {",
]
extra = []
singles = []
i = 0
while i < len(table):
    start, first, *rest = table[i]
    if rest:
        extra.append((start, rest))
    best = 1
    stride = 1
    for step in [1, 2]:
        run = 1
        while i + run < len(table) and table[i + run] == (
            start + step * run,
            first + step * run,
        ):
            run += 1
        if run > best:
            best = run
            stride = step
    if best >= 3:
        end = table[i + best - 1][0]
        cond = f" && c % 2 == {start % 2}" if stride == 2 else ""
        out.append(
            f"    if c >= {start} && c <= {end}{cond} {{ return c - {start} + {first} }}"
        )
        i += best
    else:
        singles.append((start, first))
        i += 1
out += (
    ["    match c {"]
    + [f"        {a} => {b}," for a, b in singles]
    + ["        _ => c,", "    }", "}", "", "fn second_scalar(c: u32) -> Option<u32> {"]
)
for start, rest in extra:
    if len(rest) != 1:
        raise ValueError("unsupported Unicode expansion")
    out.append(f"    if c == {start} {{ return .Some({rest[0]}) }}")
out += ["    .None", "}"]
Path("fold.blood").write_text("\n".join(out) + "\n")
cases = [
    ("hello", "hl"),
    ("İstanbul", "is"),
    ("straße", "strasse"),
    ("abc", "abc"),
    ("a-b-c", "abc"),
    ("file_name", "file"),
    ("my_file_name", "file"),
    ("anything", ""),
    ("FooBar", "foO"),
    ("ΟΣ", "ΟΣ"),
    ("ΟΣ", "ος"),
    ("ος", "σ"),
    ("ſ", "s"),
    ("İ", "i̇"),
    ("", ""),
    ("", "x"),
    ("🐈.Hello猫", "🐈猫"),
    ("шКОЛА", "Ша"),
    ("Aİz", "iz"),
    ("Éclair", "E"),
    ("中華", "中"),
]
rows = subprocess.check_output(
    [binary], input="".join(f"{a}\t{b}\n" for a, b in cases), text=True
).splitlines()


def quote(s):
    return json.dumps(s, ensure_ascii=False).replace("$", "$$")


suite = [
    "namespace codex_infinity_blood.fuzzy",
    "",
    'test "Codex fuzzy match score and original indices" {',
]
for idx, ((a, b), line) in enumerate(zip(cases, rows, strict=True)):
    folded, res = line.split("\t")
    suite.append(f"    assert fold_for_match({quote(a)}) == {quote(folded)}")
    call = f"fuzzy_match({quote(a)}, {quote(b)})"
    if res == "None":
        suite.append(f"    assert {call} is .None")
    else:
        match = re.fullmatch(r"Some\(\((\[.*\]), (-?\d+)\)\)", res)
        assert match
        vec, score = match.groups()
        suite.append(f"    let v{idx} = {call} ?? (Vec.new<u64>(), -999)")
        suite.append(f"    assert v{idx}.1 == {score}")
        suite.append(f"    assert v{idx}.0.len() == {len(json.loads(vec))}")
        for j, n in enumerate(json.loads(vec)):
            suite.append(f"    assert v{idx}.0[{j}] == {n}")
suite.append("}")
Path("fuzzy_parity.blood").write_text("\n".join(suite) + "\n")
