"""Build and test the upstream Git discovery library without the full Codex graph."""

import os
import re
import shutil
import subprocess
from pathlib import Path


def compile_oracle(stage, root):
    project = Path(stage).resolve() / "git-discovery-rust"
    root = Path(root).resolve()
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    shutil.copytree(root / "utils/git-discovery/src", project / "src")
    shutil.copytree(root / "utils/absolute-path/src", project / "absolute-path/src")
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(Path(__file__).with_suffix(".rs"), project / "src/main.rs")

    # The discovery worker calls just this synchronous pair, not the Git CLI.
    info = (root / "git-utils/src/info.rs").read_text()
    functions = []
    for name in ["get_git_repo_root", "find_ancestor_git_entry"]:
        [source] = re.findall(rf"^(?:pub )?fn {name}\(.*?^\}}", info, re.M | re.S)
        functions.append(source)
    (project / "git-utils").mkdir()
    (project / "git-utils/lib.rs").write_text(
        "use std::path::{Path, PathBuf};\n" + "\n".join(functions) + "\n"
    )
    (project / "git-utils/Cargo.toml").write_text("""[package]
name="codex-git-utils"
version="0.1.0"
edition="2024"
[lib]
path="lib.rs"
""")
    (project / "absolute-path/Cargo.toml").write_text("""[package]
name="codex-utils-absolute-path"
version="0.1.0"
edition="2024"
[dependencies]
dirs="6"
dunce="1.0.4"
schemars="0.8.22"
serde={version="1",features=["derive","rc"]}
ts-rs={version="11",features=["serde-json-impl","no-serde-warnings"]}
""")
    (project / "Cargo.toml").write_text("""[package]
name="codex-utils-git-discovery"
version="0.1.0"
edition="2024"
[[bin]]
name="git-discovery-oracle"
path="src/main.rs"
[dependencies]
codex-git-utils={path="git-utils"}
codex-utils-absolute-path={path="absolute-path"}
futures={version="0.3",default-features=false,features=["std","async-await"]}
tokio={version="1",features=["sync","rt","macros"]}
tracing="0.1.44"
serde_json="1.0.157"
[dev-dependencies]
pretty_assertions="1.4.1"
tempfile="3.23.0"
tokio={version="1",features=["rt-multi-thread","time"]}
[profile.dev]
debug=0
""")
    for args in [["test", "--lib"], ["build", "--bin", "git-discovery-oracle"]]:
        subprocess.run(
            ["cargo", *args, "--offline", "--quiet", "--target-dir", target],
            cwd=project,
            check=True,
            timeout=180,
        )
    return target / "debug/git-discovery-oracle"
