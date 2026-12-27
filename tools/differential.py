"""Compile and execute independent functions from a TRUSTED checkout only."""

import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood, *remaining = sys.argv[1:]
if remaining not in ([], ["methods"]):
    raise SystemExit("expected no argument or methods")
kind = "methods" if remaining else "functions"
probe = "method-probes" if remaining else "probes"
label = "impl methods" if remaining else "file-level functions"
out = Path(".migration")
if remaining:
    out /= "methods"
out.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=out.resolve()) as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text(
        'Package {\n    name: "codex_types"\n    version: "0.1.0"\n}\n'
    )
    for mode, filename in [
        (kind, "functions.blood"),
        (probe, "reference.rs"),
    ]:
        log = stage / ("functions.tsv" if mode == kind else "probes.tsv")
        with (stage / filename).open("w") as target, log.open("w") as errors:
            r = subprocess.run(
                [compiler, mode, root], stdout=target, stderr=errors, check=False
            )
        if r.returncode:
            raise SystemExit(log.read_text()[-1200:])
    rows = (stage / "functions.tsv").read_text().splitlines()
    candidates = {row.split("\t")[-1] for row in rows if row.startswith("candidate\t")}
    if not candidates:
        raise SystemExit("No candidates")
    subprocess.run(
        ["rustc", "--edition=2024", "reference.rs", "-o", "reference"],
        cwd=stage,
        check=True,
    )
    with (stage / "comparison.blood").open("w") as target:
        subprocess.run([stage / "reference"], cwd=stage, stdout=target, check=True)
    suite = (stage / "comparison.blood").read_text().splitlines()
    namespaces = {s.split()[1] for s in suite if s.startswith("namespace ")}
    if namespaces != candidates or sum(s.startswith('test "') for s in suite) != len(
        candidates
    ):
        raise SystemExit("Reference functions changed during generation")
    subprocess.run([blood, "check"], cwd=stage, check=True)
    subprocess.run([blood, "test"], cwd=stage, check=True)
    print(
        f"{len(candidates)} of {len(rows)} {label} passed sample comparisons, {sum(s.startswith('    assert ') for s in suite)} assertions"
    )
    for file in [
        "functions.tsv",
        "functions.blood",
        "comparison.blood",
        "reference.rs",
    ]:
        (stage / file).replace(out / file)
