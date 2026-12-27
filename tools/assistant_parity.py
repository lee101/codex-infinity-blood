"""Compare combined citation and plan parsing at every character boundary."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(sys.argv[1]).resolve() / "utils/stream-parser/src"
cases = [
    "猫<oai-mem-citation>hidden</oai-mem-citation>🙂\n",
    "<proposed_plan>\nA<oai-mem-citation>a</oai-mem-citation>B\n</proposed_plan>\nnext",
    "<oai-mem-citation>\n<proposed_plan>\nx</oai-mem-citation><proposed_plan>\nplan",
    "<prop<oai-mem-citation>x</oai-mem-citation>osed_plan>\n猫\n</proposed_plan>",
    "<proposed_plan>\nopen <oai-mem-citation>partial",
    "one<oai-mem-citation>x</oai-mem-citation>two<oai-mem-citation>y</oai-mem-citation>",
    "unfinished <oai-mem-",
    "",
]


def quote(s):
    return json.dumps(s, ensure_ascii=False)


program = "".join(
    f"#[path={quote(str(src / (n + '.rs')))}] mod {n};pub use {n}::*;\n"
    for n in (
        "stream_text",
        "tagged_line_parser",
        "proposed_plan",
        "inline_hidden_tag",
        "citation",
        "assistant_text",
    )
)
program += (
    """
fn main(){
for source in """
    + quote(cases)
    + r"""{
 for mode in [false,true]{
    let mut parser=AssistantTextStreamParser::new(mode);
    let mut visible=String::new();
    let mut shown=String::new();
    let mut citations=Vec::new();
    for chunk in [parser.push_str(source),parser.finish()]{
        visible.push_str(&chunk.visible_text);
        citations.extend(chunk.citations);
        if !mode {shown.push_str(&chunk.visible_text)}
        for segment in chunk.plan_segments{
            use ProposedPlanSegment::*;
            match segment{
                Normal(t)|ProposedPlanDelta(t)=>shown.push_str(&t),
                ProposedPlanStart=>shown.push_str("Proposed plan\n"),
                ProposedPlanEnd=>(),
            }
        }
    }
    println!("{:?}",visible.as_bytes());
    println!("{:?}",shown.as_bytes());
    println!("{}",citations.len());
    for c in citations{println!("{:?}",c.as_bytes())}
 }
}
}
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


def read():
    return quote(bytes(json.loads(next(rows))).decode())


suite = ["namespace codex_infinity_blood"]
for i, s in enumerate(cases):
    for mode in ("false", "true"):
        visible, shown = read(), read()
        hidden = [read() for _ in range(int(next(rows)))]
        suite.append(f"""test "assistant text {i} planning {mode}" {{
    let s = {quote(s)}
    for i in 0..=s.len() {{
        if !s.is_char_boundary(i) {{ continue }}
        let parser = assistant_parser({mode})
        let a = parser.push_str(s[0..i].clone())
        let b = parser.push_str(s[i..s.len()].clone())
        let c = parser.finish()
        let text = a.render()
        text.push(b.render())
        text.push(c.render())
        assert text == {shown}
        a.visible_text.push(b.visible_text)
        a.visible_text.push(c.visible_text)
        assert a.visible_text == {visible}
        a.citations.append_cloned(b.citations)
        a.citations.append_cloned(c.citations)
        assert a.citations.len() == {len(hidden)}""")
        for k, h in enumerate(hidden):
            suite.append(f"        assert a.citations[{k}] == {h}")
        suite.append("        assert parser.finish().is_empty()\n    }\n}")
assert next(rows, None) is None
Path("assistant_parity.blood").write_text("\n".join(suite) + "\n")
print(2 * sum(len(s) + 1 for s in cases), "combined assistant splits")
