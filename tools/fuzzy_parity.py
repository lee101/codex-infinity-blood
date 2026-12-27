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
dest = Path("crates/codex_utils_fuzzy_match")
table = tool / "fold.tsv"
table.write_bytes(subprocess.check_output([binary, "--table"]))
code = subprocess.check_output(
    [
        sys.argv[2],
        "package",
        root,
        "codex-utils-fuzzy-match",
        "codex_utils_fuzzy_match",
        "--char-map",
        "nucleo",
        "fold_char",
        table,
    ]
)
(dest / "lib.blood").write_bytes(code)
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
    "namespace codex_utils_fuzzy_match",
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
(dest / "fuzzy_parity.blood").write_text("\n".join(suite) + "\n")
