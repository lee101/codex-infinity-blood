"""Differential check and paired benchmark of the native prompt prefix operation."""

import json
import platform
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

root, blood = sys.argv[1:]
base = "ceec66ac1"
source = (Path(root) / "core/src/auto_next_prompt.rs").read_text()
start = source.index("fn truncate(text: &str, max_chars: usize)")
reference = source[start : source.index("\n}", start) + 2]
versions = {
    "before": subprocess.check_output(
        ["git", "show", base + ":continuation.blood"], text=True
    ),
    "after": Path("continuation.blood").read_text(),
}
texts = ["", "abc", "aé猫🦀", "é⚙️😀", "🦀" * 1201, "x" * 1199 + "猫👋", "abc猫" * 500]
cases = [
    (s, n)
    for s in texts
    for n in sorted({0, 1, 2, 3, 4, 5, 6, 1199, 1200, 1201, len(s), len(s) + 1})
]
with tempfile.TemporaryDirectory() as folder:
    stage = Path(folder)
    rust = reference + "\nfn main(){\n"
    for s, n in cases:
        rust += (
            f'println!("{{}}",truncate({json.dumps(s, ensure_ascii=False)}, {n}));\n'
        )
    (stage / "ref.rs").write_text(rust + "}\n")
    subprocess.run(
        ["rustc", "--edition=2024", "ref.rs", "-o", "reference"], cwd=stage, check=True
    )
    expected = subprocess.check_output([stage / "reference"], text=True).splitlines()
    assert len(expected) == len(cases)
    (stage / "package.blood").write_text(
        'Package { name: "prefix", version: "0.1.0", entry: "prefix.main" }\n'
    )
    program = """namespace prefix
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let small = ""
    small.push("A mixed prompt with 猫 and 🦀.")
    let large = ""
    for i in 0..4096 { large.push("Trace 猫🦀. abc") }
"""
    for version, body in versions.items():
        (stage / (version + ".blood")).write_text(
            body.replace("codex_infinity_blood.continuation", "prefix." + version)
        )
        for (s, n), want in zip(cases, expected, strict=True):
            program += f"    assert prefix.{version}.truncate({json.dumps(s, ensure_ascii=False)}, {n}) == {json.dumps(want, ensure_ascii=False)}\n"
    for name, repetitions in [("small", 50000), ("large", 512)]:
        for version in versions:
            program += f"    run_{version}({name}, {repetitions})?\n"
        program += "    for pair in 0..5 {\n"
        for version in ("before", "after", "after", "before"):
            program += f"        run_{version}({name}, {repetitions})?\n"
        program += "    }\n"
    program += "}\n"
    for version in versions:
        program += """
priv fn run_VERSION(input: str, repetitions: u64) needs { std.sys.Stdio } fails { std.sys.IoError } {
    let sum: u64 = 0
    let a = std.perf.heap_allocs()
    let b = std.perf.heap_bytes()
    let start = std.perf.now_ns()
    for i in 0..repetitions {
        let limit = 1200u64.black_box()
        let clipped = prefix.VERSION.truncate(input, limit)
        sum += clipped.len().black_box() + clipped.byte(i % clipped.len()).to_u64()
    }
    let elapsed = std.perf.now_ns() - start
    let allocations = std.perf.heap_allocs() - a
    let bytes = std.perf.heap_bytes() - b
    std.sys.Stdio.write_out("VERSION ${input.len()} $repetitions $elapsed $allocations $bytes $sum\\n")?
}
""".replace("VERSION", version)
    (stage / "main.blood").write_text(program)
    flags = ["--release", "--opt", "3", "--lto", "thin"]
    subprocess.run(
        [blood, "build", *flags, "-o", "run"], cwd=stage, stdout=sys.stderr, check=True
    )
    rows = subprocess.check_output([stage / "run"], text=True).splitlines()
    if len(rows) != 44:
        raise RuntimeError("incomplete benchmark")
    result = {
        "baseline": base,
        "machine": platform.machine(),
        "os": platform.system(),
        "flags": flags,
        "blood": subprocess.check_output([blood, "--version"], text=True).strip(),
        "rust_cases": len(cases),
        "limit": 1200,
        "samples": {},
    }
    for offset in [0, 22]:
        block = rows[offset : offset + 22]
        parsed = [row.split() for row in block]
        if len({(x[1], x[2], x[6]) for x in parsed}) != 1:
            raise RuntimeError("checksum mismatch")
        measurements = {}
        for version in versions:
            samples = [
                [round(int(v) / int(x[2]), 3) for v in x[3:6]]
                for x in parsed[2:]
                if x[0] == version
            ]
            if len(samples) != 10:
                raise RuntimeError("unexpected number of trials")
            measurements[version] = {
                "median_ns": statistics.median(x[0] for x in samples),
                "median_allocations": statistics.median(x[1] for x in samples),
                "median_heap_bytes": statistics.median(x[2] for x in samples),
                "samples_ns_allocations_bytes": samples,
            }
        result["samples"][parsed[0][1]] = {
            "calls_per_trial": int(parsed[0][2]),
            **measurements,
        }
    print(json.dumps(result, indent=2))
