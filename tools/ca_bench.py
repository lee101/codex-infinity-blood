"""Compare PEM line iteration strategies on the same temporary Blood probe."""

import base64
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

source = Path("crates/codex_http_client/custom_ca.blood").read_text()
begin = source.index("    // Borrow one line")
end = source.index('        if line.starts_with("-----BEGIN ")', begin)
split = (
    source[:begin]
    + r"""    for line in text.replace("\r", "\n").split("\n") {
"""
    + source[end:]
)
probe = r"""
namespace probe
pub fn main() needs { std.sys.Fs, std.sys.Stdio } fails { std.sys.IoError } {
    let input = std.sys.Fs.read("fixture.pem")?
    let .Some(normalized) = codex_http_client.custom_ca.normalize(input) else {
        fail std.sys.io(.Invalid, "fixture")
    }
    std.sys.Stdio.write_out(normalized)?
}
"""
# Synthetic data, never loaded into a trust store.
body = base64.b64encode(bytes(range(256)) * 4)
cert = (
    b"-----BEGIN CERTIFICATE-----\n"
    + b"\n".join(body[i : i + 64] for i in range(0, len(body), 64))
    + b"\n-----END CERTIFICATE-----\n"
)
bundle = cert * 224


def sample(name):
    with (stage / "out.pem").open("wb") as out:
        start = time.perf_counter_ns()
        with subprocess.Popen([stage / name], cwd=stage, stdout=out) as p:
            _, status, stats = os.wait4(p.pid, 0)
            p.returncode = os.waitstatus_to_exitcode(status)
        elapsed = (time.perf_counter_ns() - start) / 1e6
    if p.returncode or (stage / "out.pem").read_bytes() != bundle:
        raise ValueError("normalization mismatch")
    return elapsed, stats.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main" }\n'
    )
    (stage / "main.blood").write_text(probe)
    for name, variant in [("split", split), ("borrow", source)]:
        (stage / "parser.blood").write_text(variant)
        subprocess.run(
            [
                sys.argv[1],
                "build",
                "--release",
                "--opt",
                "3",
                "--lto",
                "thin",
                "-o",
                name,
            ],
            cwd=stage,
            check=True,
        )
    for prefix in [0, 1048576]:
        (stage / "fixture.pem").write_bytes(b"\n" * prefix + bundle)
        runs = {"split": [], "borrow": []}
        for i in range(10):
            for name in list(runs) if i % 2 == 0 else list(reversed(runs)):
                measurement = sample(name)
                if i:
                    runs[name].append(measurement)
        print(
            json.dumps(
                {
                    "bytes": prefix + len(bundle),
                    "blank_lines": prefix,
                    "medians": {
                        key: dict(
                            zip(
                                ["elapsed_ms", "peak_mib"],
                                map(statistics.median, zip(*values)),
                            )
                        )
                        for key, values in runs.items()
                    },
                }
            )
        )
