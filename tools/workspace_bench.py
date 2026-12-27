"""Alternate cold project directories with a warm toolchain, using the same workspace audit."""

import json
import platform
import statistics
import subprocess
import sys
from pathlib import Path

root, compiler, blood = sys.argv[1:]
report = {
    "platform": platform.machine() + " " + platform.system() + " " + platform.release(),
    "blood": subprocess.check_output([blood, "--version"], text=True).strip(),
    "rust2blood": subprocess.check_output(
        ["git", "-C", Path(compiler).resolve().parents[2], "rev-parse", "HEAD"],
        text=True,
    ).strip(),
    "codex": subprocess.check_output(
        ["git", "-C", root, "rev-parse", "HEAD"], text=True
    ).strip(),
    "scope": "Release workspace probes only, warm toolchain, fresh project per build. Excludes generation, runtime preparation and testing.",
    "runs": [],
}
for standalone in [False, True, True, False, False, True]:
    flags = ["--standalone"] if standalone else []
    subprocess.run(
        [sys.executable, "tools/workspace.py", root, compiler, blood, *flags],
        stdout=sys.stderr,
        check=True,
    )
    name = "standalone-probe.json" if standalone else "probe.json"
    report["runs"].append(json.loads((Path(".migration") / name).read_text()))
if len({r["translated"] for r in report["runs"]}) != 1:
    raise SystemExit("Probe package counts disagree")
report["median_seconds"] = {
    name: statistics.median(
        r["blood_build_seconds"] for r in report["runs"] if r["backend"] == name
    )
    for name in ("OpenSSL 3", "rustls ABI")
}
print(json.dumps(report, indent=2))
