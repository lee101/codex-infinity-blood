"""Exhaustively compare compiled folding output with the trusted Rust reference."""

import pathlib
import subprocess
import sys
import tempfile

main = r"""
pub fn main() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    for n in 0..1114112 {
        if n >= 55296 && n <= 57343 { continue }
        let c = n.to_u32()
        let first = fold_scalar(c)
        if second_scalar(c) is .Some(extra) {
            std.sys.Stdio.write_out("$c $first $extra\n")?
        } else if first != c {
            std.sys.Stdio.write_out("$c $first\n")?
        }
    }
    0
}
"""
ref = subprocess.check_output(
    ["tools/fuzzy/target/debug/cib-fuzzy-reference", "--table"]
)
with tempfile.TemporaryDirectory() as tmp:
    d = pathlib.Path(tmp)
    (d / "package.blood").write_text(
        'Package {\n    name: "checkfold"\n    version: "0.1.0"\n    entry: "checkfold.main"\n}\n'
    )
    (d / "main.blood").write_text(
        pathlib.Path("crates/codex_utils_fuzzy_match/lib.blood")
        .read_text()
        .replace("namespace codex_utils_fuzzy_match", "namespace checkfold")
        + main
    )
    subprocess.run([sys.argv[1], "build", "-o", "probe"], cwd=d, check=True)
    result = subprocess.check_output([d / "probe"], timeout=60)
    if result != ref:
        raise SystemExit("Mismatch in Unicode case folding")
    print(
        f"All 1,112,064 Unicode scalars compared, {len(ref.splitlines())} nonidentity mappings"
    )
