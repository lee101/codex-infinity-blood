"""Build the unmodified graph store against the SQLite portion of StateRuntime."""

import json
import os
import shutil
import subprocess
from pathlib import Path


def compile_oracle(stage, root):
    """Compile upstream graph queries without initializing unrelated Codex stores."""
    root = Path(root).resolve()
    project = Path(stage).resolve() / "rust"
    project.mkdir()
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(Path(__file__).with_suffix(".rs"), project / "main.rs")

    def manifest(folder, name, target, deps):
        folder.mkdir(exist_ok=True)
        (folder / "Cargo.toml").write_text(f"""[package]
name="{name}"
version="0.1.0"
edition="2024"
[lib]
path={json.dumps(str(target))}
{deps}
""")

    manifest(
        project / "protocol",
        "codex-protocol",
        root / "protocol/src/thread_id.rs",
        """[dependencies]
uuid={version="1",features=["v7"]}
serde={version="1",features=["derive"]}
schemars="0.8.22"
ts-rs="11"
""",
    )
    sqlite = 'sqlx={version="=0.9.1",default-features=false,features=["runtime-tokio","sqlite-bundled"]}'
    state = project / "state"
    manifest(
        state,
        "codex-state",
        "lib.rs",
        f"""[dependencies]
codex-protocol={{path="../protocol"}}
anyhow="1"
strum={{version="0.27.2",features=["derive"]}}
tokio={{version="1",features=["time"]}}
libsqlite3-sys={{version="0.39.1",default-features=false}}
{sqlite}
""",
    )
    source = root / "state/src"
    threads = (source / "runtime/threads.rs").read_text()
    start = threads.index("    pub async fn upsert_thread_spawn_edge(")
    end = threads.index("    async fn insert_thread_spawn_edge_if_absent(", start)
    # Only the pool and Debug accessor are needed from the wider state runtime.
    (state / "lib.rs").write_text(f"""
#[path={json.dumps(str(source / "model/graph.rs"))}]
mod graph;
#[allow(dead_code)] // The standalone graph operations only use single-statement writes.
#[path={json.dumps(str(source / "sqlite/busy_retry.rs"))}]
mod busy_retry;
pub use graph::DirectionalThreadSpawnEdgeStatus;
use busy_retry::SqliteWriteQueryExt;
use codex_protocol::ThreadId;
use sqlx::{{QueryBuilder, Row, Sqlite, SqlitePool}};
use std::sync::Arc;

pub struct StateRuntime {{ pub pool: Arc<SqlitePool> }}
impl StateRuntime {{
    pub fn sqlite(&self) -> &SqlitePool {{ &self.pool }}
{threads[start:end]}
}}
""")
    manifest(
        project,
        "agent-graph-oracle",
        root / "agent-graph-store/src/lib.rs",
        f"""name="codex_agent_graph_store"
[[bin]]
name="agent-graph-oracle"
path="main.rs"
[dependencies]
codex-protocol={{path="protocol"}}
codex-state={{path="state"}}
serde={{version="1",features=["derive"]}}
thiserror="2"
anyhow="1"
tokio={{version="1",features=["rt","macros"]}}
{sqlite}
[profile.dev]
debug=0
""",
    )
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=300,
    )
    return target / "debug/agent-graph-oracle"
