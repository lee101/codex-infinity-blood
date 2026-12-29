"""Translate the live progress key and compare it with the pinned Rust toolchain."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:4]
root = Path(root).resolve()
source = (root / "tui/src/chatwidget/auto_progress.rs").read_text()
matches = re.findall(r"let key: String = (reply\s*\.chars\(\)[^;]+);", source)
if len(matches) != 1:
    raise SystemExit("Expected one progress key in auto_progress.rs")

with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    rust = stage / "key.rs"
    rust.write_text("pub fn idea_key(reply: &str) -> String {\n" + matches[0] + "\n}\n")
    generated = subprocess.check_output(
        [compiler, "module", rust, "codex_infinity_blood", "--unicode-17"]
    ).rstrip() + b"\n"
    (stage / "key.blood").write_bytes(generated)
    (stage / "package.blood").write_text(
        'Package { name: "codex_infinity_blood", entry: "codex_infinity_blood.main" }\n'
    )
    (stage / "main.blood").write_text(r'''
namespace codex_infinity_blood
test "filter before limiting; lowercase each scalar independently" {
    assert idea_key("123!İΣ") == "i\u{307}σ"
}
pub fn main() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    let text = ""
    for i in 0..1114112 {
        if i < 55296 || i > 57343 { std.text.push_scalar(mut text,i.to_u32()) }
        if i % 512 == 511 {
            std.sys.Stdio.write_out("${idea_key(text)}\n")?
            text = ""
        }
    }
    for i in 0..513 { text.push("1İ") }
    std.sys.Stdio.write_out(idea_key(text))?
    0
}
''')
    reference = stage / "reference.rs"
    reference.write_text(rust.read_text() + r'''
fn main() {
    assert_eq!(char::UNICODE_VERSION, (17, 0, 0));
    for start in (0..0x110000).step_by(512) {
        let s: String = (start..start+512).filter_map(char::from_u32).collect();
        println!("{}", idea_key(&s));
    }
    print!("{}", idea_key(&"1İ".repeat(513)));
}
''')
    subprocess.run(["rustc", "--edition=2024", reference, "-o", stage / "ref"], cwd=root, check=True)
    for action in (["check"], ["test"], ["build", "-o", "probe"]):
        subprocess.run([blood, *action], cwd=stage, check=True)
    expected = subprocess.check_output([stage / "ref"])
    actual = subprocess.check_output([stage / "probe"])
    if actual != expected:
        raise SystemExit("Rust/Blood outcome keys differ")
    dest = Path("idea_key.blood")
    if sys.argv[4:] == ["--write"]:
        dest.write_bytes(generated)
    elif generated != dest.read_bytes():
        raise SystemExit("Stale idea_key.blood")
    print("Outcome keys matched Rust across all Unicode scalars and the expansion boundary")
