mod thread_id;

use std::io::BufRead;
use thread_id::{RolloutId, ThreadId};

fn main() {
    let generated: RolloutId = ThreadId::default();
    assert_eq!(generated.uuid.get_version_num(), 7);
    assert_eq!(generated.uuid.get_variant(), uuid::Variant::RFC4122);
    for line in std::io::stdin().lock().lines() {
        let line = line.unwrap();
        let id = serde_json::from_str::<ThreadId>(&line).ok();
        if let Ok(raw) = serde_json::from_str::<String>(&line) {
            assert_eq!(id, ThreadId::from_string(&raw).ok());
        }
        match id {
            Some(id) => {
                assert_eq!(ThreadId::from_u128(id.uuid.as_u128()), id);
                println!("{}", serde_json::to_string(&id).unwrap());
            }
            None => println!("invalid"),
        }
    }
}
