"""Compare combined citation and plan parsing at every character boundary."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(sys.argv[1]).resolve() / "utils/stream-parser/src"
inline_cases = [
    "a<b>one</b>b<c>猫猫test犬犬",
    "猫猫first犬犬<b>later</b>",
    "猫猫犬犬猫猫犬犬",
    "<b>x</c>y</b>尾猫",
    "unclosed<b>日本語",
    "🐾猫犬猫",
    "",
]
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
    // Derive the constructor acceptance table from Rust, including errors
    // in the second spec. Suppress diagnostics only for expected panics.
    let original=std::panic::take_hook();
    std::panic::set_hook(Box::new(|_|{}));
    for case in ["valid","empty","open","close"] {
        let mut specs=vec![];
        if case!="empty" {
            specs.push(InlineTagSpec{tag:1u64,open:"<a>",close:"</a>"});
            specs.push(InlineTagSpec{tag:2u64,open:if case=="open"{""}else{"<b>"},close:if case=="close"{""}else{"</b>"}});
        }
        println!("{}",std::panic::catch_unwind(||InlineHiddenTagParser::new(specs)).is_ok());
    }
    std::panic::set_hook(original);
for source in INLINE_INPUTS {
    for (i,_) in source.char_indices().chain([(source.len(),' ')]) {
      // Include the two-way split and every possible third chunk, even empty ones.
      let ends=source.char_indices().map(|(j,_)|j).chain([source.len()]).filter(|&j|j>=i);
      for end in [None].into_iter().chain(ends.map(Some)) {
        let mut parser=InlineHiddenTagParser::new(vec![
            InlineTagSpec{tag:1u64,open:"<",close:">"},
            InlineTagSpec{tag:2,open:"<b>",close:"</b>"},
            InlineTagSpec{tag:3,open:"<b>",close:"</c>"},
            InlineTagSpec{tag:4,open:"猫猫",close:"犬犬"},
        ]);
        let mut trace=String::new();
        let j=end.unwrap_or(source.len());
        let mut chunks=vec![parser.push_str(&source[..i]),parser.push_str(&source[i..j])];
        if end.is_some() {chunks.push(parser.push_str(&source[j..]));}
        chunks.extend([parser.finish(),parser.finish()]);
        for chunk in chunks {
            trace.push_str(&format!("V{}:{}",chunk.visible_text.len(),chunk.visible_text));
            for hidden in chunk.extracted {
                trace.push_str(&format!("T{}:{}:{}",hidden.tag,hidden.content.len(),hidden.content));
            }
            trace.push('/');
        }
        println!("{:?}",trace.as_bytes());
      }
    }
}
for source in """.replace("INLINE_INPUTS", quote(inline_cases))
    + quote(cases)
    + r"""{
 for mode in [false,true]{
    for (i,_) in source.char_indices().chain([(source.len(),' ')]) {
        let mut parser=AssistantTextStreamParser::new(mode);
        let mut trace=String::new();
        for chunk in [parser.push_str(&source[..i]), parser.push_str(&source[i..]), parser.finish(), parser.finish()] {
            trace.push_str(&format!("V{}:{}",chunk.visible_text.len(),chunk.visible_text));
            for c in chunk.citations {trace.push_str(&format!("C{}:{c}",c.len()));}
            for segment in chunk.plan_segments {
                use ProposedPlanSegment::*;
                match segment {
                    Normal(t)=>trace.push_str(&format!("N{}:{t}",t.len())),
                    ProposedPlanStart=>trace.push('S'),
                    ProposedPlanDelta(t)=>trace.push_str(&format!("D{}:{t}",t.len())),
                    ProposedPlanEnd=>trace.push('E'),
                }
            }
            trace.push('/');
        }
        println!("{:?}",trace.as_bytes());
    }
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
    outcomes = {
        case: json.loads(next(rows)) for case in ("valid", "empty", "open", "close")
    }


def read():
    return quote(bytes(json.loads(next(rows))).decode())


suite = ["namespace codex_infinity_blood"]
two_chunks = sum(len(s) + 1 for s in inline_cases)
three_chunks = sum((len(s) + 1) * (len(s) + 2) // 2 for s in inline_cases)
inline_count = two_chunks + three_chunks
traces = [bytes(json.loads(next(rows))).decode() for _ in range(inline_count)]
for i, s in enumerate(cases):
    for mode in ("false", "true"):
        traces.extend(bytes(json.loads(next(rows))).decode() for _ in range(len(s) + 1))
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
        let text = render_assistant(a)
        text.push(render_assistant(b))
        text.push(render_assistant(c))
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

# Run an independent executable to compare the exact per-call stream. Length
# prefixes keep text containing separators unambiguous. Do not ship the traces.
driver = """namespace codex_infinity_blood
fn record(mut trace: str, chunk: codex_utils_stream_parser.AssistantTextChunk) {
    let v = chunk.visible_text
    trace.push("V${v.len()}:$v")
    for c in chunk.citations { trace.push("C${c.len()}:$c") }
    for segment in chunk.plan_segments {
        match segment {
            .VNormal(t) => trace.push("N${t.len()}:$t"),
            .VProposedPlanStart => trace.push("S"),
            .VProposedPlanDelta(t) => trace.push("D${t.len()}:$t"),
            .VProposedPlanEnd => trace.push("E"),
        }
    }
    trace.push("/")
}
pub fn main() needs { std.sys.Stdio, std.sys.Env } fails { std.sys.IoError } {
    let bytes = std.bytes.Bytes.new()
    bytes.push_str("<oai-mem-citation>held")
    bytes.push_byte(231)
    for lossy in [false, true] {
        let d = codex_utils_stream_parser.Utf8StreamParser.new(codex_utils_stream_parser.CitationStreamParser.new())
        let first = d.push_bytes<str, codex_utils_stream_parser.CitationStreamParser>(bytes.view_of())
        assert first is .Ok(_)
        let pending = d.finish<str, codex_utils_stream_parser.CitationStreamParser>()
        assert pending is .Err(.VIncompleteUtf8AtEof)
        if lossy {
            let parser = codex_utils_stream_parser.Utf8StreamParser.into_inner_lossy(move d)
            let tail = parser.finish()
            assert tail.extracted.len() == 1
            assert tail.extracted[0] == "held"
        } else {
            let strict = codex_utils_stream_parser.Utf8StreamParser.into_inner(move d)
            assert strict is .Err(.VIncompleteUtf8AtEof)
        }
    }
    let args = std.os.args()
    if !args.is_empty() {
        let specs = Vec.new<codex_utils_stream_parser.InlineTagSpec<u64>>()
        if args[0] != "empty" {
            specs.push(codex_utils_stream_parser.InlineTagSpec { tag: 1, open: "<a>", close: "</a>" })
            let left = if args[0] == "open" { "" } else { "<b>" }
            let right = if args[0] == "close" { "" } else { "</b>" }
            specs.push(codex_utils_stream_parser.InlineTagSpec { tag: 2, open: move left, close: move right })
        }
        let parser = codex_utils_stream_parser.InlineHiddenTagParser.new<u64>(move specs)
        std.sys.Stdio.write_out("${parser.specs.len()}")?
        return
    }
    for text in INLINE_INPUTS {
        for i in 0..=text.len() {
            if !text.is_char_boundary(i) { continue }
            for split in i..=(text.len()+1) {
                let extra = split != i
                let j = if extra { split-1 } else { text.len() }
                if !text.is_char_boundary(j) { continue }
                let specs = Vec.new<codex_utils_stream_parser.InlineTagSpec<u64>>()
                specs.push(codex_utils_stream_parser.InlineTagSpec { tag: 1, open: "<", close: ">" })
                specs.push(codex_utils_stream_parser.InlineTagSpec { tag: 2, open: "<b>", close: "</b>" })
                specs.push(codex_utils_stream_parser.InlineTagSpec { tag: 3, open: "<b>", close: "</c>" })
                specs.push(codex_utils_stream_parser.InlineTagSpec { tag: 4, open: "猫猫", close: "犬犬" })
                let parser = codex_utils_stream_parser.InlineHiddenTagParser.new<u64>(move specs)
                let trace = ""
                let calls: u64 = if extra { 5 } else { 4 }
                for n in 0..calls {
                    let chunk = if n == 0 { parser.push_str(text[0..i].clone()) } else if n == 1 { parser.push_str(text[i..j].clone()) } else if n == 2 && extra { parser.push_str(text[j..text.len()].clone()) } else { parser.finish() }
                    trace.push("V${chunk.visible_text.len()}:${chunk.visible_text}")
                    for h in chunk.extracted {
                        trace.push("T${h.tag}:${h.content.len()}:${h.content}")
                    }
                    trace.push("/")
                }
                std.sys.Stdio.write_out("${trace.len()}:$trace")?
            }
        }
    }
    for text in CASES {
        for mode in [false,true] {
            for i in 0..=text.len() {
                if !text.is_char_boundary(i) { continue }
                let parser = codex_utils_stream_parser.AssistantTextStreamParser.new(mode)
                let trace = ""
                record(mut trace, parser.push_str(text[0..i].clone()))
                record(mut trace, parser.push_str(text[i..text.len()].clone()))
                record(mut trace, parser.finish())
                record(mut trace, parser.finish())
                std.sys.Stdio.write_out("${trace.len()}:$trace")?
            }
        }
    }
}
""".replace("CASES", quote(cases)).replace("INLINE_INPUTS", quote(inline_cases))
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text(
        'Package { name: "codex_infinity_blood", version: "0.1.0", deps: [Dep { name: "codex_utils_stream_parser", caps: [] }], entry: "codex_infinity_blood.main" }\n'
    )
    # Keep the release probe independent of all CLI wrappers.
    shutil.copy("workspace.blood", stage)
    shutil.copytree("crates/codex_utils_stream_parser", stage / "crates/codex_utils_stream_parser", ignore=shutil.ignore_patterns(".blood"))
    (stage / "main.blood").write_text(driver)
    subprocess.run(
        [
            sys.argv[2] if len(sys.argv) > 2 else "blood",
            "build",
            "--release",
            "-o",
            "probe",
        ],
        cwd=stage,
        check=True,
    )
    for case, accepted in outcomes.items():
        result = subprocess.run(
            [stage / "probe", case],
            check=False,
            capture_output=True,
            timeout=10,
            cwd=stage,
        )
        valid = result.returncode == 0 and result.stdout == b"2"
        rejected = result.returncode != 0 and b"assert" in result.stderr.lower()
        if not (valid if accepted else rejected):
            raise SystemExit(
                f"delimiter mismatch {case}: {result.returncode} {result.stderr[:200]!r}"
            )
    print(len(outcomes), "release constructor outcomes matched Rust")
    actual = subprocess.check_output([stage / "probe"])
    pos = 0
    for i, trace in enumerate(traces):
        payload = trace.encode()
        want = str(len(payload)).encode() + b":" + payload
        if not actual.startswith(want, pos):
            raise SystemExit(
                f"assistant stream mismatch at split case {i}: expected {want!r}, got {actual[pos : pos + len(want)]!r}"
            )
        pos += len(want)
    if pos != len(actual):
        raise SystemExit("unexpected extra assistant chunks")
print(two_chunks, "two-way and", three_chunks, "three-way inline splits")
print(
    two_chunks * 4 + three_chunks * 5, "competing tag push/flush results matched Rust"
)
print(
    (len(traces) - inline_count) * 4,
    "individual assistant push/flush results matched Rust",
)
