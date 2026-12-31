"""Compare typed keyring errors and synthetic mock operations. No host store is used."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def oracle(stage, root):
    project = stage / "rust"
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(
        Path(__file__).with_name("keyring_oracle.rs"), project / "src/main.rs"
    )
    (project / "Cargo.toml").write_text(f"""[package]
name="keyring-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-keyring-store={{path={json.dumps(str(root / "keyring-store"))}}}
keyring={{version="3.6",default-features=false}}
secret-service="4"
serde_json="1"
[profile.dev]
debug=0
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=600,
    )
    return target / "debug/keyring-oracle"


def consumer(stage, blood):
    project = stage / "consumer"
    crate = Path("crates/codex_keyring_store")
    shutil.copytree(
        crate, project / crate, ignore=shutil.ignore_patterns("*tests.blood")
    )
    (project / "workspace.blood").write_text(
        'Workspace { members: [".","crates/*"], toolchain: "0.0.24" }\n'
    )
    shutil.copyfile(
        Path(__file__).with_name("keyring_consumer.blood.in"), project / "main.blood"
    )
    (project / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", '
        'deps: [Dep { name: "codex_keyring_store", caps: [] }], caps: [.Stdio,.Env] }\n'
    )
    subprocess.run(
        [blood, "build", "-o", "probe"], cwd=project, check=True, timeout=180
    )
    return project / "probe"


def cases():
    errors = (
        "missing",
        "bytes",
        "empty",
        "multiple",
        "length",
        "invalid",
        "locked",
        "unavailable",
        "other",
        "timeout",
        "shared",
    )
    for error in errors:
        yield ["error", "", "", error]
    for op in ("default-load", "default-save", "default-delete"):
        for name in (*errors, "present", "absent"):
            yield [op, "entry", name, "sample"]
        for name in errors:
            yield [op, "open-error", name, "sample"]
    for op in ("contains", "load", "saved", "delete", "contains"):
        yield [op, "first", "unused", ""]
    # The upstream mock indexes by account only. Injected failures are
    # consumed exactly once; even saved_value can consume one.
    for error in errors:
        for operation in ("load", "save", "delete", "saved"):
            account = error + operation
            yield ["save", "first", account, "sample"]
            yield ["inject", "second", account, error]
            yield [operation, "third", account, "new"]
            yield ["contains", "", account, ""]
            yield ["load", "first", account, ""]
            yield ["delete", "second", account, ""]
            yield ["contains", "", account, ""]
    for value in ("", "猫", 'quoted"text', "a\x00b"):
        yield ["save", "one", "", value]
        yield ["saved", "", "", ""]
        yield ["load", "two", "", ""]


def main(stage, root, blood):
    rows = list(cases())
    payload = json.dumps(rows).encode()

    def run(binary):
        return json.loads(subprocess.check_output([binary], input=payload, timeout=20))

    expected = run(oracle(stage, root))
    observed = run(consumer(stage, blood))
    for index, (want, got) in enumerate(zip(expected, observed, strict=True)):
        if got != want:
            raise AssertionError((index, rows[index], want, got))
    print(f"Matched {len(expected)} Rust keyring error, default-store and mock cases")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
