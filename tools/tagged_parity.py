"""Compare every emitted tagged segment with Codex, including flush timing."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

source = Path(sys.argv[1]).resolve() / "utils/stream-parser/src/tagged_line_parser.rs"
texts = [
    "猫\n<a>\nx\n</b>\n</a>\n<b>\ny",
    "\u2003<b>\r\n<a>\n</b>  ",
    "</a>\n<a>\n</a>\n<a>",
    "<a> inline\n\n<b>\n🦀\n</",
    "  <a>  \n  </a>\nplain",
]
inputs = json.dumps(texts, ensure_ascii=False)
rust = f"#[path={json.dumps(str(source))}] mod parser; use parser::*;\n"
rust += (
    "fn main(){ for text in "
    + inputs
    + r""" {
    for (cut, _) in text.char_indices().chain([(text.len(), ' ')]) {
        let mut p=TaggedLineParser::new(vec![
            TagSpec{open:"<a>", close:"</a>", tag:1u64},
            TagSpec{open:"<b>", close:"</b>", tag:2u64}]);
        let mut trace=String::new();
        for parts in [p.parse(&text[..cut]), p.parse(&text[cut..]), p.finish(), p.finish()] {
            use TaggedLineSegment::*;
            for part in parts {
                trace.push_str(&match part {
                    Normal(s)=>format!("N{s}|"),
                    TagStart(t)=>format!("S{t}|"),
                    TagDelta(t,s)=>format!("D{t}{s}|"),
                    TagEnd(t)=>format!("E{t}|"),
                });
            }
            trace.push('/');
        }
        println!("{:?}",trace.as_bytes());
    }
}}
"""
)
with tempfile.TemporaryDirectory() as directory:
    binary = Path(directory) / "oracle"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", binary, "-"],
        input=rust,
        text=True,
        check=True,
    )
    rows = subprocess.check_output([binary], text=True).splitlines()
expected = [bytes(json.loads(line)).decode() for line in rows]
assert len(expected) == sum(len(s) + 1 for s in texts)
blood = """namespace codex_infinity_blood

priv fn trace_tags(mut trace: str, parts: Vec<codex_utils_stream_parser.TaggedLineSegment<u64>>) {
    for part in parts {
        match part {
            .VNormal(s) => trace.push("N$s|"),
            .VTagStart(t) => trace.push("S$t|"),
            .VTagDelta(t, s) => trace.push("D$t$s|"),
            .VTagEnd(t) => trace.push("E$t|"),
        }
    }
    trace.push("/")
}

test "tagged lines match Rust per push and flush" {
    let expected = EXPECTED
    let n: u64 = 0
    for text in INPUTS {
        for i in 0..=text.len() {
            if !text.is_char_boundary(i) { continue }
            let parser = codex_utils_stream_parser.TaggedLineParser.new<u64>([
                codex_utils_stream_parser.TagSpec { open: "<a>", close: "</a>", tag: 1 },
                codex_utils_stream_parser.TagSpec { open: "<b>", close: "</b>", tag: 2 }
            ])
            let trace = ""
            trace_tags(mut trace, parser.parse(text[0..i].clone()))
            trace_tags(mut trace, parser.parse(text[i..text.len()].clone()))
            trace_tags(mut trace, parser.finish())
            trace_tags(mut trace, parser.finish())
            assert trace == expected[n]
            n += 1
        }
    }
    assert n == expected.len()
}
"""
Path("tagged_parity.blood").write_text(
    blood.replace("INPUTS", inputs).replace(
        "EXPECTED", json.dumps(expected, ensure_ascii=False, indent=8)
    )
)
print(len(expected), "two-tag stream split points")
