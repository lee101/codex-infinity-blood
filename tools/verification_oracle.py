"""Build the upstream Linux user-verification library and run its unit tests offline."""

import os
import shutil
import subprocess
import sys
from pathlib import Path


def compile_oracle(stage, root):
    if sys.platform != "linux":
        raise SystemExit("This oracle exercises the Linux unsupported provider only")
    project = Path(stage).resolve() / "verification-rust"
    root = Path(root).resolve()
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    shutil.copytree(root / "user-verification/src", project / "src")
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(Path(__file__).with_suffix(".rs"), project / "main.rs")
    (project / "Cargo.toml").write_text("""[package]
name="codex-user-verification"
version="0.1.0"
edition="2024"
[[bin]]
name="verification-oracle"
path="main.rs"
[dependencies]
base64="0.22.1"
p256={version="0.13",default-features=false,features=["arithmetic","pkcs8","std"]}
sha2="0.10"
thiserror="2.0.17"
tracing="0.1.44"
hex="0.4"
[dev-dependencies]
p256={version="0.13",features=["ecdsa"]}
pretty_assertions="1.4.1"
tempfile="3.23.0"
[profile.dev]
debug=0
""")
    for args in (["test", "--lib"], ["build", "--bin", "verification-oracle"]):
        subprocess.run(
            ["cargo", *args, "--offline", "--quiet", "--target-dir", target],
            cwd=project,
            check=True,
            timeout=180,
        )
    return target / "debug/verification-oracle"
