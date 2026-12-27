"""Check generated modules and declarations in isolated Blood packages."""

import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
out = Path(".migration")
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=out.resolve()) as tmp:
    stage = Path(tmp)
    for mode in ("modules", "shapes", "inventory"):
        project = stage / mode
        project.mkdir()
        (project / "package.blood").write_text(
            'Package {\n    name: "codex_types"\n    version: "0.1.0"\n}\n'
        )
        dest = project / (
            "inventory.tsv" if mode == "inventory" else "translated.blood"
        )
        report = stage / (mode + ".log")
        with dest.open("w") as code, report.open("w") as log:
            result = subprocess.run(
                [compiler, mode, root], check=False, stdout=code, stderr=log
            )
        if result.returncode or not dest.stat().st_size:
            raise SystemExit(mode + " failed " + report.read_text()[-1000:])
        if mode != "inventory":
            subprocess.run([blood, "check"], cwd=project, check=True)
            dest.replace(out / (mode + ".blood"))
            report.replace(out / (mode + ".tsv"))
        else:
            print(dest.read_text())
            dest.replace(out / dest.name)
    rows = (out / "modules.tsv").read_text().splitlines()
    if len(rows) != int(
        dict(
            line.split("\t")
            for line in (out / "inventory.tsv").read_text().splitlines()
        )["files"]
    ):
        raise SystemExit("Incomplete module report")
    print("Whole-file compiler candidates passing Blood checks")
    for row in rows:
        if row.startswith("candidate\t"):
            print(row.split("\t")[1])
