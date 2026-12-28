"""Compare full styled transcripts and single-line results with the Rust library."""

import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
[unit] = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-ansi-escape"])
)
if Path("crates/codex_ansi_escape/lib.blood").read_text() != unit["source"]:
    raise SystemExit("Stale ANSI translation")

rust = r"""
use codex_ansi_escape::*;
use ratatui::{style::Color,text::Line};
fn color(c:Option<Color>)->String{
    match c {
        None=>"inherit".into(),
        Some(Color::Reset)=>"reset".into(),
        Some(Color::Indexed(n))=>format!("i{n}"),
        Some(Color::Rgb(r,g,b))=>format!("r{r},{g},{b}"),
        Some(named)=>format!("n{}",[Color::Black,Color::Red,Color::Green,Color::Yellow,Color::Blue,Color::Magenta,Color::Cyan,Color::Gray,Color::DarkGray,Color::LightRed,Color::LightGreen,Color::LightYellow,Color::LightBlue,Color::LightMagenta,Color::LightCyan,Color::White].iter().position(|c|*c==named).unwrap())
    }
}
fn line(l:Line){
    println!("L");
    for span in l.spans{
        let s=span.style;
        println!("{} {} {} {} {} {}",color(s.fg),color(s.bg),color(s.underline_color),s.add_modifier.bits(),s.sub_modifier.bits(),serde_json::to_string(&span.content).unwrap());
    }
}
fn main(){
    for input in serde_json::from_reader::<_,Vec<String>>(std::io::stdin()).unwrap(){
        println!("T");
        for l in ansi_escape(&input).lines{line(l);}
        println!("S");
        line(ansi_escape_line(&input));
    }
}
"""
driver = r"""
namespace codex_ansi_escape
priv fn color(c: Color) -> str {
    match c {
        .Inherit => "inherit", .Reset => "reset", .Named { index: n } => "n$n",
        .Indexed { index: n } => "i$n", .Rgb { r, g, b } => "r$r,$g,$b",
    }
}
priv fn line(l: Line) needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out("L\n")?
    for span in l.spans {
        let s = span.style
        std.sys.Stdio.write_out("${color(s.fg)} ${color(s.bg)} ${color(s.underline)} ${s.add} ${s.remove} ${std.json.encode(span.content)}\n")?
    }
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError, std.Malformed, std.json.Bad } {
    let cases = std.json.decode<Vec<str>>(std.sys.Stdio.read_all_bytes(4194304)?.to_str()?)?
    for input in cases {
        std.sys.Stdio.write_out("T\n")?
        let text = ansi_escape(input)
        for l in text.lines { line(l)? }
        std.sys.Stdio.write_out("S\n")?
        line(ansi_escape_line(input))?
    }
}
"""
esc = "\x1b"
cases = [
    "",
    "a\t猫\r\nb\rc\n",
    "\n",
    "\r\n\n",
    "a" + esc,
    esc + "]secret\x07visible",
    esc + "[31mfirst" + esc + "[0m\n" + "x" * 131072 + "\nlast",
]
codes = [str(i) for i in range(257)] + [
    "",
    "31;1",
    "5;6;25",
    "1;2;22",
    "38;2;1;100;255",
    "48;5;240",
    "38;5;;12",
    "38;2;1;2",
    "38;+5;3",
    "38;5;+9",
    "48;2;1;2;3;38;5;200",
    "1;;2",
    "38;7;0",
]
cases += [f"a{esc}[{code}m赤\tb{esc}[0mc" for code in codes]
rng = random.Random(203)
parts = [esc + "[" + code + "m" for code in codes] + [
    "猫",
    "\t",
    "X",
    "\n",
    "\r",
    esc + "[2K",
    esc + "]title\x07",
] * 25
cases += ["".join(rng.choices(parts, k=18)) for _ in range(800)]
with tempfile.TemporaryDirectory() as tmp:
    wd = Path(tmp)
    (wd / "src").mkdir()
    (wd / "src/main.rs").write_text(rust)
    (wd / "Cargo.toml").write_text(f"""[package]
name="ansi-oracle"
edition="2024"
version="0.0.0"
[dependencies]
codex-ansi-escape={{path={json.dumps(str(Path(root).resolve() / "ansi-escape"))}}}
ratatui={{version="=0.30.2",default-features=false,features=["underline-color"]}}
serde_json="1"
[patch.crates-io]
crossterm={{git="https://github.com/openai-oss-forks/crossterm",rev="dba8a0c326f197ff20ad2653cbecd736eb8374d0"}}
""")
    (wd / "package.blood").write_text(
        'Package { name: "codex_ansi_escape", entry: "codex_ansi_escape.main" }\n'
    )
    (wd / "main.blood").write_text(driver)
    (wd / "lib.blood").write_text(unit["source"])
    subprocess.run([blood, "build", "-o", "probe"], cwd=wd, check=True)
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", "target"],
        cwd=wd,
        check=True,
    )

    def run(exe):
        return subprocess.run(
            [wd / exe],
            input=json.dumps(cases),
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )

    a, b = run("target/debug/ansi-oracle"), run("probe")
    for case, x, y in zip(
        cases, a.stdout.split("T\n")[1:], b.stdout.split("T\n")[1:], strict=True
    ):
        if x != y:
            raise SystemExit(f"{case[:120]!r} Rust {x[:250]!r} Blood {y[:250]!r}")
    warnings = []
    for case in cases:
        normalized = case.replace("\r\n", "\n").replace("\r", "\n")
        count = normalized.count("\n") + int(not normalized.endswith("\n"))
        size = len(case.expandtabs(0).encode()) + 4 * case.count("\t")
        if count > 1:
            warnings.append(
                f"WARN ansi_escape_line: expected a single line input_bytes={size} line_count={count}"
            )
    if b.stderr.splitlines() != warnings:
        raise SystemExit("Multiline warnings must contain counts only")
    print(
        f"{len(cases)} styled transcripts and first lines matched Rust, {len(warnings)} warnings checked"
    )
