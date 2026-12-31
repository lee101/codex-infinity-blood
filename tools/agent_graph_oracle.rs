use codex_agent_graph_store::{AgentGraphStore, LocalAgentGraphStore, ThreadSpawnEdgeStatus};
use codex_protocol::ThreadId;
use codex_state::StateRuntime;
use sqlx::sqlite::{SqliteConnectOptions, SqlitePoolOptions};
use std::io::BufRead;
use std::sync::Arc;

fn status(value: &str) -> anyhow::Result<ThreadSpawnEdgeStatus> {
    match value {
        "open" => Ok(ThreadSpawnEdgeStatus::Open),
        "closed" => Ok(ThreadSpawnEdgeStatus::Closed),
        _ => anyhow::bail!("unknown status"),
    }
}

async fn apply(store: &dyn AgentGraphStore, line: &str) -> anyhow::Result<String> {
    let parts: Vec<_> = line.split_ascii_whitespace().collect();
    match parts.as_slice() {
        ["upsert", parent, child, state] => {
            store
                .upsert_thread_spawn_edge(
                    ThreadId::from_string(parent)?,
                    ThreadId::from_string(child)?,
                    status(state)?,
                )
                .await?;
        }
        ["set", child, state] => {
            store
                .set_thread_spawn_edge_status(ThreadId::from_string(child)?, status(state)?)
                .await?;
        }
        [kind @ ("children" | "descendants"), root, state] => {
            let id = ThreadId::from_string(root)?;
            let filter = match *state {
                "all" => None,
                value => Some(status(value)?),
            };
            let ids = if *kind == "children" {
                store.list_thread_spawn_children(id, filter).await?
            } else {
                store.list_thread_spawn_descendants(id, filter).await?
            };
            return Ok(ids
                .iter()
                .map(ToString::to_string)
                .collect::<Vec<_>>()
                .join(","));
        }
        _ => anyhow::bail!("invalid operation"),
    }
    Ok("ok".into())
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> anyhow::Result<()> {
    let path = std::env::args_os().nth(1).expect("existing SQLite file");
    let options = SqliteConnectOptions::new().filename(path);
    let pool = SqlitePoolOptions::new()
        .max_connections(1)
        .connect_with(options)
        .await?;
    let store = LocalAgentGraphStore::new(Arc::new(StateRuntime {
        pool: Arc::new(pool),
    }));
    for line in std::io::stdin().lock().lines() {
        let result = apply(&store, &line?).await;
        println!("{}", result.as_deref().unwrap_or("internal"));
    }
    Ok(())
}
