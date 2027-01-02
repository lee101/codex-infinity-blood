use std::borrow::Cow;
use std::sync::Arc;

use codex_context_fragments::ContextualUserFragment;
use codex_guardian_context::*;
use codex_history::{ResponseItemEnvelope, RetainedContextOrder, RetainedUserMessage};
use codex_protocol::ResponseItemId;
use codex_protocol::models::ResponseItem;
use codex_protocol::user_input::UserInput;
use serde_json::{Value, json};

fn parse_target(s: &str) -> ContextTarget {
    match s {
        "sync" => ContextTarget::Sync,
        "async" => ContextTarget::Async,
        _ => panic!("unknown target: {s}"),
    }
}

fn parse_budgeting(s: &str) -> ContextBudgeting {
    match s {
        "fixed" => ContextBudgeting::Fixed,
        "elastic" => ContextBudgeting::Elastic,
        _ => panic!("unknown budgeting: {s}"),
    }
}

fn parse_format(s: &str) -> TranscriptFormat {
    match s {
        "line" => TranscriptFormat::Line,
        "json" => TranscriptFormat::Json,
        _ => panic!("unknown format: {s}"),
    }
}

fn parse_order(v: &Value) -> RetainedContextOrder {
    let arr = v.as_array().unwrap();
    let kind = arr[0].as_str().unwrap();
    let n = arr[1].as_u64().unwrap();
    match kind {
        "inherited" => RetainedContextOrder::Inherited(n),
        "local" => RetainedContextOrder::Local(n),
        _ => panic!("unknown order: {kind}"),
    }
}

fn canonicalize(v: Value) -> Value {
    match v {
        Value::Array(items) => Value::Array(items.into_iter().map(canonicalize).collect()),
        Value::Object(map) => {
            let mut entries: Vec<(String, Value)> = map
                .into_iter()
                .map(|(k, v)| (k, canonicalize(v)))
                .collect();
            entries.sort_by(|a, b| a.0.cmp(&b.0));
            let mut out = serde_json::Map::new();
            for (k, v) in entries {
                out.insert(k, v);
            }
            Value::Object(out)
        }
        other => other,
    }
}

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "truncate" => {
            let (text, max_tokens): (String, usize) = serde_json::from_str(data)?;
            json!(truncate_text(&text, max_tokens))
        }
        "bucket" => {
            let tokens: usize = serde_json::from_str(data)?;
            json!(request_token_bucket(tokens))
        }
        "elastic_config" => {
            let cfg: ElasticBudgetConfig = serde_json::from_str(data)?;
            let valid = match cfg.validate() {
                Ok(()) => json!("ok"),
                Err(SectionError::SectionMinimumTotalExceeded { total }) => {
                    json!(["exceeded", total.to_string()])
                }
                Err(_) => json!("err"),
            };
            json!([
                "ok",
                valid,
                cfg.total_minimum_tokens().to_string(),
                cfg.selected_exec_tools(),
                canonicalize(serde_json::to_value(&cfg)?),
            ])
        }
        "elastic_sync_default" => {
            let cfg = ElasticBudgetConfig::synchronous().unwrap();
            json!([
                cfg.total_minimum_tokens().to_string(),
                elastic_sender_text_entry_bytes(8000),
                elastic_sender_text_entry_bytes(100),
                canonicalize(serde_json::to_value(&cfg)?),
            ])
        }
        "root_msg" => {
            let msg: GuardianRootMessage = serde_json::from_str(data)?;
            let rt = serde_json::to_value(&msg)?;
            let rendered = msg.render();
            json!([rt, rendered])
        }
        "action_for_review" => {
            let val: Value = serde_json::from_str(data)?;
            canonicalize(action_for_review(val))
        }
        "mcp_action" => {
            let (action, reason, enclosing_id, max_entry_tokens, pres): (
                Value,
                Option<String>,
                Option<String>,
                Option<usize>,
                String,
            ) = serde_json::from_str(data)?;
            let presentation = match pres.as_str() {
                "sync_full" => ActionPresentation::SyncFull,
                "sync_delta" => ActionPresentation::SyncDelta,
                "async" => ActionPresentation::Async,
                _ => panic!("unknown presentation: {pres}"),
            };
            match PlannedAction::for_mcp(
                action,
                reason,
                enclosing_id.as_deref(),
                None,
                max_entry_tokens,
            ) {
                Ok(pa) => json!(["ok", pa.arguments_truncated, pa.render(presentation)]),
                Err(_) => json!("err"),
            }
        }
        "subagent_reply" => {
            let item: ResponseItem = serde_json::from_str(data)?;
            match subagent_reply_output(&item) {
                Some(out) => json!(["some", canonicalize(serde_json::to_value(&out)?)]),
                None => json!("none"),
            }
        }
        "trusted_tool" => {
            let (server, connector_id, source_kind, source_path): (
                String,
                Option<String>,
                String,
                String,
            ) = serde_json::from_str(data)?;
            let source = match source_kind.as_str() {
                "user" => TrustedToolSource::UserConfiguration(source_path),
                "plugin" => TrustedToolSource::PluginServiceOrchestrator,
                _ => panic!("unknown source_kind: {source_kind}"),
            };
            let tool = TrustedTool {
                server,
                connector_id,
                source,
            };
            let item: ResponseItem = ContextualUserFragment::into(tool);
            canonicalize(serde_json::to_value(&item)?)
        }
        "trusted_skills" => {
            let paths: Vec<String> = serde_json::from_str(data)?;
            let skills = TrustedSkills { paths };
            let item: ResponseItem = ContextualUserFragment::into(skills);
            canonicalize(serde_json::to_value(&item)?)
        }
        "permissions" => {
            let (env_id, denied_paths, denied_globs, escalated, target_str): (
                Option<String>,
                Vec<String>,
                Vec<String>,
                bool,
                String,
            ) = serde_json::from_str(data)?;
            let perms = PermissionContext {
                environment_id: env_id,
                denied_paths,
                denied_globs,
                reviewing_escalated_exec: escalated,
            };
            let target = parse_target(&target_str);
            let profile = match target {
                ContextTarget::Sync => ContextProfile::synchronous(),
                ContextTarget::Async => ContextProfile::asynchronous(),
            };
            let history: Vec<ResponseItem> = Vec::new();
            let input = SectionInput {
                target,
                history: &history,
                transcript: &profile.transcript,
                is_selected_exec_output: None,
                root_conversation: &[],
                root_conversation_candidates: None,
                trusted_user_answers: &[],
                planned_action: None,
                permissions: Some(&perms),
                previous_reviews: None,
                trusted_tool: None,
                trusted_skill_paths: &[],
                images: None,
                node_repl: None,
            };
            match default_registry().prepare(&input) {
                Ok(collected) => {
                    let pres = match target {
                        ContextTarget::Sync => ContextPresentation::SyncFull { session_id: "s1" },
                        ContextTarget::Async => ContextPresentation::Async,
                    };
                    let composed = prepare_context(
                        Cow::Owned(collected),
                        &profile,
                        0,
                        pres,
                        ContextBudgeting::Fixed,
                        &[],
                    )
                    .unwrap();
                    let msgs = composed.into_messages();
                    json!(["ok", canonicalize(serde_json::to_value(&msgs)?)])
                }
                Err(_) => json!("err"),
            }
        }
        "review_evidence" => {
            let (budgeting_s, correlation, decision, action, rationale): (
                String,
                Value,
                Value,
                String,
                Option<String>,
            ) = serde_json::from_str(data)?;
            let rendered = render_review_evidence(ReviewEvidence {
                budgeting: parse_budgeting(&budgeting_s),
                correlation: &correlation,
                decision: &decision,
                action: &action,
                rationale: rationale.as_deref(),
            });
            json!([rendered.body, rendered.truncations.len()])
        }
        "previous_reviews" => {
            let (budgeting_s, raw_frags): (String, Vec<(String, String)>) =
                serde_json::from_str(data)?;
            let frags = raw_frags
                .into_iter()
                .map(|(id, fragment)| PreviousReview {
                    id: ResponseItemId::from_server(id),
                    fragment,
                })
                .collect();
            match PreviousReviews::for_budgeting(frags, parse_budgeting(&budgeting_s)) {
                Ok(reviews) => {
                    let env = reviews.into_annotated_message();
                    let ids: Vec<String> = env
                        .metadata
                        .as_ref()
                        .map(|m| {
                            m.guardian_review_ids
                                .iter()
                                .map(|id| id.as_str().to_owned())
                                .collect()
                        })
                        .unwrap_or_default();
                    json!(["ok", canonicalize(serde_json::to_value(&env.item)?), ids])
                }
                Err(_) => json!("err"),
            }
        }
        "transcript_pipeline" => {
            let (items, format_s, target_s, delta, offset, budgeting_s, action_json): (
                Vec<ResponseItem>,
                String,
                String,
                bool,
                usize,
                String,
                Option<String>,
            ) = serde_json::from_str(data)?;
            let target = parse_target(&target_s);
            let mut profile = match target {
                ContextTarget::Sync => ContextProfile::synchronous(),
                ContextTarget::Async => ContextProfile::asynchronous(),
            };
            profile.transcript_format = parse_format(&format_s);
            let planned = action_json.map(|json| PlannedAction {
                kind: PlannedActionKind::Command { json },
                reason: None,
                arguments_truncated: false,
                tool_descriptions: None,
            });
            let input = SectionInput {
                target,
                history: &items,
                transcript: &profile.transcript,
                is_selected_exec_output: None,
                root_conversation: &[],
                root_conversation_candidates: None,
                trusted_user_answers: &[],
                planned_action: planned.as_ref(),
                permissions: None,
                previous_reviews: None,
                trusted_tool: None,
                trusted_skill_paths: &[],
                images: None,
                node_repl: None,
            };
            let collected = default_registry().prepare(&input).unwrap();
            let pres = match (target, delta) {
                (ContextTarget::Sync, false) => ContextPresentation::SyncFull { session_id: "sess" },
                (ContextTarget::Sync, true) => ContextPresentation::SyncDelta { session_id: "sess" },
                (ContextTarget::Async, false) => ContextPresentation::Async,
                (ContextTarget::Async, true) => ContextPresentation::AsyncDelta,
            };
            match prepare_context(
                Cow::Owned(collected),
                &profile,
                offset,
                pres,
                parse_budgeting(&budgeting_s),
                &[],
            ) {
                Ok(composed) => {
                    let est = composed.estimated_tokens();
                    let costs: Vec<(String, usize, usize, usize)> = composed
                        .section_costs()
                        .map(|(id, c)| (id.to_owned(), c.text_bytes, c.image_bytes, c.image_count))
                        .collect();
                    let msgs = composed.into_messages();
                    json!(["ok", est, costs, canonicalize(serde_json::to_value(&msgs)?)])
                }
                Err(_) => json!("err"),
            }
        }
        "enforce_budget" => {
            let (items, max_input_tokens, existing_context_tokens, allow_hist): (
                Vec<ResponseItem>,
                usize,
                usize,
                bool,
            ) = serde_json::from_str(data)?;
            let profile = ContextProfile::synchronous();
            let planned = PlannedAction {
                kind: PlannedActionKind::Command {
                    json: "{\"cmd\":\"ls\"}".to_owned(),
                },
                reason: None,
                arguments_truncated: false,
                tool_descriptions: None,
            };
            let input = SectionInput {
                target: ContextTarget::Sync,
                history: &items,
                transcript: &profile.transcript,
                is_selected_exec_output: None,
                root_conversation: &[],
                root_conversation_candidates: None,
                trusted_user_answers: &[],
                planned_action: Some(&planned),
                permissions: None,
                previous_reviews: None,
                trusted_tool: None,
                trusted_skill_paths: &[],
                images: None,
                node_repl: None,
            };
            let collected = default_registry().prepare(&input).unwrap();
            let composed = prepare_context(
                Cow::Owned(collected),
                &profile,
                0,
                ContextPresentation::SyncFull { session_id: "s1" },
                ContextBudgeting::Fixed,
                &[],
            )
            .unwrap();
            let ht = if allow_hist {
                HistoryTruncation::Allow
            } else {
                HistoryTruncation::Preserve
            };
            match composed.enforce_budget(
                RequestBudget {
                    max_input_tokens,
                    existing_context_tokens,
                },
                "Budget omission notice.".to_owned(),
                ht,
            ) {
                Ok(fitted) => {
                    let has_om = fitted.has_budget_omission();
                    let msgs = fitted.into_messages();
                    json!(["ok", has_om, canonicalize(serde_json::to_value(&msgs)?)])
                }
                Err(_) => json!("err"),
            }
        }
        "elastic_allocate" => {
            let (items, cfg_val, max_input_tokens, existing_context_tokens): (
                Vec<ResponseItem>,
                Value,
                usize,
                usize,
            ) = serde_json::from_str(data)?;
            let cfg: ElasticBudgetConfig = serde_json::from_value(cfg_val)?;
            let profile = ContextProfile::synchronous();
            let planned = PlannedAction {
                kind: PlannedActionKind::Command {
                    json: "{\"cmd\":\"git status\"}".to_owned(),
                },
                reason: None,
                arguments_truncated: false,
                tool_descriptions: None,
            };
            let input = SectionInput {
                target: ContextTarget::Sync,
                history: &items,
                transcript: &profile.transcript,
                is_selected_exec_output: None,
                root_conversation: &[],
                root_conversation_candidates: None,
                trusted_user_answers: &[],
                planned_action: Some(&planned),
                permissions: None,
                previous_reviews: None,
                trusted_tool: None,
                trusted_skill_paths: &[],
                images: None,
                node_repl: None,
            };
            let collected = default_registry().prepare(&input).unwrap();
            let composed = prepare_context(
                Cow::Owned(collected),
                &profile,
                0,
                ContextPresentation::SyncFull { session_id: "s1" },
                ContextBudgeting::Elastic,
                &[],
            )
            .unwrap();
            let res = composed
                .prepare_elastic_entries(&cfg)
                .and_then(|p| p.prepare_delivery(&[]))
                .and_then(|p| {
                    p.enforce_budget(
                        RequestBudget {
                            max_input_tokens,
                            existing_context_tokens,
                        },
                        "Elastic omission notice.".to_owned(),
                    )
                });
            match res {
                Ok(admitted) => {
                    let has_om = admitted.has_budget_omission();
                    let truncated = canonicalize(serde_json::to_value(&admitted.truncated)?);
                    let msgs = admitted.into_messages();
                    json!(["ok", has_om, truncated, canonicalize(serde_json::to_value(&msgs)?)])
                }
                Err(_) => json!("err"),
            }
        }
        "history_ops" => {
            let (budgeting_s, items, rollback_idx): (String, Vec<ResponseItem>, Option<usize>) =
                serde_json::from_str(data)?;
            let mut history = TranscriptHistory::new(1, parse_budgeting(&budgeting_s));
            let envs: Vec<ResponseItemEnvelope> =
                items.into_iter().map(ResponseItemEnvelope::new).collect();
            for env in &envs {
                history.record(env);
            }
            if let Some(idx) = rollback_idx {
                history.truncate_before(&envs[idx]);
            }
            let cp: Vec<ResponseItem> = history
                .checkpoint()
                .0
                .into_iter()
                .map(ResponseItemEnvelope::into_item)
                .collect();
            json!([history.generation(), canonicalize(serde_json::to_value(&cp)?)])
        }
        "images_collect" => {
            let (items, enabled, include_tool_outputs): (Vec<ResponseItem>, bool, bool) =
                serde_json::from_str(data)?;
            let collected = TranscriptImages::collect(
                &items,
                TranscriptImageInput {
                    enabled,
                    include_tool_outputs,
                    node_repl_images: &[],
                },
            );
            json!([
                collected.omitted_bytes,
                canonicalize(serde_json::to_value(&collected.images)?),
            ])
        }
        "node_repl" => {
            let (raw_resps, omitted, mode_s, budgeting_s): (
                Vec<(u64, String, Vec<UserInput>)>,
                u64,
                String,
                String,
            ) = serde_json::from_str(data)?;
            let resps: Vec<Arc<NodeReplResponse>> = raw_resps
                .into_iter()
                .map(|(sequence, provenance, items)| {
                    Arc::new(NodeReplResponse {
                        sequence,
                        provenance,
                        items,
                    })
                })
                .collect();
            let mode = match mode_s.as_str() {
                "disabled" => NodeReplReviewEvidenceMode::Disabled,
                "text_only" => NodeReplReviewEvidenceMode::TextOnly,
                "multimodal" => NodeReplReviewEvidenceMode::Multimodal,
                _ => panic!("unknown mode: {mode_s}"),
            };
            let ctx = NodeReplContext {
                responses: &resps,
                omitted_responses: omitted,
                mode,
                budgeting: parse_budgeting(&budgeting_s),
            };
            let inputs: Vec<Value> = ctx
                .render_inputs()
                .into_iter()
                .map(|b| canonicalize(serde_json::to_value(&b.content).unwrap()))
                .collect();
            json!(inputs)
        }
        "root_candidates" => {
            let (raw_users, raw_legacy, raw_boundaries, budgeting_s): (
                Vec<(Option<Value>, GuardianRootMessage)>,
                Vec<RetainedUserMessage>,
                Vec<Value>,
                String,
            ) = serde_json::from_str(data)?;
            let user_messages = raw_users
                .into_iter()
                .map(|(ord, message)| RootMessageCandidate {
                    order: ord.as_ref().map(parse_order),
                    message,
                })
                .collect();
            let boundaries: Vec<RetainedContextOrder> =
                raw_boundaries.iter().map(parse_order).collect();
            let candidates = RootConversationCandidates {
                user_messages,
                assistant_messages: Vec::new(),
                retained_assistants: Vec::new(),
                delivered_messages: Vec::new(),
                retained_user_sources: Vec::new(),
                latest_user_turn_id: None,
                missing_root_instructions: !raw_legacy.is_empty(),
                missing_assistant_context: false,
                missing_verified_answers: false,
            };
            let budgeting = parse_budgeting(&budgeting_s);
            let fixed = prepare_root_candidates(&candidates, raw_legacy.clone(), ContextBudgeting::Fixed);
            let elastic = prepare_root_candidates(&candidates, raw_legacy, ContextBudgeting::Elastic);
            let input = RootConversationInput::new(fixed, boundaries, move || elastic.clone());
            let prepared = input.prepare(budgeting);
            let rendered: Vec<String> = prepared
                .messages
                .into_iter()
                .map(GuardianRootMessage::render)
                .collect();
            json!([prepared.missing_root_instructions, rendered])
        }
        "estimate_tokens" => {
            let item: ResponseItem = serde_json::from_str(data)?;
            json!(estimate_input_tokens(&item))
        }
        _ => panic!("unknown operation: {op}"),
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
