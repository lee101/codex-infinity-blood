use codex_history::*;
use codex_protocol::models::ResponseItem;
use codex_protocol::turn_input::InjectedResponseItem;
use serde_json::{Value, json};

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "heartbeat_parse" => {
            let text: String = serde_json::from_str(data)?;
            let item = ResponseItem::Message {
                id: None,
                status: None,
                encrypted_content: None,
                role: "user".to_string(),
                content: vec![codex_protocol::models::ContentItem::InputText { text }],
                phase: None,
                internal_chat_message_metadata_passthrough: Some(
                    codex_protocol::models::InternalChatMessageMetadataPassthrough {
                        content_item_kinds: Some(vec![
                            codex_protocol::models::ContentItemKind(
                                HEARTBEAT_CONTENT_KIND.to_string(),
                            ),
                        ]),
                        ..Default::default()
                    },
                ),
            };
            let origin = UserInputOrigin::from_message(&item);
            let parsed = Heartbeat::from_message(&item)
                .map(|h| json!([h.automation_id, h.timestamp, h.instructions]));
            json!([origin, parsed])
        }
        "trigger_origin" => {
            let trigger: Option<String> = serde_json::from_str(data)?;
            json!(UserInputOrigin::from_turn_trigger(trigger.as_deref()))
        }
        "sender_bound" => {
            let mut s: SenderUserMessages = serde_json::from_str(data)?;
            s.bound();
            serde_json::to_value(&s)?
        }
        "metadata" => {
            let mut m: CodexHarnessMetadata = serde_json::from_str(data)?;
            let delivery = m
                .confirmed_delivery()
                .map(|(t, inc)| json!([t, inc]));
            let sources = m.guardian_delivery_sources().cloned().collect::<Vec<_>>();
            let encoded = serde_json::to_value(&m)?;
            m.mark_retained_sources_incomplete();
            let after_incomplete = serde_json::to_value(&m)?;
            json!([encoded, delivery, sources, after_incomplete])
        }
        "injected" => {
            let injected: InjectedResponseItem = serde_json::from_str(data)?;
            let env = ResponseItemEnvelope::from(injected);
            json!([
                env.is_always_retained(),
                env.child_retention(),
                env.has_explicit_retention_pin(),
                env.metadata
            ])
        }
        "compaction_checkpoint" => {
            let (item, model_hash, reviewer): (ResponseItem, Option<String>, Option<String>) =
                serde_json::from_str(data)?;
            let cp = CompactionCheckpoint::from_item(&item, model_hash.as_deref());
            json!(cp.map(|c| json!([c.is_usable(), c.is_compatible_with(reviewer.as_deref())])))
        }
        "retained_event" => {
            let ev: RetainedContextEvent = serde_json::from_str(data)?;
            serde_json::to_value(&ev)?
        }
        "retained_context" => {
            let mut rc: RetainedContext = serde_json::from_str(data)?;
            let encoded = serde_json::to_value(&rc)?;
            let entries = rc
                .ordered_entries()
                .map(|(ord, entry)| match entry {
                    RetainedContextEntry::UserMessage(m) => json!([ord, "user", m]),
                    RetainedContextEntry::AssistantMessage(m) => json!([ord, "assistant", m]),
                    RetainedContextEntry::VerifiedAnswer(a) => json!([ord, "answer", a]),
                })
                .collect::<Vec<_>>();
            let fixed = rc.fixed_message_view().into_owned();
            let summary = json!([
                rc.verified_answers_complete(),
                rc.user_messages_complete(),
                rc.has_missing_user_messages(),
                rc.has_inherited_user_messages(),
                rc.has_omitted_assistant_messages(),
                rc.sender_user_messages(),
                rc.reserve_order(),
            ]);
            json!([encoded, entries, fixed, summary])
        }
        "reconcile" => {
            let (rc, live): (Option<RetainedContext>, Vec<(Option<u64>, RetainedUserMessage)>) =
                serde_json::from_str(data)?;
            let reconciled = ReconciledRetainedContext::new(rc.as_ref(), live);
            let entries = reconciled
                .ordered_entries()
                .map(|(ord, entry)| match entry {
                    RetainedContextEntry::UserMessage(m) => json!([ord, "user", m]),
                    RetainedContextEntry::AssistantMessage(m) => json!([ord, "assistant", m]),
                    RetainedContextEntry::VerifiedAnswer(a) => json!([ord, "answer", a]),
                })
                .collect::<Vec<_>>();
            json!([
                reconciled.latest_user_turn_id,
                reconciled.missing_user_messages,
                entries
            ])
        }
        "compacted_item" => {
            let item: CompactedItem = serde_json::from_str(data)?;
            let encoded = serde_json::to_value(&item)?;
            let as_msg = ResponseItem::from(item);
            json!([encoded, as_msg])
        }
        "rollout_item" => {
            let item: RolloutItem = serde_json::from_str(data)?;
            let encoded = serde_json::to_value(&item)?;
            let ordinals = next_model_id_ordinals(std::slice::from_ref(&item));
            json!([
                encoded,
                item.realtime_handoff_id(),
                item.realtime_observed_at_ms(),
                item.realtime_item(),
                resume_multi_agent_version(&item),
                ordinals
            ])
        }
        "rollout_line" => {
            let mut val: Value = serde_json::from_str(data)?;
            let obj = val.as_object_mut().ok_or_else(|| {
                serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidData,
                    "expected object",
                ))
            })?;
            let ts_val = obj.remove("timestamp").ok_or_else(|| {
                serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidData,
                    "missing timestamp",
                ))
            })?;
            let timestamp: String = serde_json::from_value(ts_val)?;
            let ordinal: Option<u64> = match obj.remove("ordinal") {
                Some(v) => serde_json::from_value(v)?,
                None => None,
            };
            let item: RolloutItem = serde_json::from_value(val)?;
            let line = RolloutLine {
                timestamp,
                ordinal,
                item,
            };
            serde_json::to_value(&line)?
        }
        "ordinals" => {
            let mut items: Vec<RolloutItem> = serde_json::from_str(data)?;
            let before = next_model_id_ordinals(&items);
            let stamped = stamp_item_ordinals(0, &mut items);
            json!([before, stamped, items])
        }
        _ => panic!("unknown operation"),
    })
}

fn main() {
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
