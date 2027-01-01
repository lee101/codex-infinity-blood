"""Check workspace packages and detect regressions in checked-in translations."""

import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from libraries import (
    HTTP_DIR,
    HTTP_MANIFEST,
    HTTP_PROBE,
    PTY_SYMBOLS,
    experimental_inventory,
    http_library,
    libraries,
    library_files,
)

root, compiler, blood = sys.argv[1:4]
if sys.argv[4:] not in ([], ["--complete"], ["--standalone"]):
    raise SystemExit("Expected CODEX_RS COMPILER BLOOD [--complete | --standalone]")
strict = sys.argv[4:] == ["--complete"]
standalone = sys.argv[4:] == ["--standalone"]
if not standalone:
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
    if standalone:
        stage = stage / "native"
        flags = (
            [os.environ["OPENSSL_PREFIX"]] if os.environ.get("OPENSSL_PREFIX") else []
        )
        subprocess.run(
            [compiler, "openssl-runtime", stage, "codex_packages", *flags], check=True
        )
        shutil.copyfile("bindings/openssl_probe.blood", stage / "main.blood")
    else:
        (stage / "lib").mkdir()
        shutil.copyfile(archive, stage / "lib" / archive.name)
        shutil.copyfile("bindings/package.blood", stage / "package.blood")
        shutil.copyfile("bindings/provider_probe.blood", stage / "main.blood")
    # Use the same locked transport and codec dependencies as the CLI.
    manifest = stage / "package.blood"
    native = "\n".join(line for line in HTTP_MANIFEST.splitlines() if "Dep {" in line)
    manifest.write_text(
        manifest.read_text().replace(
            "    ffi: Ffi {",
            '    deps: [\n        Dep { name: "image", source: .Blood }\n' + native + '\n    ]\n    ffi: Ffi {',
            1,
        )
    )
    shutil.copyfile("package.lock", stage / "package.lock")
    (stage / "workspace.blood").write_text(
        Path("workspace.blood").read_text().replace('[".", "crates/*"]', '["."]')
    )
    prefix = "standalone-" if standalone else ""
    code = stage / (prefix + "libraries.blood")
    report = stage / (prefix + "packages.tsv")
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
                "--openssl-abi" if standalone else "--rustls-abi",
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
    if "codex-utils-pty" in names:
        manifest.write_text(manifest.read_text().replace(
            "symbols: [", "symbols: " + json.dumps(PTY_SYMBOLS)[:-1] + ", ", 1
        ))
    if "codex-bwrap" in names:
        from bwrap_consumer import verify_launcher

        # The aggregate exposes a callable adapter; only a dedicated Linux
        # executable may install its native sandbox service. Link and run
        # that executable separately, not inside the TLS probe.
        verify_launcher(root, compiler)
        manifest.write_text(manifest.read_text().replace(
            "symbols: [", 'symbols: ["bwrap_main", ', 1
        ))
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
    if Path("experimental_inventory.blood").read_text() != experimental_inventory(root, compiler):
        raise SystemExit("Stale experimental field inventory")
    http_sources = dict(http_library(root, compiler))
    for path, source in http_sources.items():
        if path.read_text() != source:
            raise SystemExit(f"Stale HTTP component {path}")
    edges = {}
    originals = {}
    for directory, source, manifest, deps in libraries(root, compiler):
        files = library_files(directory.name, source, http_sources)
        files["package.blood"] = manifest
        if len(files) > 2:
            actual = {p.name for p in directory.glob("*.blood") if not p.name.endswith("tests.blood")}
            if actual != set(files):
                raise SystemExit(f"Unexpected module set for {directory}: {sorted(actual ^ set(files))}")
        for filename, body in files.items():
            path = directory / filename
            if path.read_text() != body:
                raise SystemExit(f"Stale generated library file {path}")
        originals[directory.name] = source
        edges[directory.name] = deps
    for ns, path in committed.items():
        if standalone and ns == "codex_utils_rustls_provider":
            path = Path("bindings/openssl_provider.blood")
        # The aggregate translation is host-specific; compare the compiler's
        # exact host output after verifying the portable checkout above.
        library = (originals[ns] if ns in originals else path.read_text()).strip()
        qualified = f"codex_packages.p_{ns}"
        original = qualified if path.parts[0] == "bindings" else ns
        if not library.startswith(f"namespace {original}\n"):
            raise SystemExit(f"Wrong generated namespace in {path}")
        if ns == HTTP_DIR.name:
            # The aggregate also has to contain the checked binary target.
            library += "\n\n" + http_sources[HTTP_DIR / f"{HTTP_PROBE}.blood"].strip()
            library = library.replace(f"{ns}.", f"{qualified}.")
        target = library.replace(f"namespace {original}", f"namespace {qualified}", 1)
        for dep in edges.get(ns, []):
            target = target.replace(f"{dep}.", f"codex_packages.p_{dep}.")
        if target + "\n\n" not in combined + "\n":
            raise SystemExit(f"Generated library differs from workspace: {path}")
    start = time.perf_counter()
    # Release ELFs are stripped by default. Keep symbols for the ABI check below.
    flags = ["--symbols"] if standalone else []
    subprocess.run([blood, "build", "--release", *flags, "-o", "probe"], cwd=stage, check=True)
    build_seconds = time.perf_counter() - start
    if standalone:
        symbols = subprocess.check_output(["nm", stage / "probe"])
        if b"r2b_rustls_" in symbols or b"r2b_openssl_initialize" not in symbols:
            raise SystemExit("Unexpected TLS symbols in standalone executable")
    subprocess.run(
        [stage / "probe"],
        cwd=stage,
        check=True,
        timeout=15,
        env={"HOME": str(stage), "PATH": str(stage), "LANG": "C"},
    )
    backend = "OpenSSL 3" if standalone else "rustls ABI"
    print(f"Linked workspace verified P-521 support with {backend}")
    print(
        f"{len(names)} of {len(rows)} Cargo packages passed Blood checks (includes {backend})"
    )
    metrics = {
        "backend": backend,
        "translated": len(names),
        "packages": len(rows),
        "link_input_archive_bytes": sum(
            f.stat().st_size for f in (stage / "lib").glob("*.a")
        ),
        "release_probe_bytes": (stage / "probe").stat().st_size,
        "blood_build_seconds": round(build_seconds, 4),
    }
    (dest / (prefix + "probe.json")).write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps(metrics))
    print(*names, sep="\n")
    code.replace(dest / code.name)
    report.replace(dest / report.name)

if strict:
    subprocess.run(
        [sys.executable, __file__, root, compiler, blood, "--standalone"], check=True
    )
    native_rows = (dest / "standalone-packages.tsv").read_text().splitlines()
    native_candidates = {
        line.split("\t")[1] for line in native_rows if line.startswith("candidate\t")
    }
    if native_candidates != set(names):
        raise SystemExit("TLS backends disagree on translated workspace membership")
    issues = []
    if len(names) < len(rows):
        issues.append(f"{len(rows) - len(names)} Cargo packages still unsupported")
    if translated - set(committed):
        issues.append(
            "Missing generated libraries: "
            + ", ".join(sorted(translated - set(committed)))
        )
    if "CIB_CODEX" in Path("main.blood").read_text():
        issues.append("Explicit cib agent compatibility command still uses a Rust backend")
    cli = next(
        p
        for p in metadata["packages"]
        if p["id"] in members and p["name"] == "codex-cli"
    )
    binaries = sorted(t["name"] for t in cli["targets"] if "bin" in t["kind"])
    if cli.get("default_run") != "codex" or not {"codex", "logs_client"} <= set(
        binaries
    ):
        raise SystemExit(
            "Expected Codex and its companion logs_client in Cargo metadata"
        )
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
        for i, (binary, (variant, flags)) in enumerate(
            itertools.product(binaries, variants)
        ):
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
