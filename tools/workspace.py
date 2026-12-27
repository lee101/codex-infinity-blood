"""Check workspace packages and detect regressions in checked-in translations."""

import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import libraries

root, compiler, blood = sys.argv[1:4]
if sys.argv[4:] not in ([], ["--complete"]):
    raise SystemExit("Expected CODEX_RS COMPILER BLOOD [--complete]")
strict = sys.argv[4:] == ["--complete"]
runtime = Path(
    os.environ.get("RUSTLS_RUNTIME", "../rust2blood/runtime/rustls")
).resolve()
env = {**os.environ, "CARGO_TARGET_DIR": str(runtime / "target")}
if sys.platform == "darwin":
    env["MACOSX_DEPLOYMENT_TARGET"] = "15.0"
subprocess.run(
    ["cargo", "build", "--offline", "--locked", "--release"],
    cwd=runtime,
    env=env,
    check=True,
)
archive = runtime / "target/release/libr2b_rustls.a"
dest = Path(".migration")
dest.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=dest.resolve()) as temp:
    stage = Path(temp)
    (stage / "lib").mkdir()
    shutil.copyfile(archive, stage / "lib" / archive.name)
    shutil.copyfile("bindings/package.blood", stage / "package.blood")
    shutil.copyfile("bindings/provider_probe.blood", stage / "main.blood")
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
                "--rustls-abi",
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
    committed = {}
    for directory in ["crates", "bindings"]:
        for path in Path(directory).glob("*/lib.blood"):
            ns = path.parent.name
            if ns in committed:
                raise SystemExit(f"Duplicate checked-in library {ns}")
            committed[ns] = path
    translated = {name.replace("-", "_") for name in names}
    missing = set(committed) - translated
    if missing:
        raise SystemExit(f"Previously translated packages failed: {sorted(missing)}")
    edges = {}
    for directory, source, manifest, deps in libraries(root, compiler):
        if (
            (directory / "package.blood").read_text() != manifest
            or (directory / "lib.blood").read_text() != source
        ):
            raise SystemExit(f"Stale generated package {directory}")
        edges[directory.name] = deps
    for ns, path in committed.items():
        library = path.read_text().strip()
        qualified = f"codex_packages.p_{ns}"
        original = qualified if path.parts[0] == "bindings" else ns
        if not library.startswith(f"namespace {original}\n"):
            raise SystemExit(f"Wrong generated namespace in {path}")
        target = library.replace(f"namespace {original}", f"namespace {qualified}", 1)
        for dep in edges.get(ns, []):
            target = target.replace(f"{dep}.", f"codex_packages.p_{dep}.")
        if target + "\n\n" not in combined + "\n":
            raise SystemExit(f"Generated library differs from workspace: {path}")
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    subprocess.run([stage / "probe"], cwd=stage, check=True, timeout=15)
    print("Linked workspace installed the rustls provider and verified P-521 support")
    print(
        f"{len(names)} of {len(rows)} Cargo packages passed Blood checks (includes rustls ABI)"
    )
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
    cli = next(
        p for p in metadata["packages"]
        if p["id"] in members and p["name"] == "codex-cli"
    )
    binaries = sorted(t["name"] for t in cli["targets"] if "bin" in t["kind"])
    if cli.get("default_run") != "codex" or not {"codex", "logs_client"} <= set(binaries):
        raise SystemExit("Expected Codex and its companion logs_client in Cargo metadata")
    # Even complete library coverage cannot prove the CLI is linkable.
    # Exercise the actual translated executable without Codex on PATH.
    with tempfile.TemporaryDirectory(dir=dest.resolve()) as temp:
        sandbox = Path(temp)
        variants = [
            ("Standalone", []),
            ("With rustls ABI", ["--rustls-library", archive]),
        ]
        if prefix := os.environ.get("OPENSSL_PREFIX"):
            variants.append(("With OpenSSL", ["--openssl", Path(prefix).resolve()]))
        for i, (binary, (variant, flags)) in enumerate(itertools.product(binaries, variants)):
            label = f"{variant} codex-cli/{binary}"
            executable = sandbox / f"probe-{i}"
            # Keep testing default-run selection for the primary executable.
            selection = [] if binary == cli["default_run"] else ["--bin", binary]
            build = subprocess.run(
                [
                    compiler,
                    "build",
                    root,
                    "codex-cli",
                    executable,
                    *selection,
                    "--char-map",
                    "codex-utils-fuzzy-match",
                    "nucleo",
                    "fold_char",
                    "tools/fuzzy/fold.tsv",
                    *flags,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if build.returncode or not executable.is_file():
                issues.append(
                    f"{label} build failed. "
                    + (build.stderr or build.stdout)[-1000:].strip()
                )
            else:
                environment = {
                    "HOME": str(sandbox),
                    "PATH": str(sandbox),
                    "LANG": "C",
                    "CIB_CODEX": str(sandbox / "missing"),
                }
                checks = [("--help", ("usage",))]
                if binary == "codex":
                    checks.append(("--version", ("codex", "cib")))
                for option, expected in checks:
                    try:
                        result = subprocess.run(
                            [executable, option],
                            cwd=sandbox,
                            env=environment,
                            check=False,
                            capture_output=True,
                            text=True,
                            timeout=15,
                        )
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        issues.append(f"{label} {option} failed. {exc}")
                        continue
                    output = result.stdout.lower()
                    if (
                        result.returncode
                        or not any(token in output for token in expected)
                        or (binary == "logs_client" and "tail codex logs" not in output)
                    ):
                        issues.append(f"{label} {option} failed without a backend")
    if issues:
        raise SystemExit("Migration incomplete. " + ". ".join(issues))
