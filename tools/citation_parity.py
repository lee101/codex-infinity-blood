"""Test all two-chunk boundaries against the Rust stream parser's final output."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(sys.argv[1]).resolve() / "utils/stream-parser/src"
cases = [
    "",
    "plain text",
    "end <oai-mem-",
    "猫<oai-mem-citation>first</oai-mem-citation>😃",
    "a<oai-mem-citation>open",
    "<oai-mem-citation></oai-mem-citation>",
    "a<oai-mem-citation>one</oai-mem-citation><oai-mem-citation>two</oai-mem-citation>z",
    "x</oai-mem-citation>",
    "<oai-mem-citation>one<oai-mem-citation>two</oai-mem-citation>x",
    "<<oai-mem-citation>𐐀</oai-mem-",
    "<oai-mem-猫>",
    "a\nb\r\n<oai-mem-citation>1\n2</oai-mem-citation>\n",
]


def literal(s):
    return json.dumps(s, ensure_ascii=False)


program = "".join(
    f"#[path={literal(str(src / (name + '.rs')))}] mod {name};pub use {name}::*;\n"
    for name in ["stream_text", "inline_hidden_tag", "citation"]
)
program += (
    "fn main(){for text in "
    + literal(cases)
    + '{let (visible,hidden)=strip_citations(text);println!("{:?}",visible.as_bytes());println!("{}",hidden.len());for x in hidden{println!("{:?}",x.as_bytes());}}}'
)
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "reference"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", exe, "-"],
        input=program,
        text=True,
        check=True,
    )
    lines = iter(subprocess.check_output([exe], text=True).splitlines())


def decode():
    return bytes(json.loads(next(lines))).decode()


suite = [
    "namespace codex_infinity_blood",
    "",
    'test "all citation split points agree with Rust" {',
]
for i, text in enumerate(cases):
    visible = decode()
    hidden = [decode() for _ in range(int(next(lines)))]
    name = f"input{i}"
    suite += [
        f"    let {name} = {literal(text)}",
        f"    let whole{i} = codex_utils_stream_parser.strip_citations({name})",
        f"    assert whole{i}.0 == {literal(visible)}",
        f"    assert whole{i}.1.len() == {len(hidden)}",
        *(f"    assert whole{i}.1[{k}] == {literal(v)}" for k, v in enumerate(hidden)),
        f"    for i in 0..={name}.len() {{",
        f"        if !{name}.is_char_boundary(i) {{ continue }}",
        "        let parser = new_citations()",
        f"        let out = parser.push_str({name}[0..i].clone())",
        f"        let next = parser.push_str({name}[i..{name}.len()].clone())",
        "        let tail = parser.finish()",
        "        out.visible_text.push(next.visible_text)",
        "        out.visible_text.push(tail.visible_text)",
        "        out.extracted.append_cloned(next.extracted)",
        "        out.extracted.append_cloned(tail.extracted)",
        f"        assert out.visible_text == {literal(visible)}",
        f"        assert out.extracted.len() == {len(hidden)}",
    ]
    for k, v in enumerate(hidden):
        suite.append(f"        assert out.extracted[{k}] == {literal(v)}")
    suite.append("    }")
suite.append("}")
Path("citation_parity.blood").write_text("\n".join(suite) + "\n")
print(sum(len(text) + 1 for text in cases), "citation split points")
