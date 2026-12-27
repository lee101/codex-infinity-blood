"""Compare generated Blood JSON codecs with the original Serde data declarations."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def check(stage, blood):
    source = (stage / "types.blood").read_text()
    expected = {s.split()[1] for s in source.splitlines() if s.startswith("namespace ")}
    cases = {}
    for line in (stage / "reference.tsv").read_text().splitlines():
        namespace, kind, raw = line.split("\t", 2)
        json.loads(raw)
        cases.setdefault((namespace, kind), []).append(raw)
    if not expected or expected != {ns for ns, _ in cases}:
        raise SystemExit("Serde reference namespace mismatch")
    suite = []
    for (ns, name), values in cases.items():
        suite.extend([f"namespace {ns}", f'test "Serde round trip {name}" {{'])
        for i, value in enumerate(values):
            literal = json.dumps(value, ensure_ascii=False).replace("$", "$$")
            suite.extend(
                [
                    f"    let json{i} = {literal}",
                    f"    assert std.json.encode(std.json.decode<{name}>(json{i})?) == json{i}",
                ]
            )
        suite.append("}")
    (stage / "tests.blood").write_text("\n".join(suite) + "\n")
    subprocess.run([blood, "check"], cwd=stage, check=True)
    subprocess.run([blood, "test"], cwd=stage, check=True)
    print(
        f"{len(expected)} records and enums, {sum(map(len, cases.values()))} JSON comparisons"
    )


def main():
    root, compiler, blood = sys.argv[1:]
    out = Path(".migration")
    out.mkdir(exist_ok=True)
    project = Path("tools/wire").resolve()
    with tempfile.TemporaryDirectory(dir=out.resolve()) as tmp:
        stage = Path(tmp)
        (stage / "package.blood").write_text(
            'Package {\n    name: "codex_types"\n    version: "0.1.0"\n}\n'
        )
        for mode, target in [
            ("wire-types", "types.blood"),
            ("wire-probes", "reference.rs"),
        ]:
            with (
                (stage / target).open("w") as dest,
                (stage / (mode + ".tsv")).open("w") as log,
            ):
                proc = subprocess.run(
                    [compiler, mode, root], stdout=dest, stderr=log, check=False
                )
            if proc.returncode:
                raise SystemExit((stage / (mode + ".tsv")).read_text()[-500:])
        env = {
            **os.environ,
            "CIB_WIRE_RS": str(stage / "reference.rs"),
            "CARGO_TARGET_DIR": str(project / "target"),
            "RUSTC_WRAPPER": "",
        }
        with (stage / "reference.tsv").open("w") as dest:
            subprocess.run(
                ["cargo", "run", "--locked"],
                cwd=project,
                env=env,
                stdout=dest,
                check=True,
            )
        check(stage, blood)
        for f in ["types.blood", "tests.blood", "reference.tsv", "wire-types.tsv"]:
            (stage / f).replace(out / ("serde-" + f))


if __name__ == "__main__":
    main()
