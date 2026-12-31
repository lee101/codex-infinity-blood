"""Compile the upstream item-ID module and its model-facing-ID dependency offline."""

import os
import shutil
import subprocess
from pathlib import Path


def compile_oracle(stage, root):
    project = Path(stage).resolve() / "response-id-rust"
    root = Path(root).resolve()
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    src = project / "src"
    src.mkdir(parents=True)
    for module in ("response_item_id.rs", "response_item_id_tests.rs"):
        shutil.copyfile(root / "protocol/src" / module, src / module)
    shutil.copyfile(Path(__file__).with_suffix(".rs"), src / "main.rs")
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copytree(root / "utils/model-facing-id/src", project / "model-id/src")
    (project / "model-id/Cargo.toml").write_text("""[package]
name="codex-utils-model-facing-id"
version="0.1.0"
edition="2024"
[dependencies]
blake3="1.8.2"
schemars="0.8.22"
serde={version="1",features=["derive"]}
serde_json="1.0.157"
thiserror="2.0.17"
tracing="0.1.44"
""")
    (project / "Cargo.toml").write_text("""[package]
name="response-id-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-utils-model-facing-id={path="model-id"}
schemars="0.8.22"
serde={version="1",features=["derive"]}
serde_json="1.0.157"
ts-rs={version="11",features=["no-serde-warnings"]}
uuid="1"
[dev-dependencies]
pretty_assertions="1.4.1"
[profile.dev]
debug=0
""")
    for action in ("test", "build"):
        subprocess.run(
            ["cargo", action, "--offline", "--quiet", "--target-dir", target],
            cwd=project,
            check=True,
            timeout=180,
        )
    return target / "debug/response-id-oracle"
