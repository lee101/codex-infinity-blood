"""Compare translated retry arithmetic with Codex using identical jitter draws."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
[unit] = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-async-utils"])
)
lib = Path("crates/codex_async_utils/lib.blood")
if unit["source"] != lib.read_text():
    raise SystemExit("Stale async-utils translation")
source = (Path(root) / "async-utils/src/backoff.rs").read_text()
# Replace only the draw. Keep the original casts, powi and Duration conversion.
rust = (
    source.replace("use rand::Rng;", "")
    .replace("backoff(attempt: u64)", "backoff(attempt: u64, jitter: f64)")
    .replace("let jitter = rand::rng().random_range(0.9..1.1);", "")
)
attempts = sorted(
    {
        *range(65),
        1025,
        2**31,
        2**31 + 1,
        *range(2**32 - 10, 2**32 + 5),
        2**63,
        2**64 - 1,
    }
)
jitters = [0.9, 0.9000000000000001, 0.99, 1.0, 1.0000000000000002, 1.0999999999999999]
rust += f"""
fn main() {{
    for attempt in {attempts} {{
        for jitter in {jitters} {{
            println!("{{}}", backoff(attempt,jitter).as_millis());
        }}
    }}
}}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    subprocess.run(
        ["rustc", "--edition=2024", "-", "-o", stage / "rust"],
        input=rust,
        text=True,
        check=True,
    )
    expected = subprocess.check_output([stage / "rust"])
    (stage / "package.blood").write_text(
        'Package { name: "codex_async_utils", version: "0.1.0", entry: "codex_async_utils.main" }\n'
    )
    (stage / "lib.blood").write_text(unit["source"])
    (stage / "main.blood").write_text(f"""namespace codex_async_utils
pub fn main() needs {{ std.sys.Stdio }} fails {{ std.sys.IoError }} {{
    let attempts = [{", ".join(f"{i}u64" for i in attempts)}]
    let draws: Vec<f64> = {jitters}
    for attempt in attempts {{
        for jitter in draws {{
            let delay = backoff_ms_with_jitter(attempt,jitter)
            std.sys.Stdio.write_out("$delay\\n")?
        }}
    }}
}}
""")
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output([stage / "probe"])
    for i, (a, b) in enumerate(
        zip(expected.splitlines(), actual.splitlines(), strict=True)
    ):
        if a != b:
            raise SystemExit(
                f"attempt={attempts[i // len(jitters)]} jitter={jitters[i % len(jitters)]} Rust={a} Blood={b}"
            )
    print(f"{len(attempts) * len(jitters)} retry delays matched Rust")
