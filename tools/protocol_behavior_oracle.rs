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

fn response() -> codex_protocol::error::UnexpectedResponseError {
    codex_protocol::error::UnexpectedResponseError {
        status: 403u16.try_into().unwrap(),
        body: "denied".into(),
        user_message: None,
        url: None,
        cf_ray: None,
        request_id: Some("id".into()),
        identity_authorization_error: None,
        identity_error_code: None,
    }
}
fn failure_case(label: &str) -> Value {
    use codex_protocol::error::{
        AudioInputErrorKind, CodexErr, CodexErrKind, CodexErrorDetails as D, CyberPolicyContext,
        EnvVarError, ProviderRejection, RefreshTokenFailedError, RefreshTokenFailedReason,
        ResponseIncompleteError, RetryLimitReachedError, SandboxErr, SpendLimitScope,
        get_error_message_ui,
    };
    let text = "details".to_owned();
    let details = match label {
        "TurnAborted" => D::TurnAborted,
        "SessionBudgetExceeded" => D::SessionBudgetExceeded,
        "Stream" => D::Stream(text.clone()),
        "WebsocketMessageTooLarge" => D::WebsocketMessageTooLarge,
        "ContentFilter" => D::ContentFilter,
        "ResponseIncomplete" => D::ResponseIncomplete(Box::new(ResponseIncompleteError {
            partial_output: vec![],
            reason: text.clone(),
            response_id: None,
            token_usage: None,
        })),
        "RateLimitExceeded" => D::RateLimitExceeded(text.clone()),
        "ContextWindowExceeded" => D::ContextWindowExceeded,
        "ThreadNotFound" => D::ThreadNotFound(codex_protocol::ThreadId::from_u128(2)),
        "AgentLimitReached" => D::AgentLimitReached { max_threads: 5 },
        "SessionConfiguredNotFirstEvent" => D::SessionConfiguredNotFirstEvent,
        "Timeout" => D::Timeout,
        "RequestTimeout" => D::RequestTimeout,
        "Spawn" => D::Spawn,
        "Interrupted" => D::Interrupted,
        "WorkspaceAccessDenied" => D::WorkspaceAccessDenied(response()),
        "AccessProgramNotEnabled" => {
            D::AccessProgramNotEnabled(ProviderRejection::Http(response()))
        }
        "StrongSessionRequired" => D::StrongSessionRequired(ProviderRejection::Http(response())),
        "UnexpectedStatus" => D::UnexpectedStatus(response()),
        "InvalidRequest" => D::InvalidRequest(text.clone()),
        "InvalidAudioInput" => D::InvalidAudioInput {
            message: text.clone(),
            kind: AudioInputErrorKind::Recording,
        },
        "ModelNotFound" => D::ModelNotFound {
            message: text.clone(),
            status: Some(response().status),
        },
        "InvalidPrompt" => D::InvalidPrompt {
            message: text.clone(),
        },
        "InferenceHookDenied" => D::InferenceHookDenied {
            message: text.clone(),
        },
        "ContentPolicyViolation" => D::ContentPolicyViolation {
            message: text.clone(),
            status: Some(response().status),
        },
        "ToolCollision" => D::ToolCollision(text.clone()),
        "InvalidImageRequest" => D::InvalidImageRequest(),
        "ServerOverloaded" => D::ServerOverloaded,
        "PolicyCapacityUnavailable" => D::PolicyCapacityUnavailable,
        "FlexUnavailable" => D::FlexUnavailable,
        "CyberPolicy" => D::CyberPolicy {
            message: text.clone(),
            context: Box::new(CyberPolicyContext {
                fallback: None,
                response_id: None,
                resolved_program: None,
                token_usage: None,
            }),
        },
        "BioPolicy" => D::BioPolicy {
            message: text.clone(),
        },
        "MisalignmentPolicyViolation" => D::MisalignmentPolicyViolation {
            message: text.clone(),
            misalignment: None,
        },
        "QuotaExceeded" => D::QuotaExceeded,
        "APISpendLimitExceeded" => D::APISpendLimitExceeded(SpendLimitScope::Organization),
        "GatewaySpendLimitExceeded" => D::GatewaySpendLimitExceeded {
            message: text.clone(),
            rate_limits: None,
        },
        "UsageNotIncluded" => D::UsageNotIncluded,
        "InternalServerError" => D::InternalServerError,
        "RetryLimit" => D::RetryLimit(RetryLimitReachedError {
            status: response().status,
            request_id: Some("id".into()),
        }),
        "InternalAgentDied" => D::InternalAgentDied,
        "Sandbox" => D::Sandbox(SandboxErr::Signal(9)),
        "LinuxSandboxExecutableNotProvided" => D::LinuxSandboxExecutableNotProvided,
        "UnsupportedOperation" => D::UnsupportedOperation(text.clone()),
        "RefreshTokenFailed" => D::RefreshTokenFailed(RefreshTokenFailedError::new(
            RefreshTokenFailedReason::Expired,
            text.clone(),
        )),
        "GatewayLoginRequired" => D::GatewayLoginRequired(text.clone()),
        "Fatal" => D::Fatal(text.clone()),
        "UsageAccountingFailed" => D::UsageAccountingFailed(text.clone()),
        "EnvVar" => D::EnvVar(EnvVarError {
            var: "OPTION".into(),
            instructions: Some(text.clone()),
        }),
        _ => panic!("unknown error"),
    };
    let error = CodexErr::new(details);
    let category = CodexErrKind::from(&error);
    let name: &'static str = category.into();
    json!([
        name,
        category,
        error.http_status_code_value(),
        error.requires_http_fallback(),
        error.retry_delay(1).is_some(),
        error.to_error_event(Some("test".into())),
        get_error_message_ui(&error)
    ])
}
#[derive(Deserialize)]
struct Files {
    cwd: codex_utils_path_uri::PathUri,
    roots: Vec<codex_utils_path_uri::PathUri>,
    home: Option<codex_utils_path_uri::PathUri>,
    temp: Option<Vec<codex_utils_path_uri::PathUri>>,
    targets: Vec<codex_utils_path_uri::PathUri>,
    policy: codex_protocol::permissions::RawFileSystemSandboxPolicy,
}

fn permissions(f: Files) -> Value {
    use codex_protocol::permissions::*;
    let ctx = FileSystemSandboxPolicyContext {
        cwd: &f.cwd,
        workspace_roots: &f.roots,
        user_home_dir: f.home.as_ref(),
        temporary_directories: f.temp.as_deref(),
    };
    let Ok(fs) = FileSystemSandboxPolicy::try_from(f.policy) else {
        return Value::Null;
    };
    let conv = f.cwd.infer_path_convention();
    let deny = ReadDenyMatcher::from_context(&fs, &ctx);
    let read = fs.read_path_matcher(&ctx);
    let approved = fs.for_approved_command(&ctx);
    let materialized = fs
        .clone()
        .materialize_project_roots_with_path_uris(&f.roots);
    let access = f
        .targets
        .iter()
        .map(|path| {
            json!([
                fs.resolve_access(path, &ctx),
                fs.can_write_path(path, &ctx),
                read(path),
                deny.as_ref()
                    .is_some_and(|m| m.is_read_denied_uri(path, &ctx)),
                approved.can_write_path(path, &ctx),
                materialized.can_write_path(path, &ctx)
            ])
        })
        .collect::<Vec<_>>();
    let flags = [
        grants_root_write(&fs.entries),
        fs.include_platform_defaults(),
        fs.has_full_disk_read_access_for_convention(conv),
        fs.has_full_disk_write_access_with_context(&ctx),
        fs.has_denied_read_restrictions_for_convention(conv),
        fs.has_configured_writable_roots(&ctx),
        ReadDenyMatcher::try_new_with_context(&fs, &ctx).is_ok(),
        approved.validate_managed_deny_read(&fs, &ctx).is_ok(),
    ];
    json!([
        file_system_root(&ctx),
        flags,
        fs.resolved_entries(&ctx),
        fs.get_unreadable_roots_with_context(&ctx).ok(),
        fs.get_unreadable_globs_with_context(&ctx).ok(),
        RawFileSystemSandboxPolicy::try_from(materialized).ok(),
        RawFileSystemSandboxPolicy::try_from(approved).ok(),
        access
    ])
}

fn roots(roots: &[codex_protocol::protocol::WritableRoot]) -> Value {
    Value::Array(
        roots
            .iter()
            .map(|r| {
                json!([
                    r.root,
                    r.read_only_subpaths,
                    r.protected_entries,
                    r.protected_metadata_names
                ])
            })
            .collect(),
    )
}

fn enforcement(plan: codex_protocol::permissions::ResolvedFileSystemPermissions) -> Value {
    json!([
        plan.has_full_disk_read_access,
        plan.has_full_disk_write_access,
        plan.include_platform_defaults,
        plan.readable_roots,
        roots(&plan.writable_roots),
        plan.unreadable_roots,
        plan.unreadable_globs,
        plan.glob_scan_max_depth
    ])
}

#[derive(Deserialize)]
struct LocalFiles {
    cwd: String,
    paths: Vec<String>,
    policy: codex_protocol::permissions::RawFileSystemSandboxPolicy,
    other: codex_protocol::permissions::RawFileSystemSandboxPolicy,
    network: codex_protocol::permissions::NetworkSandboxPolicy,
}

fn host_permissions(f: LocalFiles) -> Value {
    use codex_protocol::PermissionIntersectionError;
    use codex_protocol::models::PermissionProfile;
    use codex_protocol::permissions::*;
    let Ok(fs) = FileSystemSandboxPolicy::try_from(f.policy) else {
        return Value::Null;
    };
    let Ok(other) = FileSystemSandboxPolicy::try_from(f.other) else {
        return Value::Null;
    };
    let cwd = std::path::Path::new(&f.cwd);
    let profile = PermissionProfile::from_runtime_permissions(&fs, f.network);
    let second =
        PermissionProfile::from_runtime_permissions(&other, NetworkSandboxPolicy::Restricted);
    let read = fs.local_read_path_matcher(cwd).ok();
    let grants = fs.get_writable_roots_with_cwd(cwd);
    let access = f
        .paths
        .iter()
        .map(|name| {
            let path = std::path::Path::new(name);
            json!([
                fs.resolve_access_for_local_path_with_cwd(path, cwd),
                fs.can_write_local_path_with_cwd(path, cwd),
                read.as_ref().map(|m| m(path)),
                forbidden_agent_metadata_write(path, cwd, &fs),
                fs.has_explicit_non_write_entry_for_local_path_with_cwd(path, cwd),
                grants.iter().any(|g| g.is_path_writable(path)),
                fs.allows_reopening(cwd, path, cwd, FileSystemAccessMode::Read),
                fs.allows_reopening(cwd, path, cwd, FileSystemAccessMode::Write)
            ])
        })
        .collect::<Vec<_>>();
    let plans = [
        FileSystemPolicyProjection::Native,
        FileSystemPolicyProjection::PreserveMutableRoots,
        FileSystemPolicyProjection::LinuxMounts,
        FileSystemPolicyProjection::PreSandboxExecutable,
    ]
    .map(|p| fs.resolve_for_enforcement(cwd, p).ok().map(enforcement));
    let linux = fs
        .resolve_for_linux_mounts(cwd, None)
        .ok()
        .map(|(plan, other)| (enforcement(plan), other));
    let legacy = compatibility_sandbox_policy_for_permission_profile(&profile, cwd);
    let compatibility = json!([
        profile.legacy_sandbox_policy_label(cwd),
        profile.to_legacy_sandbox_policy(cwd).ok(),
        profile.to_legacy_sandbox_policy_template().ok(),
        legacy,
        remote_compatibility_sandbox_policy(&profile, cwd),
        roots(&legacy.get_writable_roots_with_cwd(cwd)),
        fs.needs_direct_runtime_enforcement(f.network, cwd)
    ]);
    let intersection =
        match codex_protocol::intersect_effective_permission_profiles(&profile, &second, cwd) {
            Ok(value) => json!(value),
            Err(PermissionIntersectionError::PlatformDefaults) => json!("platform"),
            Err(PermissionIntersectionError::ExternalSandbox) => json!("external"),
            Err(PermissionIntersectionError::UnsupportedPath(_)) => json!("unsupported"),
        };
    json!([
        access,
        roots(&grants),
        plans,
        linux,
        compatibility,
        intersection,
        fs.get_configured_readable_roots_with_cwd(cwd),
        fs.configured_writable_roots_with_cwd(cwd),
        fs.is_semantically_equivalent_to(&other, cwd)
    ])
}

fn run(op: &str, input: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "error" => failure_case(serde_json::from_str(input)?),
        "limit" => {
            let (plan, promo, name, reached): (
                String,
                Option<String>,
                Option<String>,
                Option<codex_protocol::protocol::RateLimitReachedType>,
            ) = serde_json::from_str(input)?;
            let info = codex_protocol::error::UsageLimitReachedError {
                plan_type: Some(codex_protocol::auth::PlanType::from_raw_value(&plan)),
                promo_message: promo,
                rate_limit_reached_type: reached,
                resets_at: None,
                limit_window_minutes: None,
                rate_limits: Some(Box::new(serde_json::from_value(
                    json!({"limit_name":name}),
                )?)),
            };
            json!(info.to_string())
        }
        "host_permissions" => host_permissions(serde_json::from_str(input)?),
        "denied_path" => {
            let name: String = serde_json::from_str(input)?;
            json!(
                codex_protocol::permissions::resolve_denied_path(std::path::Path::new(&name)).ok()
            )
        }
        "permissions" => permissions(serde_json::from_str(input)?),
        "windows_scan" => {
            let (pattern, depth): (String, Option<usize>) = serde_json::from_str(input)?;
            let scan = codex_protocol::permissions::windows_deny_read_glob_scan(&pattern, depth);
            json!([scan.root, scan.pattern_suffix, scan.max_depth])
        }
        "shell_output" => {
            let raw = codex_protocol::exec_output::StreamOutput {
                text: serde_json::from_str::<Vec<u8>>(input)?,
                truncated_after_lines: Some(42),
            };
            let result = raw.from_utf8_lossy();
            json!([result.text, result.truncated_after_lines])
        }
        "format" => json!(codex_protocol::num_format::format_with_separators(
            serde_json::from_str(input)?
        )),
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
        "source_name" => json!(serde_json::from_str::<SessionSource>(input)?.to_string()),
        "final_output" => {
            let output: codex_protocol::protocol::FinalOutput = serde_json::from_str(input)?;
            json!(output.to_string())
        }
        "project_response" => {
            let item: codex_protocol::models::ResponseInputItem = serde_json::from_str(input)?;
            json!(ResponseItem::from(item))
        }
        "preset" => {
            let info: ModelInfo = serde_json::from_str(input)?;
            json!(codex_protocol::openai_models::ModelPreset::from(info))
        }
        "truncation" => {
            let (config, multiplier): (codex_protocol::openai_models::TruncationPolicyConfig, f64) =
                serde_json::from_str(input)?;
            let policy = codex_protocol::protocol::TruncationPolicy::from(config);
            let scaled = policy * multiplier;
            json!([policy, scaled, scaled.token_budget(), scaled.byte_budget()])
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
        "hook" => {
            let fragments: Vec<codex_protocol::items::HookPromptFragment> =
                serde_json::from_str(input)?;
            json!(codex_protocol::items::build_hook_prompt_message(&fragments))
        }
        "parse_hook" => {
            let text: String = serde_json::from_str(input)?;
            json!(codex_protocol::items::parse_hook_prompt_fragment(&text))
        }
        "relative" => {
            let path: String = serde_json::from_str(input)?;
            json!(codex_protocol::items::is_safe_plugin_relative_path(&path))
        }
        "turn_item" => {
            let item: codex_protocol::items::TurnItem = serde_json::from_str(input)?;
            json!([
                item.id(),
                item.as_legacy_events(true),
                item.as_legacy_events(false)
            ])
        }
        "legacy" => {
            use codex_protocol::protocol::{EventMsg, HasLegacyEvent};
            let event: EventMsg = serde_json::from_str(input)?;
            json!([event.as_legacy_events(true), event.as_legacy_events(false)])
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
