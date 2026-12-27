"""Compile the Codex RectExt implementation against a four-field Ratatui layout binding."""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler = sys.argv[1:]
root = Path(root)
versions = re.findall(
    r'^name = "ratatui-core"\nversion = "([^"]+)"',
    (root / "Cargo.lock").read_text(),
    re.MULTILINE,
)
if versions != ["0.1.2"]:
    raise SystemExit("Review the Ratatui Rect binding for this Cargo.lock")
# Public Rect fields from ratatui-core 0.1.2 src/layout/rect.rs.
# Codex constructs these directly without calling the Ratatui constructor.
binding = "pub struct Rect {pub x:u16,pub y:u16,pub width:u16,pub height:u16}\n"
src = (root / "tui/src/render/mod.rs").read_text()
assert src.startswith("use ratatui::layout::Rect;")
decl = src.index("#[derive")
assert all(
    not line or line.startswith(("pub(crate) mod ", "mod "))
    for line in src.splitlines()[1 : src[:decl].count("\n")]
)
unit = binding + src[decl:]
cases = [
    (0, 0, 0, 0, 0, 0, 0, 0),
    (1, 2, 80, 24, 1, 2, 1, 2),
    (65534, 65535, 10, 1, 2, 3, 4, 5),
    (65535, 65535, 65535, 65535, 65535, 65535, 65535, 65535),
]
for size in [0, 1, 2, 12, 127, 255, 2048, 65534, 65535]:
    for delta in [0, 1, 2, 128, 32768, 65535]:
        cases.append((size, size, size, size, delta, delta, delta, delta))
oracle = (
    unit
    + "\nfn main(){for (x,y,width,height,t,l,b,r) in ["
    + ",".join(map(str, cases))
    + """]{
 let area=Rect{x,y,width,height}.inset(Insets::tlbr(t,l,b,r));
 println!("{} {} {} {}",area.x,area.y,area.width,area.height);
}}"""
)
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "layout.rs"
    path.write_text(unit)
    code = subprocess.check_output(
        [compiler, "module", path, "codex_infinity_blood.layout"], text=True
    )
    exe = path.with_suffix("")
    subprocess.run(
        ["rustc", "--edition=2024", "-o", exe, "-"], input=oracle, text=True, check=True
    )
    rows = subprocess.check_output([exe], text=True).splitlines()
suite = [
    "namespace codex_infinity_blood.layout",
    'test "Rust RectExt handles narrow and saturated terminal dimensions" {',
]
for i, ((x, y, w, h, t, l, b, r), row) in enumerate(zip(cases, rows, strict=True)):
    a, c, d, e = row.split()
    inset = (
        f"Insets.vh({t},{l})" if t == b and l == r else f"Insets.tlbr({t},{l},{b},{r})"
    )
    suite.extend(
        [
            f"    let area{i} = Rect {{ x: {x}, y: {y}, width: {w}, height: {h} }}.inset({inset})",
            f"    assert area{i}.x == {a} && area{i}.y == {c} && area{i}.width == {d} && area{i}.height == {e}",
        ]
    )
suite.append("}")
Path("layout.blood").write_text(code)
Path("layout_parity.blood").write_text("\n".join(suite) + "\n")
print(len(rows), "layout comparisons")
