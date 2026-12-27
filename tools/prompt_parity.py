"""Compare stdin decoding and context formatting with the original exec code."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler = sys.argv[1:]
source = Path(root) / "exec/src/lib.rs"
src = source.read_text()
decl = subprocess.check_output(
    [compiler, "display", source, "codex_infinity_blood", "PromptDecodeError"]
)
context = subprocess.check_output(
    [
        compiler,
        "slice",
        source,
        "codex_infinity_blood.stdin_text",
        "prompt_with_stdin_context",
    ]
)
program = src[
    src.index("enum PromptDecodeError {") : src.index("fn read_prompt_from_stdin(")
]
program += src[
    src.index("fn prompt_with_stdin_context(") : src.index("fn resolve_prompt(")
]
program += """
fn main() {
    for input in std::io::stdin().lines() {
        let raw=input.unwrap();
        let bytes:Vec<u8>=raw.as_bytes().chunks_exact(2).map(|pair|u8::from_str_radix(std::str::from_utf8(pair).unwrap(),16).unwrap()).collect();
        let result=match decode_prompt_bytes(&bytes){
            Ok(s)=>format!("+{}",prompt_with_stdin_context("prompt",&s)),
            Err(e)=>format!("-{e}"),
        };
        for byte in result.bytes(){print!("{byte:02x}");}
        println!();
    }
}
"""
samples = [
    b"",
    b"abc\xff",
    b"\x80",
    b"\xf0\x9f",
    b"\xc0\xaf",
    b"\x00\x00\xfe\xff",
    b"\xff\xfe\0\0",
]
for marker, enc in [
    (b"", "utf-8"),
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
]:
    for text in ["", "a", "猫🙂", "line\n", "line\r\n", "\ufeffa"]:
        samples.append(marker + text.encode(enc))
    if enc.startswith("utf-16"):
        samples.append(marker + b"x")
        for unit in [0xD800, 0xDFFF, 0xDBFF, 0xDC00]:
            samples.append(marker + chr(unit).encode(enc, errors="surrogatepass"))
samples += [b"\xef\xbb\xbf" + s for s in [b"xyz\xff", b"\xff\xfea\0", b"\xff\xfe\0\0"]]
with tempfile.TemporaryDirectory() as td:
    binary = Path(td) / "oracle"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", binary, "-"],
        input=program,
        text=True,
        check=True,
    )
    answers = subprocess.check_output(
        [binary], input="".join(s.hex() + "\n" for s in samples), text=True
    ).splitlines()

suite = [
    """namespace codex_infinity_blood

priv fn prompt_trace(input: std.bytes.Bytes) -> str {
    match decode_prompt(input) {
        .Ok(s) => {
            let body = codex_infinity_blood.stdin_text.prompt_with_stdin_context("prompt", s)
            "+$body"
        },
        .Err(e) => "-${e.display_text()}",
    }
}
"""
]
for i, (sample, answer) in enumerate(zip(samples, answers, strict=True)):
    suite.extend([f'test "stdin prompt {i}" {{', "    let b = std.bytes.Bytes.new()"])
    suite.extend(f"    b.push_byte({v})" for v in sample)
    expected = json.dumps(bytes.fromhex(answer).decode(), ensure_ascii=False)
    suite.extend([f"    assert prompt_trace(b) == {expected}", "}", ""])
Path("prompt_errors.blood").write_bytes(decl)
Path("stdin_text.blood").write_bytes(context)
Path("prompt_parity.blood").write_text("\n".join(suite))
print(len(samples), "stdin prompt comparisons")
