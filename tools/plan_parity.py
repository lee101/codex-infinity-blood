"""Compare visible text and ordered plan boundaries at every UTF-8 split."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(sys.argv[1]).resolve() / "utils/stream-parser/src"
cases = [
    "",
    "plain text",
    "not <proposed_plan> a tag\n",
    "<propo",
    "  <proposed_plan>  \r\n1. first\r\n</proposed_plan>\nnext",
    "猫\n<proposed_plan>\n1 🐱\n</proposed_plan>",
    "\u2003<proposed_plan>\u00a0\nhello",
    "<proposed_plan>",
    "</proposed_plan>\ntest",
    "<proposed_plan>\n<proposed_plan>\n</proposed_plan>\ntext",
    "<proposed_plan>\nOne\n</proposed_plan>\n<proposed_plan>\nTwo\n",
    "   \n<proposed_plan> in text\n</proposed_plan>\n",
]


def quote(value):
    return json.dumps(value, ensure_ascii=False)


program = "".join(
    f"#[path={quote(str(src / (name + '.rs')))}] mod {name};pub use {name}::*;\n"
    for name in ["stream_text", "tagged_line_parser", "proposed_plan"]
)
program += (
    "fn main(){for source in "
    + quote(cases)
    + r"""{
    let mut parser=ProposedPlanParser::new();
    let mut visible=String::new();
    let mut shown=String::new();
    for chunk in [parser.push_str(source),parser.finish()]{
        visible.push_str(&chunk.visible_text);
        for segment in chunk.extracted{
            use ProposedPlanSegment::*;
            match segment{
                Normal(t)|ProposedPlanDelta(t)=>shown.push_str(&t),
                ProposedPlanStart=>shown.push_str("[START]"),
                ProposedPlanEnd=>shown.push_str("[END]"),
            }
        }
    }
    println!("{:?}",visible.as_bytes());
    println!("{:?}",shown.as_bytes());
    assert_eq!(strip_proposed_plan_blocks(source),visible);
    match extract_proposed_plan_text(source){
        None=>println!("null"),
        Some(t)=>println!("{:?}",t.as_bytes()),
    }
}}
"""
)
with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / "oracle"
    subprocess.run(
        ["rustc", "-Awarnings", "--edition=2024", "-o", binary, "-"],
        input=program,
        text=True,
        check=True,
    )
    rows = iter(subprocess.check_output([binary], text=True).splitlines())
suite = [
    """namespace codex_infinity_blood
priv fn plan_parts(mut parts: str, out: codex_utils_stream_parser.StreamTextChunk<codex_utils_stream_parser.ProposedPlanSegment>) {
    for part in out.extracted {
        match part {
            .VNormal(t) => { parts.push(t) },
            .VProposedPlanDelta(t) => { parts.push(t) },
            .VProposedPlanStart => { parts.push("[START]") },
            .VProposedPlanEnd => { parts.push("[END]") },
        }
    }
}
test "proposed plan chunk boundaries match Codex" {"""
]
for j, text in enumerate(cases):
    visible, shown = [bytes(json.loads(next(rows))).decode() for _ in range(2)]
    result = json.loads(next(rows))
    expected = ".None" if result is None else f".Some({quote(bytes(result).decode())})"
    suite.append(f"""    let text{j} = {quote(text)}
    assert codex_utils_stream_parser.strip_proposed_plan_blocks(text{j}) == {quote(visible)}
    assert codex_utils_stream_parser.extract_proposed_plan_text(text{j}) == {expected}
    for i in 0..=text{j}.len() {{
        if !text{j}.is_char_boundary(i) {{ continue }}
        let parser = codex_utils_stream_parser.ProposedPlanParser.new()
        let first = parser.push_str(text{j}[0..i].clone())
        let last = parser.push_str(text{j}[i..text{j}.len()].clone())
        let tail = parser.finish()
        let parts = ""
        plan_parts(mut parts, first)
        plan_parts(mut parts, last)
        plan_parts(mut parts, tail)
        assert parts == {quote(shown)}
        let visible = first.visible_text.clone()
        visible.push(last.visible_text)
        visible.push(tail.visible_text)
        assert visible == {quote(visible)}
        assert parser.finish().is_empty()
    }}""")
suite.append("}")
Path("plan_parity.blood").write_text("\n".join(suite) + "\n")
print(sum(len(s) + 1 for s in cases), "plan split points")
