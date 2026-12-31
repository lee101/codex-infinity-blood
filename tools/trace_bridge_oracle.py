"""Build the upstream trace bridge offline using its workspace WebSocket forks."""

import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path


def compile_oracle(stage, root):
    project = Path(stage).resolve() / "trace-bridge-rust"
    root = Path(root).resolve()
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    shutil.copytree(root / "otel-trace-websocket/src", project / "src")
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(Path(__file__).with_suffix(".rs"), project / "src/main.rs")
    manifest = """[package]
name="codex-otel-trace-websocket"
version="0.1.0"
edition="2024"
[[bin]]
name="trace-bridge-oracle"
path="src/main.rs"
[dependencies]
anyhow="1"
axum={version="0.8",default-features=false,features=["http1","tokio","ws"]}
futures={version="0.3",default-features=false}
tokio={version="1",features=["macros","net","rt","sync"]}
tracing="0.1.44"
[profile.dev]
debug=0
"""
    patches = tomllib.loads((root / "Cargo.toml").read_text())["patch"]
    for source, crates in patches.items():
        for name in ("tokio-tungstenite", "tungstenite"):
            if name in crates:
                dep = crates[name]
                manifest += f"[patch.{json.dumps(source)}.{name}]\n"
                for field in ("git", "rev"):
                    manifest += f"{field}={json.dumps(dep[field])}\n"
    (project / "Cargo.toml").write_text(manifest)
    subprocess.run(
        [
            "cargo",
            "build",
            "--offline",
            "--quiet",
            "--bin",
            "trace-bridge-oracle",
            "--target-dir",
            target,
        ],
        cwd=project,
        check=True,
        timeout=180,
    )
    return target / "debug/trace-bridge-oracle"
