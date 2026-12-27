"""Check incremental UTF-8 decoding, invalid byte offsets and rollback with Codex."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

base = Path(sys.argv[1]).resolve() / "utils/stream-parser/src"
decl = subprocess.check_output(
    [
        sys.argv[2],
        "display",
        base / "utf8_stream.rs",
        "codex_infinity_blood",
        "Utf8StreamParserError",
    ],
    text=True,
)
program = "".join(
    f"#[path={json.dumps(str(base / (name + '.rs')))}] mod {name}; pub use {name}::*;\n"
    for name in ("stream_text", "utf8_stream")
)
program += """
struct Echo;
impl StreamTextParser for Echo{
 type Extracted=();
 fn push_str(&mut self,s:&str)->StreamTextChunk<()>{StreamTextChunk{visible_text:s.into(),extracted:vec![]}}
 fn finish(&mut self)->StreamTextChunk<()>{StreamTextChunk::default()}
}
fn emit(result:Result<StreamTextChunk<()>,Utf8StreamParserError>){
 let value=match result{Ok(t)=>format!("+{}",t.visible_text),Err(e)=>format!("-{e}")};
 println!("{:?}",value.as_bytes());
}
fn main(){
"""
cases = []
for s in ["x¢猫😅y", "\u0080\u07ff\u0800\ud7ff\ue000\uffff\U00010000\U0010ffff"]:
    data = s.encode()
    cases.extend([[data[:i], data[i:]] for i in range(len(data) + 1)])
    cases.append([bytes([b]) for b in data])
for seq in [
    "80",
    "bf",
    "c0",
    "c1",
    "c2",
    "e0",
    "e09f",
    "eda0",
    "f0",
    "f08f",
    "f490",
    "f580",
    "ff",
    "e18041",
    "f1808041",
]:
    cases.append([b"abc" + bytes.fromhex(seq), b"!"])
cases += [
    [b"\xe7", b"\x8cX", b"\x8c\xab"],
    [b"\xf0\x90", b"\x80\x80\xff", b"\x80\x80"],
    [b"\xf0\x90\x80"],
    [b"\xe0\xa0"],
    [b"\xc2"],
]
for case in cases:
    program += "{let mut p=Utf8StreamParser::new(Echo);"
    for chunk in case:
        program += f"emit(p.push_bytes(&{list(chunk)}));"
    program += "emit(p.finish());}\n"
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "reference"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", exe, "-"],
        input=program + "}",
        text=True,
        check=True,
    )
    rows = iter(subprocess.check_output([exe], text=True).splitlines())

suite = [
    "namespace codex_infinity_blood",
    "",
    """priv fn trace_utf8(result: Result<str, Utf8StreamParserError>) -> str {
    match result {
        .Ok(s) => "+$s",
        .Err(e) => "-${e.display_text()}",
    }
}
""",
]
for i, case in enumerate(cases):
    suite += [
        f'test "UTF8 stream {i}" {{',
        "    let d = new_utf8()",
        "    let b = std.bytes.Bytes.new()",
    ]
    for chunk in case + [None]:
        if chunk is not None:
            suite += ["    b.clear()"] + [f"    b.push_byte({v})" for v in chunk]
        call = "d.finish()" if chunk is None else "d.feed(b.view_of())"
        expected = bytes(json.loads(next(rows))).decode()
        suite.append(
            f"    assert trace_utf8({call}) == {json.dumps(expected, ensure_ascii=False)}"
        )
    suite.append("}")
assert next(rows, None) is None
Path("utf8_errors.blood").write_text(decl)
Path("utf8_parity.blood").write_text("\n".join(suite) + "\n")
print(len(cases), "UTF-8 streams", sum(len(c) + 1 for c in cases), "decoder results")
