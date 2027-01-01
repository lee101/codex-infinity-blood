//! Exercise public protocol operations against the pinned Rust workspace.
use codex_protocol::ToolName;
use codex_protocol::config_types::{
    CollaborationMode, CollaborationModeMask, EnvironmentVariablePattern, ShellEnvironmentPolicy,
    ShellEnvironmentPolicyInherit, WebSearchToolConfig,
};
use codex_protocol::mcp::{CallToolResult, Resource, Tool};
use codex_protocol::models::{
    ExecutedToolCall, McpOutputMode, ResponseItem, ToolResultBody, ToolResultMetadata,
    ToolResultSource, ToolResultSources, bound_executed_tool_calls_for_message,
    executed_tool_call_metadata_bytes, format_allow_prefixes,
    normalize_executed_tool_call_completeness,
};
use codex_protocol::openai_models::{GuardianModelPolicy, GuardianScope, ModelInfo};
use codex_protocol::protocol::{
    AdditionalContextEntry, AdditionalContextKind, InterAgentCommunication, Product,
    ReviewOutputEvent, SessionSource, TokenUsage, TokenUsageInfo, UserMessageEvent,
    user_message_preview, validate_thread_goal_objective,
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::io::BufRead;

#[derive(Deserialize)]
struct Batch {
    limit: usize,
    rows: Vec<Row>,
}
#[derive(Deserialize)]
struct Row {
    cell: Option<String>,
    turn: Option<String>,
    complete: bool,
    calls: Vec<Call>,
}
#[derive(Deserialize)]
struct Call {
    name: String,
    args: Value,
    metadata: Option<Value>,
    sources: Option<Vec<String>>,
}

fn budget(batch: Batch) -> Value {
    let mut items = Vec::new();
    for row in batch.rows {
        let mut item: ResponseItem = serde_json::from_value(json!({
            "type":"message", "role":"assistant", "content":[]
        }))
        .unwrap();
        if let Some(cell) = row.cell {
            item.set_tool_call_cell_id(&cell);
        }
        if let Some(turn) = row.turn {
            item.set_turn_id_if_missing(&turn);
        }
        for c in row.calls {
            let mut call = ExecutedToolCall::new(c.name, c.args);
            if let Some(metadata) = c.metadata {
                call.set_tool_result_metadata(ToolResultMetadata::new(&metadata));
            }
            if let Some(ids) = c.sources {
                let sources = ids
                    .into_iter()
                    .map(|id| ToolResultSource {
                        r#type: "doc".into(),
                        id,
                    })
                    .collect();
                call.set_tool_result_sources(ToolResultSources::new(sources));
            }
            item.append_executed_tool_calls(vec![call]);
        }
        if row.complete {
            item.mark_tool_calls_complete();
        }
        items.push(item);
    }
    bound_executed_tool_calls_for_message(&mut items, batch.limit);
    normalize_executed_tool_call_completeness(&mut items);
    let bytes: usize = items.iter().map(executed_tool_call_metadata_bytes).sum();
    assert!(bytes <= batch.limit);
    json!([bytes, items])
}

fn environment(mode: &str, default_filter: bool, exclude: &str, include: &str) -> Value {
    let vars = [
        "HOME",
        "PATH",
        "path",
        "USER",
        "TMPDIR",
        "OTHER",
        "TEST_SECRET",
        "NODE_REPL_AUTH_TOKEN",
    ];
    let mut policy = ShellEnvironmentPolicy {
        inherit: match mode {
            "core" => ShellEnvironmentPolicyInherit::Core,
            "all" => ShellEnvironmentPolicyInherit::All,
            _ => ShellEnvironmentPolicyInherit::None,
        },
        ignore_default_excludes: !default_filter,
        ..Default::default()
    };
    if !exclude.is_empty() {
        policy
            .exclude
            .push(EnvironmentVariablePattern::new(exclude));
    }
    if !include.is_empty() {
        policy
            .include_only
            .push(EnvironmentVariablePattern::new_case_insensitive(include));
    }
    policy.r#set.insert("PATH".into(), "override".into());
    policy
        .r#set
        .insert("node_repl_auth_token".into(), "test".into());
    let vars = vars.map(|key| (key.to_owned(), "sample".to_owned()));
    json!(codex_protocol::shell_environment::create_env_from_vars(
        vars,
        &policy,
        Some("thread")
    ))
}

fn run(op: &str, input: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "budget" => budget(serde_json::from_str(input)?),
        "prefixes" => json!(format_allow_prefixes(serde_json::from_str(input)?)),
        "objective" => json!(validate_thread_goal_objective(serde_json::from_str(input)?).err()),
        "context" => {
            let (name, app): (String, bool) = serde_json::from_str(input)?;
            let kind = if app {
                AdditionalContextKind::Application
            } else {
                AdditionalContextKind::Untrusted
            };
            json!(
                AdditionalContextEntry::new("test".into(), kind)
                    .with_name(name)
                    .validate()
                    .err()
            )
        }
        "environment" => {
            let (mode, filter, exclude, include): (&str, bool, &str, &str) =
                serde_json::from_str(input)?;
            environment(mode, filter, exclude, include)
        }
        "wildcard" => {
            let (pattern, name): (String, String) = serde_json::from_str(input)?;
            json!([
                EnvironmentVariablePattern::new(&pattern).matches(&name),
                EnvironmentVariablePattern::new_case_insensitive(&pattern).matches(&name)
            ])
        }
        "session" => match SessionSource::from_startup_arg(serde_json::from_str(input)?) {
            Ok(s) => json!([
                s,
                s.restriction_product(),
                s.matches_product_restriction(&[Product::Codex]),
                s.is_internal(),
                s.is_non_root_agent()
            ]),
            Err(e) => json!(e),
        },
        "scope" => {
            let tool: ToolName = serde_json::from_str(input)?;
            let scope = GuardianScope::for_tool(&tool);
            json!([
                scope.map(|s| format!("{s:?}")),
                GuardianScope::for_multi_agent_tool(&tool, None).is_some(),
                GuardianScope::for_multi_agent_tool(&tool, Some("team")).is_some()
            ])
        }
        "guardian" => {
            let mut policy: GuardianModelPolicy = serde_json::from_str(input)?;
            let scopes = [
                GuardianScope::ComputerUse,
                GuardianScope::Shell,
                GuardianScope::FileChanges,
                GuardianScope::Mcp,
                GuardianScope::Network,
                GuardianScope::Permissions,
                GuardianScope::NativeTool,
            ];
            let before = scopes.map(|s| policy.review_mode(s));
            let initial = policy.allows_initial_cua_call();
            let scoring = policy.scoring_enabled();
            policy.disable_scoring();
            json!([
                before,
                initial,
                scoring,
                policy,
                policy.allows_initial_cua_call(),
                policy.scoring_enabled()
            ])
        }
        "catalog" => {
            let model: ModelInfo = serde_json::from_str(input)?;
            json!([
                model.resolved_context_window(),
                model.usable_context_window(),
                model.auto_compact_token_limit(),
                model.computer_use_review_required(),
                (["priority", "flex", "default", "unknown"]
                    .map(|tier| model.service_tier_for_request(Some(tier.into()))))
            ])
        }
        "usage" => {
            let (usage, window): (TokenUsage, i64) = serde_json::from_str(input)?;
            let first = TokenUsageInfo::new_or_append(&None, &usage, true, Some(window));
            let second = TokenUsageInfo::new_or_append(&Some(first), &usage, false, None);
            let mut filled = second.clone();
            filled.fill_to_context_window(window);
            json!([
                usage.is_zero(),
                usage.cached_input(),
                usage.non_cached_input(),
                usage.blended_total(),
                usage.percent_of_context_window_remaining(window),
                second,
                filled
            ])
        }
        "preview" => {
            let m: UserMessageEvent = serde_json::from_str(input)?;
            json!([
                user_message_preview(&m),
                m.has_complete_image_order(),
                m.has_complete_audio_order()
            ])
        }
        "review" => {
            let r: ReviewOutputEvent = serde_json::from_str(input)?;
            json!(codex_protocol::review_format::render_review_output_text(&r))
        }
        "agent" => {
            let mut agent: InterAgentCommunication = serde_json::from_str(input)?;
            agent.set_turn_id_if_missing("a");
            agent.set_turn_id_if_missing("b");
            json!([
                agent.to_model_input_item(),
                agent.to_model_input_item_as_message(),
                agent.to_response_input_item()
            ])
        }
        "response" => {
            let mut item: ResponseItem = serde_json::from_str(input)?;
            item.set_turn_id_if_missing("first");
            item.set_turn_id_if_missing("second");
            item.set_create_time_if_missing(123.into());
            item.clear_encrypted_content();
            item.clear_content_item_metadata();
            let references: Vec<_> = item.audio_references().collect();
            let files: Vec<_> = item.file_audio_ids().collect();
            json!([
                item.item_type(),
                item.id_prefix(),
                item.is_user_message(),
                item.turn_id(),
                references,
                files,
                item
            ])
        }
        "plan" => {
            let plan = codex_protocol::auth::PlanType::from_raw_value(serde_json::from_str(input)?);
            let p = codex_protocol::account::PlanType::from(plan);
            json!([
                p,
                p.is_team_like(),
                p.is_education_like(),
                p.is_business_like(),
                p.is_workspace_account(),
                p.has_native_usd_thread_usage(),
                p.supports_thread_usage()
            ])
        }
        "tool" => json!(Tool::from_mcp_value(serde_json::from_str(input)?)?),
        "resource" => json!(Resource::from_mcp_value(serde_json::from_str(input)?)?),
        "mcp" => {
            let result: CallToolResult = serde_json::from_str(input)?;
            let mut body = ToolResultBody::from_mcp_result(&result);
            if let Some(captured) = &mut body {
                captured.set_nested_call_id("id\"1");
            }
            json!([
                result.success(),
                result.without_auth_challenge(),
                result.as_function_call_output_payload(McpOutputMode::PreferStructured),
                result.as_function_call_output_payload(McpOutputMode::PreserveBoth),
                body.as_ref().map(|v| (v.as_json(), v.compact_bytes()))
            ])
        }
        "mask" => {
            let (current, mask): (CollaborationMode, CollaborationModeMask) =
                serde_json::from_str(input)?;
            json!(current.apply_mask(&mask))
        }
        "search" => {
            let (current, update): (WebSearchToolConfig, WebSearchToolConfig) =
                serde_json::from_str(input)?;
            json!(current.merge(&update))
        }
        _ => panic!("unknown operation"),
    })
}

fn main() {
    for line in std::io::stdin().lock().lines() {
        let input = line.unwrap();
        let (op, payload) = input.split_once(' ').unwrap();
        match run(op, payload) {
            Ok(output) => println!("{output}"),
            Err(_) => println!("!"),
        }
    }
}
