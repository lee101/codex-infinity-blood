mod response_item_id;

use response_item_id::{OptionalWireItemId, ResponseItemId};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::hash::{DefaultHasher, Hash, Hasher};
use std::io::BufRead;

#[derive(Serialize, Deserialize)]
#[serde(transparent)]
struct Wire(#[serde(with = "OptionalWireItemId")] Option<ResponseItemId>);

// The upstream tests exercise the ID field of a raw message. Keep just its
// envelope here; all ID handling uses the original protocol wire adapter.
mod models {
    use super::*;

    #[derive(Serialize, Deserialize)]
    #[serde(tag = "type", rename_all = "snake_case")]
    pub enum ResponseItem {
        Message {
            #[serde(default, skip_serializing_if = "Option::is_none")]
            #[serde(with = "OptionalWireItemId")]
            id: Option<ResponseItemId>,
            role: String,
            content: Vec<Value>,
        },
    }

    #[cfg(test)]
    impl ResponseItem {
        pub fn id(&self) -> Option<&ResponseItemId> {
            let Self::Message { id, .. } = self;
            id.as_ref()
        }
    }
}

fn message(id: Option<ResponseItemId>) -> models::ResponseItem {
    models::ResponseItem::Message {
        id,
        role: "assistant".into(),
        content: vec![],
    }
}

fn hash(id: &ResponseItemId) -> u64 {
    let mut state = DefaultHasher::new();
    id.hash(&mut state);
    state.finish()
}

fn evaluate([op, a, b]: [String; 3]) -> Option<Value> {
    let id = match op.as_str() {
        "server" => ResponseItemId::from_server(a),
        "parse" => serde_json::from_str(&a).ok()?,
        "suffix" => ResponseItemId::with_suffix(&a, b),
        "generated" => ResponseItemId::generated(&a, serde_json::from_str(&b).ok()?),
        "reserve" => {
            ResponseItemId::from_server(a).with_generation_prefix(&serde_json::from_str(&b).ok()?)
        }
        "admitted" => ResponseItemId::for_admitted_user_input(uuid::Uuid::parse_str(&a).ok()?),
        "wire" => match serde_json::from_str::<Wire>(&a).ok()?.0 {
            Some(value) => value,
            None => return Some(json!([Wire(None), message(None)])),
        },
        _ => panic!("unknown fixture: {op}"),
    };
    let wire = serde_json::to_value(Wire(Some(id.clone()))).unwrap();
    let parsed = serde_json::from_value::<Wire>(wire.clone())
        .unwrap()
        .0
        .unwrap();
    assert!(parsed.allocation().is_none());
    assert_eq!(parsed, id);
    assert_eq!(parsed.cmp(&id), std::cmp::Ordering::Equal);
    assert_eq!(hash(&parsed), hash(&id));
    let persisted = serde_json::to_value(&id).unwrap();
    let restored = serde_json::from_value::<ResponseItemId>(persisted.clone()).unwrap();
    assert_eq!(restored, id);
    assert_eq!(restored.allocation(), id.allocation());
    Some(json!([
        id.as_str(),
        id.user_message_item_id(),
        id.is_admitted_user_input(),
        id.is_prefixed(),
        persisted,
        wire,
        message(Some(id.clone()))
    ]))
}

fn main() {
    for line in std::io::stdin().lock().lines() {
        let row = serde_json::from_str(&line.unwrap()).unwrap();
        println!("{}", serde_json::to_string(&evaluate(row)).unwrap());
    }
}
