"""Compare every gauge snapshot with the production Rust implementation."""

import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
[unit] = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-diagnostics"])
)
if unit["source"] != Path("crates/codex_diagnostics/lib.blood").read_text():
    raise SystemExit("Stale diagnostic gauges")
lock = tomllib.loads((Path(root) / "Cargo.lock").read_text())
[version] = [p["version"] for p in lock["package"] if p["name"] == "libc"]
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "Cargo.toml").write_text(f"""[package]
name="probe"
version="0.1.0"
edition="2024"
[dependencies]
libc="={version}"
""")
    (stage / "src").mkdir()
    (stage / "src/lib.rs").write_bytes(
        (Path(root) / "diagnostics/src/lib.rs").read_bytes()
    )
    (stage / "src/main.rs").write_text("""
use probe::{Gauge,snapshot};
static Z:Gauge=Gauge::new("z");
static A:Gauge=Gauge::new("a");
fn report(){
    for g in snapshot().gauges { print!("{}={} ",g.name,g.value); }
    println!();
}
fn main(){
    for i in 0..4096 {
        let g=if i%3==0 {&Z} else {&A};
        if i%7<4 {g.decrement()} else {g.increment()}
        let guard=g.track();
        report();
        drop(guard);
        report();
    }
}
""")
    expected = subprocess.check_output(
        ["cargo", "run", "--quiet", "--offline"], cwd=stage
    )
    (stage / "package.blood").write_text(
        'Package { name: "codex_diagnostics", entry: "codex_diagnostics.main" }\n'
    )
    (stage / "lib.blood").write_text(unit["source"])
    (stage / "main.blood").write_text(r"""namespace codex_diagnostics
fn report(r: Registry) needs { std.sys.Stdio } fails { std.sys.IoError } {
    let rows = gauges(r)
    for g in rows { std.sys.Stdio.write_out("${g.name}=${g.value} ")? }
    std.sys.Stdio.write_out("\n")?
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let r = Registry.new()
    defer close(move r)
    let z = Gauge.new(r,"z")
    let a = Gauge.new(r,"a")
    for i in 0..4096 {
        let g = if i%3 == 0 { z } else { a }
        if i%7 < 4 { g.decrement(r) } else { g.increment(r) }
        {
            let guard = g.track(r)
            defer release(move guard,r)
            report(r)?
        }
        report(r)?
    }
}
""")
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output([stage / "probe"])
    if actual != expected or len(actual.splitlines()) != 8192:
        raise SystemExit("Diagnostic gauge snapshot mismatch")
    print("8192 gauge snapshots matched Rust")
