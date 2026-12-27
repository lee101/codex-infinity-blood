"""Check target-specific module candidates separately from portable modules."""

import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood, *targets = sys.argv[1:]
out = Path(".migration/targets")
out.mkdir(parents=True, exist_ok=True)
for target in targets:
    with tempfile.TemporaryDirectory(dir=out.resolve()) as tmp:
        stage = Path(tmp)
        (stage / "package.blood").write_text(
            'Package {\n    name: "codex_types"\n    version: "0.1.0"\n}\n'
        )
        cfg = stage / "target.cfg"
        cfg.write_bytes(
            subprocess.check_output(
                ["rustc", "--target", target, "-C", "opt-level=3", "--print", "cfg"]
            )
        )
        code, log = stage / "modules.blood", stage / "modules.tsv"
        with code.open("w") as source, log.open("w") as report:
            result = subprocess.run(
                [compiler, "target-modules", root, cfg],
                stdout=source,
                stderr=report,
                check=False,
            )
        if result.returncode or not code.stat().st_size:
            raise SystemExit(log.read_text()[-1000:])
        subprocess.run([blood, "check"], cwd=stage, check=True)
        rows = log.read_text().splitlines()
        candidates = [
            row.split("\t")[1] for row in rows if row.startswith("candidate\t")
        ]
        print(target, len(candidates), "candidates from", len(rows), "files")
        for artifact in (cfg, code, log):
            artifact.replace(out / (target + artifact.suffix))
