"""Compare terminal text, per-line semantic span runs, and errors offline."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path

RUST = r"""
use codex_mermaid::{Role, render, render_spans};
use std::fmt::Write;
use std::io::Read;
use unicode_width::UnicodeWidthStr;

fn main() {
    let mut input = String::new();
    std::io::stdin().read_to_string(&mut input).unwrap();
    for row in input.split('\x1e') {
        let (width, source) = row.split_once('\t').unwrap();
        let width = width.parse().unwrap();
        match (render(source, width), render_spans(source, width)) {
            (Err(a),Err(b)) => {
                assert_eq!(a,b);
                println!("0\t{a:?}");
            }
            (Ok(text),Ok(lines)) => {
                let columns = text.lines().map(UnicodeWidthStr::width).max().unwrap();
                let mut out = format!("{columns}\t");
                for byte in text.bytes() { write!(out,"{byte:02x}").unwrap(); }
                for line in lines {
                    out.push('/');
                    for span in line {
                        out.push(match span.role {Role::Node=>'N', Role::Edge=>'E', Role::Text=>'T'});
                        for byte in span.text.bytes() { write!(out,"{byte:02x}").unwrap(); }
                    }
                }
                println!("{out}");
            }
            _ => panic!("inconsistent Rust result"),
        }
    }
}
"""

BLOOD = r"""
namespace probe

priv fn error_name(e: codex_mermaid.RenderError) -> str {
    match e {
        .Unsupported => "Unsupported",
        .Limit => "Limit",
        .TooWide => "TooWide",
    }
}

priv fn compare(source: str, width: u64) -> str {
    let text = try codex_mermaid.render(source,width)
    let rows = try codex_mermaid.render_spans(source,width)
    if text is .Err(a) {
        if rows is .Err(b) && a == b { return error_name(a) }
        return "inconsistent Blood error"
    }
    let .Ok(plain) = text else { return "missing text" }
    let .Ok(lines) = rows else { return "missing spans" }
    let out = std.enc.hex_str(plain)
    for line in lines {
        out.push("/")
        for span in line {
            out.push(match span.role { .Node => "N", .Edge => "E", .Text => "T" })
            out.push(std.enc.hex_str(span.text))
        }
    }
    move out
}

pub fn main() fails { std.sys.IoError, std.Malformed } {
    provide { std.sys.Host } {
        let text = std.sys.Stdio.read_all_bytes(16777216)?.to_str()?
        for row in text.split("\x1e") {
            let item = std.text.split_once(row,"\t") catch { _ => { return } }
            let width = std.num.parse_u64(item.before) catch { _ => { return } }
            let output = compare(item.after,width)
            std.sys.Stdio.write_out("$output\n")?
        }
    }
}
"""


def oracle(stage, root):
    cargo = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    width = next(
        (cargo / "registry/src").glob("*/unicode-width-0.2.1/src/lib.rs"), None
    )
    if not width:
        raise SystemExit("Missing cached unicode-width-0.2.1")
    (stage / "oracle.rs").write_text(RUST)

    def compile_rust(*args):
        subprocess.run(["rustc", *args], cwd=stage, check=True, timeout=90)

    compile_rust(
        "--edition=2021",
        "--crate-type=rlib",
        "--crate-name=unicode_width",
        "--cfg",
        'feature="cjk"',
        width.resolve(),
    )
    link = ["--extern", "unicode_width=libunicode_width.rlib"]
    compile_rust(
        "--edition=2024",
        "--crate-type=rlib",
        "--crate-name=codex_mermaid",
        *link,
        root / "mermaid/src/lib.rs",
    )
    compile_rust(
        "--edition=2024",
        *link,
        "--extern",
        "codex_mermaid=libcodex_mermaid.rlib",
        "-L",
        ".",
        "oracle.rs",
    )
    return stage / "oracle"


def consumer(stage, blood):
    folder = Path("crates/codex_mermaid")
    shutil.copytree(
        folder, stage / folder, ignore=shutil.ignore_patterns("*tests.blood")
    )
    (stage / "workspace.blood").write_text('Workspace { members: [".", "crates/*"] }\n')
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main", '
        'deps: [Dep { name: "codex_mermaid", caps: [] }] }\n'
    )
    (stage / "main.blood").write_text(BLOOD)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True, timeout=120)
    return stage / "probe"


DIRECTIONS = ("TD", "BT", "LR", "RL")


def graphs():
    edges = [f"{a}-->{b};" for a, b in product("ABC", repeat=2)]
    for mask in range(512):
        body = "".join(edge for i, edge in enumerate(edges) if mask & (1 << i))
        for direction in DIRECTIONS:
            yield 100, f"graph {direction}; A; B; C;{body}"


def examples():
    yield "flowchart TD; A[猫;X]"
    yield "graph TD; A[\u17d8]"
    yield "graph\u2003LR; A --> B"
    for direction in DIRECTIONS:
        prefix = f"flowchart {direction}; "
        yield prefix + 'A([Start]) -->|"ok<br/>next"| B{Ready?}; B -. retry .-> A'
        yield prefix + 'A["phase; one"] & B -- send --> C & D; C <-.-> D'
        yield prefix + "A -->|准备| B; A[请求]; B{Réponse?}; B --> C[Ship 🚀]"
        yield prefix + "subgraph G[First]; A --> B; end; B --> C; subgraph Next; C; end"
    yield "%% ignored comment\ngraph; A --> B\nstyle A fill:#fff,stroke:#123456"
    yield "sequenceDiagram; A-xB: x"
    yield """sequenceDiagram
actor A as Client
participant B as 服务
loop Attempt
A->>B: read
alt found
B-->>A: result
else missing
Note over A,B: retry
B->B: check
end
end"""
    yield 'stateDiagram-v2; state "In progress" as Busy; [*] --> Busy; Busy --> [*]: done'
    yield "stateDiagram; direction LR; A --> B; B: Waiting; B --> A: retry"
    yield """classDiagram
class Order {
+String a;b
+submit()
}
Order "1" *-- "1..*" Item : contains
Item <|-- Special"""
    yield """erDiagram
CUSTOMER ||--o{ ORDER : places
CUSTOMER {
int id PK
string email UK
}"""


def rejections():
    for source in [
        "",
        "graph",
        "graph TD; A[لا]",
        "graph TD; A[#35;]",
        "graph TD; A[ⴱ⵿ⴱ]",
        "graph TD; A[\ua4f8\ua4fc]",
        "graph TD; A[\U00016d67\U00016d67]",
        "graph; A[e\u0301]",
        "graph; A[\x1b]",
        "graph; A[👍🏽]",
        "graph; A[<b>bad</b>]",
        "graph; A[&amp;]",
        "graph; A --> B; style L_A_B_0 fill:#abc",
        "graph; A[one]; A[two]",
        "graph; subgraph A; end",
        "flowchart; A-->|missing B",
        "graph; A---xB",
        "sequenceDiagram; loop unfinished; A->>B: read",
        "stateDiagram; state A {",
        "classDiagram; class A {",
        "erDiagram; CUSTOMER ||-- ORDER",
    ]:
        yield 100, source
    yield 0, "graph; A"
    yield 100, " " * 16385
    yield 100, "graph; A[" + "界" * 21 + "]"
    yield 100, "graph; " + "".join(f"N{i};" for i in range(17))
    yield 100, "graph; " + "A-->B;" * 25
    yield 65536, "graph LR; " + ("A-->|" + "x" * 40 + "|B;") * 24


def run(exe, cases):
    data = "\x1e".join(f"{width}\t{source}" for width, source in cases)
    rows = subprocess.check_output(
        [exe], input=data, text=True, timeout=120
    ).splitlines()
    if len(rows) != len(cases):
        raise SystemExit(
            f"{exe.name}: expected {len(cases)} rows, received {len(rows)}"
        )
    return rows


def family_samples(root):
    # Reuse the upstream multiline fixtures, including incomplete streamed input.
    tests = (root / "mermaid/src/families_tests.rs").read_text()
    for name in ("SEQUENCE", "STATE", "CLASS", "ER"):
        match = re.search(
            rf'^const {name}: &str = ("(?:[^"\\]|\\.)*");', tests, re.MULTILINE
        )
        if not match:
            raise SystemExit(f"Missing upstream Mermaid fixture: {name}")
        yield json.loads(match[1], strict=False)


def check(reference, candidate, root):
    families = list(family_samples(root))
    samples = [(512, source) for source in [*examples(), *families]]
    prefixes = [(180, s[:i]) for s in families for i in range(len(s))]
    boundaries = []
    for (_, source), row in zip(samples, run(reference, samples), strict=True):
        width = int(row.split("\t")[0])
        if not width:
            raise SystemExit(f"Invalid positive fixture: {source!r}: {row}")
        boundaries.extend([(width, source), (width - 1, source)])
    rejected = list(rejections())
    positive = [*graphs(), *samples]
    cases = [*positive, *boundaries, *rejected, *prefixes]
    expected = run(reference, cases)
    for i, row in enumerate(expected[: len(positive)]):
        if row.startswith("0\t"):
            raise SystemExit(f"Rust rejected graph or sample {i}: {row}")
    offset = len(positive)
    for i in range(0, len(boundaries), 2):
        if expected[offset + i + 1] != "0\tTooWide":
            raise SystemExit(f"Expected TooWide below the exact width: {boundaries[i]}")
    offset += len(boundaries)
    for i in range(len(rejected)):
        if not expected[offset + i].startswith("0\t"):
            raise SystemExit(f"Rust accepted rejection fixture {i}")
    actual = run(candidate, cases)
    for (width, source), row, got in zip(cases, expected, actual, strict=True):
        want = row.split("\t", 1)[1]
        if want != got:
            offset = next(
                (i for i, (a, b) in enumerate(zip(want, got)) if a != b),
                min(len(want), len(got)),
            )
            raise SystemExit(
                f"Mermaid mismatch at width {width}, input {source[:240]!r}, offset {offset}: "
                f"Rust {want[offset : offset + 100]!r}, Blood {got[offset : offset + 100]!r}"
            )
    print(
        f"Matched {len(cases)} Rust Mermaid cases (2048 directed graphs, "
        f"{len(samples)} examples, {len(boundaries)} width boundaries, "
        f"{len(rejected)} rejection cases, {len(prefixes)} streamed prefixes)"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        root = Path(sys.argv[1]).resolve()
        check(oracle(stage, root), consumer(stage, sys.argv[2]), root)
