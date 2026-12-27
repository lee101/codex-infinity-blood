"""Check selected Cargo library targets as one Blood package."""

import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
dest = Path(".migration")
dest.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=dest.resolve()) as temp:
    stage = Path(temp)
    (stage / "package.blood").write_text(
        'Package {\n    name: "codex_packages"\n    version: "0.1.0"\n}\n'
    )
    code = stage / "libraries.blood"
    report = stage / "packages.tsv"
    with code.open("w") as output, report.open("w") as log:
        result = subprocess.run(
            [
                compiler,
                "workspace",
                root,
                "--char-map",
                "codex-utils-fuzzy-match",
                "nucleo",
                "fold_char",
                "tools/fuzzy/fold.tsv",
            ],
            stdout=output,
            stderr=log,
            check=False,
        )
    if result.returncode:
        raise SystemExit(report.read_text()[-1024:])
    rows = [row.split("\t", 2) for row in report.read_text().splitlines()]
    if not rows or any(
        len(row) != 3 or row[0] not in ("candidate", "unsupported") for row in rows
    ):
        raise SystemExit("Malformed workspace report")
    names = [row[1] for row in rows if row[0] == "candidate"]
    if not names or len({row[1] for row in rows}) != len(rows):
        raise SystemExit("Missing candidates or duplicate package")
    subprocess.run([blood, "check"], cwd=stage, check=True)
    print(f"{len(names)} of {len(rows)} Cargo packages passed Blood checks")
    print(*names, sep="\n")
    code.replace(dest / code.name)
    report.replace(dest / report.name)
