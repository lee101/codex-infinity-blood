use codex_config::types::HistoryPersistence;
use codex_message_history::{
    HistoryBatchCursor, HistoryConfig, append_entry, history_metadata, lookup, lookup_batch,
};
use serde_json::json;

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let config = HistoryConfig {
        codex_home: (&args[0]).into(),
        persistence: if args[1] == "disabled" {
            HistoryPersistence::None
        } else {
            HistoryPersistence::SaveAll
        },
        max_bytes: if args[1] == "disabled" || args[1] == "-" {
            None
        } else {
            Some(args[1].parse().unwrap())
        },
    };
    if args[2] == "append" {
        append_entry(&args[4], &args[3], &config).await.unwrap();
        return;
    }

    let (inode, rows) = history_metadata(&config).await;
    if args[2] == "metadata" {
        println!("{}", json!([inode, rows]));
        return;
    }

    let id = match args[3].as_str() {
        "zero" => 0,
        "wrong" => inode + 1,
        "current" => inode,
        _ => panic!(),
    };
    let offset: usize = args[4].parse().unwrap();
    if args[2] == "lookup" {
        println!("{}", json!(lookup(id, offset, &config)));
        return;
    }
    assert_eq!(args[2], "batch");
    let mut cursor = HistoryBatchCursor::new(offset);
    loop {
        let batch = lookup_batch(id, cursor, &config).unwrap();
        for row in batch.entries {
            println!("{}", json!([row.offset, row.entry]));
        }
        println!("{}", json!(batch.next_older_cursor.map(|c| c.end_offset())));
        let Some(older) = batch.next_older_cursor else {
            break;
        };
        assert!(older.end_offset() < cursor.end_offset());
        cursor = older;
    }
}
