"""Check workspace packages and detect regressions in checked-in translations."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:4]
strict = sys.argv[4:] == ["--complete"]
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
    metadata = json.loads(
        subprocess.check_output(
            [
                "cargo",
                "metadata",
                "--locked",
                "--offline",
                "--no-deps",
                "--format-version",
                "1",
            ],
            cwd=root,
        )
    )
    members = set(metadata["workspace_members"])
    expected = {p["name"] for p in metadata["packages"] if p["id"] in members}
    if len(expected) != len(members) or expected != {row[1] for row in rows}:
        raise SystemExit(
            "Workspace report does not cover every Cargo member exactly once"
        )
    subprocess.run([blood, "check"], cwd=stage, check=True)
    combined = code.read_text()
    committed = {p.parent.name: p for p in Path("crates").glob("*/lib.blood")}
    translated = {name.replace("-", "_") for name in names}
    missing = set(committed) - translated
    if missing:
        raise SystemExit(f"Previously translated packages failed: {sorted(missing)}")
    for ns, path in committed.items():
        library = path.read_text().strip()
        if not library.startswith(f"namespace {ns}\n"):
            raise SystemExit(f"Wrong generated namespace in {path}")
        target = library.replace(
            f"namespace {ns}", f"namespace codex_packages.p_{ns}", 1
        )
        if target + "\n\n" not in combined + "\n":
            raise SystemExit(f"Generated library differs from workspace: {path}")
    print(f"{len(names)} of {len(rows)} Cargo packages passed Blood checks")
    print(*names, sep="\n")
    code.replace(dest / code.name)
    report.replace(dest / report.name)

if strict:
    issues = []
    if len(names) < len(rows):
        issues.append(f"{len(rows) - len(names)} Cargo packages still unsupported")
    if translated - set(committed):
        issues.append(
            "Missing generated libraries: "
            + ", ".join(sorted(translated - set(committed)))
        )
    if "CIB_CODEX" in Path("main.blood").read_text():
        issues.append("CLI still has a Rust backend fallback")
    if issues:
        raise SystemExit("Migration incomplete. " + ". ".join(issues))
