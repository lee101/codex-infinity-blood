"""Build reference fixtures from the whole Rust truncate module (trusted checkout only)."""

import json
import pathlib
import subprocess
import sys
import tempfile

src = (pathlib.Path(sys.argv[1]) / "utils/string/src/truncate.rs").resolve()
values = [
    "",
    "hello",
    "abcdef0123456789",
    "é",
    "漢字🙂abc🤖é",
    "a\nb\r\nc",
    "🥼é👩‍💻🙂😄",
    "price $9.50",
]
cases = [
    (text, n)
    for text in values
    for n in (0, 1, 2, 3, 4, 5, 7, 8, 9, 11, 14, 19, 100, 2**64 - 1)
]
program = r"""
#[path=SOURCE] mod truncate;
fn main(){
    for (text, n) in [CASES] {
        let (tokens, count) = truncate::truncate_middle_with_token_budget(text,n);
        for out in [truncate::truncate_middle_chars(text,n),truncate::truncate_middle_with_marker(text,n,"…"),tokens]{
            for byte in out.bytes(){ print!("{byte:02x}"); }
            println!();
        }
        println!("{}",count.map(|v|v.to_string()).unwrap_or_default());
    }
}
"""


def quote(s):
    return json.dumps(s, ensure_ascii=False)


program = program.replace("SOURCE", quote(str(src))).replace(
    "CASES", ",".join(f"({quote(s)},{n}usize)" for s, n in cases)
)
with tempfile.TemporaryDirectory() as folder:
    binary = pathlib.Path(folder) / "reference"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", binary, "-"],
        input=program,
        text=True,
        check=True,
    )
    result = iter(subprocess.check_output([binary], text=True).splitlines())


def blood(s):
    return quote(s).replace("$", "$$")


lines = [
    "// Rust reference vectors from utils/string/src/truncate.rs.",
    "namespace codex_utils_string",
]
for idx, (s, n) in enumerate(cases):
    if idx % 14 == 0:
        if idx:
            lines.append("}")
        lines.extend(["", f'test "UTF-8 truncation fixture {idx // 14}" {{'])
    chars, marker, tokens = (
        blood(bytes.fromhex(next(result)).decode()) for _ in range(3)
    )
    count = next(result)
    option = f".Some({count})" if count else ".None"
    lines.extend(
        [
            f"    assert truncate_middle_chars({blood(s)}, {n}) == {chars}",
            f'    assert truncate_middle_with_marker({blood(s)}, {n}, "…") == {marker}',
            f"    let t{idx} = truncate_middle_with_token_budget({blood(s)}, {n})",
            f"    assert t{idx}.0 == {tokens}",
            f"    assert t{idx}.1 == {option}",
        ]
    )
lines.append("}")
pathlib.Path("crates/codex_utils_string/truncate_parity.blood").write_text(
    "\n".join(lines) + "\n"
)
print(f"{len(cases) * 3} truncation comparisons")
