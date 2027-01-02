use std::io::{self, BufRead, Write};
use std::path::Path;

use codex_context_fragments::ContextualUserFragment;
use codex_execpolicy_rules::{Decision, Policy};
use codex_guardian_context::TranscriptFormat;
use codex_prompts::{
    ApprovalPromptContext, BACKEND_PROMPT, END_INSTRUCTIONS, EXTRA_POLICY_PLACEHOLDER,
    GuardianClassifierInstructions, GuardianPolicyInstructions, MultiAgentRoleInstructions,
    PermissionsInstructions, REVIEW_PROMPT, ResolvedModelMessages, ResolvedMultiAgentMessages,
    START_INSTRUCTIONS, SUMMARIZATION_PROMPT, SUMMARY_PREFIX, TENANT_POLICY_CONFIG_PLACEHOLDER,
    prepare_realtime_backend_prompt, render_guardian_rejection, render_model_instructions,
    render_review_exit_interrupted, render_review_exit_success, resolve_review_request,
    review_prompt, user_facing_hint, without_update_plan_instructions,
};
use codex_protocol::config_types::ApprovalsReviewer;
use codex_protocol::models::{ContentItem, PermissionProfile};
use codex_protocol::openai_models::{ModelInfo, ModelMessages};
use codex_protocol::permissions::{
    FileSystemAccessMode, FileSystemPath, FileSystemSandboxEntry, FileSystemSandboxPolicy,
    FileSystemSandboxPolicyContext, FileSystemSpecialPath, NetworkSandboxPolicy,
};
use codex_protocol::protocol::{
    AskForApproval, GranularApprovalConfig, MultiAgentVersion, ReviewRequest,
};
use codex_utils_absolute_path::AbsolutePathBuf;
use codex_utils_path_uri::PathUri;
use serde_json::{Value, json};

fn opt_str(v: &Value, k: &str) -> Option<String> {
    v.get(k).and_then(|x| x.as_str()).map(|s| s.to_string())
}

fn bool_field(v: &Value, k: &str) -> bool {
    v.get(k).and_then(|x| x.as_bool()).unwrap_or(false)
}

fn fragment_to_json<F: ContextualUserFragment>(f: &F) -> Value {
    let body = match f.body() {
        ContentItem::InputText { text } => text,
        other => format!("{other:?}"),
    };
    let (open, close) = f.markers();
    let rendered = match f.render() {
        ContentItem::InputText { text } => text,
        other => format!("{other:?}"),
    };
    json!({
        "role": f.role(),
        "kind": f.content_kind().0,
        "markers": [open, close],
        "body": body,
        "rendered": rendered,
    })
}

fn parse_transcript_format(s: &str) -> TranscriptFormat {
    match s {
        "json" => TranscriptFormat::Json,
        _ => TranscriptFormat::Line,
    }
}

fn parse_ma_version(s: &str) -> MultiAgentVersion {
    match s {
        "disabled" => MultiAgentVersion::Disabled,
        "v1" => MultiAgentVersion::V1,
        "v3" => MultiAgentVersion::V3,
        _ => MultiAgentVersion::V2,
    }
}

fn parse_reviewer(s: &str) -> ApprovalsReviewer {
    match s {
        "auto_review" => ApprovalsReviewer::AutoReview,
        _ => ApprovalsReviewer::User,
    }
}

fn parse_approval(v: &Value) -> AskForApproval {
    if let Some(s) = v.as_str() {
        return match s {
            "never" => AskForApproval::Never,
            "untrusted" => AskForApproval::UnlessTrusted,
            _ => AskForApproval::OnRequest,
        };
    }
    let g = v.get("granular").unwrap();
    AskForApproval::Granular(GranularApprovalConfig {
        sandbox_approval: bool_field(g, "sandbox_approval"),
        rules: bool_field(g, "rules"),
        skill_approval: bool_field(g, "skill_approval"),
        request_permissions: bool_field(g, "request_permissions"),
        mcp_elicitations: bool_field(g, "mcp_elicitations"),
    })
}

fn dispatch(op: &str, data: &Value) -> Value {
    match op {
        "constants" => json!({
            "summarization_prompt": SUMMARIZATION_PROMPT,
            "summary_prefix": SUMMARY_PREFIX,
            "backend_prompt": BACKEND_PROMPT,
            "end_instructions": END_INSTRUCTIONS,
            "start_instructions": START_INSTRUCTIONS,
            "review_prompt": REVIEW_PROMPT,
            "tenant_placeholder": TENANT_POLICY_CONFIG_PLACEHOLDER,
            "extra_placeholder": EXTRA_POLICY_PLACEHOLDER,
        }),
        "review_exit" => {
            let results = data.as_str().unwrap();
            json!({
                "success": render_review_exit_success(results),
                "interrupted": render_review_exit_interrupted(),
            })
        }
        "review_request" => {
            let req: ReviewRequest = serde_json::from_value(data.get("request").unwrap().clone()).unwrap();
            let cwd = AbsolutePathBuf::from_absolute_path(data.get("cwd").unwrap().as_str().unwrap()).unwrap();
            let hint = user_facing_hint(&req.target);
            let prompt_res = match review_prompt(&req.target, &cwd) {
                Ok(p) => json!({ "ok": p }),
                Err(_) => json!({ "err": true }),
            };
            let resolved_res = match resolve_review_request(req, &cwd) {
                Ok(r) => json!({
                    "ok": {
                        "prompt": r.prompt,
                        "hint": r.user_facing_hint,
                    }
                }),
                Err(_) => json!({ "err": true }),
            };
            json!({
                "hint": hint,
                "prompt": prompt_res,
                "resolved": resolved_res,
            })
        }
        "without_update_plan" => {
            json!(without_update_plan_instructions(data.as_str().unwrap()))
        }
        "realtime" => {
            let prompt: Option<Option<String>> = match data.get("prompt") {
                None => None,
                Some(Value::Null) => Some(None),
                Some(Value::String(s)) => Some(Some(s.clone())),
                _ => None,
            };
            let config_prompt = opt_str(data, "config_prompt");
            json!(prepare_realtime_backend_prompt(prompt, config_prompt))
        }
        "guardian_policy" => {
            let fmt = parse_transcript_format(data.get("format").unwrap().as_str().unwrap());
            let g = GuardianPolicyInstructions::new(
                fmt,
                data.get("tenant").unwrap().as_str().unwrap(),
                data.get("extra").unwrap().as_str().unwrap(),
                data.get("template").unwrap().as_str().unwrap(),
                data.get("contract").unwrap().as_str().unwrap(),
            );
            fragment_to_json(&g)
        }
        "guardian_classifier" => {
            let fmt = parse_transcript_format(data.get("format").unwrap().as_str().unwrap());
            let max_tokens = data.get("max_tokens").and_then(|v| v.as_u64()).map(|n| n as usize);
            let g = GuardianClassifierInstructions::new(
                fmt,
                data.get("instructions").unwrap().as_str().unwrap(),
                data.get("policy").unwrap().as_str().unwrap(),
                data.get("contract").unwrap().as_str().unwrap(),
                max_tokens,
            );
            fragment_to_json(&g)
        }
        "guardian_rejection" => {
            json!(render_guardian_rejection(
                data.get("rationale").unwrap().as_str().unwrap(),
                data.get("instructions").unwrap().as_str().unwrap(),
            ))
        }
        "multi_agent" => {
            let kind = data.get("kind").unwrap().as_str().unwrap();
            let inst = match kind {
                "configured" => MultiAgentRoleInstructions::Configured(
                    data.get("text").unwrap().as_str().unwrap().to_string(),
                ),
                "concurrency_only" => MultiAgentRoleInstructions::concurrency_only(
                    data.get("max_concurrency").unwrap().as_u64().unwrap() as usize,
                    bool_field(data, "config_tools_enabled"),
                ),
                _ => MultiAgentRoleInstructions::Composed {
                    version: parse_ma_version(data.get("version").unwrap().as_str().unwrap()),
                    base: data.get("base").unwrap().as_str().unwrap().to_string(),
                    omit_update_plan_instructions: bool_field(data, "omit_update_plan_instructions"),
                    max_concurrency: data.get("max_concurrency").unwrap().as_u64().unwrap() as usize,
                    config_tools_enabled: bool_field(data, "config_tools_enabled"),
                    tools_in_code_mode: bool_field(data, "tools_in_code_mode"),
                    wait_agent_enabled: bool_field(data, "wait_agent_enabled"),
                    expose_model_overrides: bool_field(data, "expose_model_overrides"),
                },
            };
            fragment_to_json(&inst)
        }
        "model_messages" => {
            let mm_opt: Option<ModelMessages> = match data.get("messages") {
                None | Some(Value::Null) => None,
                Some(v) => Some(serde_json::from_value(v.clone()).unwrap()),
            };
            let mut model_info: ModelInfo = serde_json::from_value(json!({
                "slug": "test-model",
                "display_name": "Test Model",
                "description": null,
                "supported_reasoning_levels": [],
                "shell_type": "default",
                "visibility": "list",
                "supported_in_api": true,
                "priority": 0,
                "effective_context_window_percent": 95,
                "supports_reasoning_summaries": false,
                "default_reasoning_summary": "none",
                "support_verbosity": false,
                "default_verbosity": null,
                "apply_patch_tool_type": null,
                "availability_nux": null,
                "upgrade": null,
                "experimental_supported_tools": [],
                "truncation_policy": { "mode": "bytes", "limit": 10000 }
            }))
            .unwrap();
            model_info.model_messages = mm_opt;
            if let Some(v) = opt_str(data, "model_ma_version") {
                model_info.multi_agent_version = Some(parse_ma_version(&v));
            }
            if let Some(b) = data.get("model_ma_code_mode").and_then(|x| x.as_bool()) {
                model_info.multi_agent_tools_in_code_mode = Some(b);
            }
            let rm = ResolvedModelMessages::from_model(&model_info);
            let apps = rm.apps_usage_instructions(
                data.get("mcp_server_name").and_then(|v| v.as_str()).unwrap_or("codex_apps"),
            );
            let collab = rm.collaboration_modes();
            let ma = rm.multi_agent();
            let role_ver = parse_ma_version(
                data.get("role_version").and_then(|v| v.as_str()).unwrap_or("v2"),
            );
            let ma_roles = ResolvedMultiAgentMessages::for_roles(role_ver, Some(&model_info));
            let ar = rm.auto_review();
            let inc = rm.incremental_tools();
            let gp = rm.generic_plugin();
            let sp = rm.selected_plugin();
            let rp = rm.plugin_recommendations();
            let budget_res = match rm.validate_description_prefix_budget() {
                Ok(()) => json!({ "ok": true }),
                Err(e) => json!({ "err": e }),
            };
            let framing = rm.async_compaction_framing().map(|(a, b)| json!([a, b]));
            let ctx_user = ApprovalPromptContext::new(ApprovalsReviewer::User, rm);
            json!({
                "rendered_instructions": render_model_instructions(&model_info),
                "instructions_template": rm.instructions_template(),
                "apps": { "usage": apps.usage_instructions, "override": apps.catalog_override },
                "collab": {
                    "initial": collab.initial,
                    "default": collab.default.text(),
                    "default_ov": collab.default.catalog_override(),
                    "plan": collab.plan.text(),
                    "plan_ov": collab.plan.catalog_override(),
                },
                "ma": {
                    "root": ma.root.text(),
                    "subagent": ma.subagent.text(),
                    "explicit": ma.explicit.text(),
                    "proactive": ma.proactive.text(),
                    "hint": ma.hint,
                },
                "ma_roles": {
                    "root": ma_roles.root.text(),
                    "subagent": ma_roles.subagent.text(),
                    "tools_in_code_mode": ma_roles.tools_in_code_mode,
                },
                "auto_review": {
                    "deny_bps": ar.deny_threshold_basis_points,
                    "policy": ar.policy,
                    "policy_template": ar.policy_template,
                    "node_repl_policy": ar.node_repl_policy,
                    "rejection": ar.rejection_instructions,
                    "timeout": ar.timeout_instructions,
                },
                "classifier_instructions": rm.guardian_classifier_instructions(),
                "token_budget_reminder": rm.token_budget_reminder_template(),
                "req_user_input_desc": rm.request_user_input_async_description(),
                "req_user_input_params": rm.request_user_input_async_parameters_override(),
                "spawn_agent_desc": rm.multi_agent_tool_description_override("spawn_agent"),
                "spawn_agent_params": rm.multi_agent_tool_parameters_override("spawn_agent"),
                "budget": budget_res,
                "inc": {
                    "tool_update_hint": inc.tool_update_hint.as_str(),
                    "removed_tools_header": inc.removed_tools_header.as_str(),
                    "removed_namespaces_header": inc.removed_namespaces_header.as_str(),
                    "added_direct": inc.added_direct_tool_namespaces_header.as_str(),
                    "removed_direct": inc.removed_direct_tool_namespaces_header.as_str(),
                    "deferred_exec": inc.deferred_tools_exec_header.as_str(),
                    "deferred_search": inc.deferred_tools_search_header.as_str(),
                    "ns_prefix": inc.namespace_instructions_prefix.as_str(),
                    "ns_cleared": inc.namespace_instructions_cleared.as_str(),
                    "exec_hint": inc.exec_tools_update_hint.as_str(),
                    "exec_removed": inc.exec_tools_removed_definitions_header.as_str(),
                },
                "cm_wait_desc": rm.code_mode_wait_description_override(),
                "cm_wait_params": rm.code_mode_wait_parameters_override(),
                "iui": rm.intelligent_ui_instructions().map(|s| s.as_str()),
                "persistent": rm.persistent_instructions(),
                "framing": framing,
                "content_filter": rm.content_filter_guidance(),
                "generic_plugin": {
                    "intro": gp.intro,
                    "usage": gp.usage_instructions,
                    "override": gp.catalog_override,
                },
                "selected_plugin": {
                    "intro": sp.intro,
                    "search_tools": sp.search_tools,
                    "skill_namespace": sp.skill_namespace,
                    "apps": sp.apps,
                    "mcp_servers": sp.mcp_servers,
                    "closing": sp.closing,
                    "omitted": sp.omitted,
                },
                "rec_plugin": rp.intro,
                "saved_prefix_heading": ctx_user.approved_command_prefix_saved_heading(),
            })
        }
        "permissions" => {
            let pspec = data.get("profile").unwrap();
            let pkind = pspec.get("kind").unwrap().as_str().unwrap();
            let net = match pspec.get("network").and_then(|v| v.as_str()).unwrap_or("restricted") {
                "enabled" => NetworkSandboxPolicy::Enabled,
                _ => NetworkSandboxPolicy::Restricted,
            };
            let profile = if pkind == "unrestricted" {
                PermissionProfile::from_runtime_permissions(
                    &FileSystemSandboxPolicy::unrestricted(),
                    net,
                )
            } else {
                let mut entries = vec![FileSystemSandboxEntry::new(
                    FileSystemPath::Special {
                        value: FileSystemSpecialPath::Root,
                    },
                    FileSystemAccessMode::Read,
                )];
                if let Some(arr) = pspec.get("write_paths").and_then(|v| v.as_array()) {
                    for s in arr {
                        entries.push(FileSystemSandboxEntry::new(
                            FileSystemPath::Path {
                                path: PathUri::parse(s.as_str().unwrap()).unwrap(),
                            },
                            FileSystemAccessMode::Write,
                        ));
                    }
                }
                if let Some(arr) = pspec.get("deny_paths").and_then(|v| v.as_array()) {
                    for s in arr {
                        entries.push(FileSystemSandboxEntry::new(
                            FileSystemPath::Path {
                                path: PathUri::parse(s.as_str().unwrap()).unwrap(),
                            },
                            FileSystemAccessMode::Deny,
                        ));
                    }
                }
                if let Some(arr) = pspec.get("deny_globs").and_then(|v| v.as_array()) {
                    for s in arr {
                        entries.push(FileSystemSandboxEntry::new(
                            FileSystemPath::GlobPattern {
                                pattern: s.as_str().unwrap().to_string(),
                            },
                            FileSystemAccessMode::Deny,
                        ));
                    }
                }
                PermissionProfile::from_runtime_permissions(
                    &FileSystemSandboxPolicy::restricted(entries),
                    net,
                )
            };
            let approval = parse_approval(data.get("approval").unwrap());
            let reviewer = parse_reviewer(data.get("reviewer").unwrap().as_str().unwrap());
            let mm_opt: Option<ModelMessages> = match data.get("messages") {
                None | Some(Value::Null) => None,
                Some(v) => Some(serde_json::from_value(v.clone()).unwrap()),
            };
            let mut model_info: ModelInfo = serde_json::from_value(json!({
                "slug": "test-model",
                "display_name": "Test Model",
                "description": null,
                "supported_reasoning_levels": [],
                "shell_type": "default",
                "visibility": "list",
                "supported_in_api": true,
                "priority": 0,
                "effective_context_window_percent": 95,
                "supports_reasoning_summaries": false,
                "default_reasoning_summary": "none",
                "support_verbosity": false,
                "default_verbosity": null,
                "apply_patch_tool_type": null,
                "availability_nux": null,
                "upgrade": null,
                "experimental_supported_tools": [],
                "truncation_policy": { "mode": "bytes", "limit": 10000 }
            }))
            .unwrap();
            model_info.model_messages = mm_opt;
            let rm = ResolvedModelMessages::from_model(&model_info);
            let ctx = ApprovalPromptContext::new(reviewer, rm);

            let mut policy = Policy::empty();
            if let Some(arr) = data.get("prefixes").and_then(|v| v.as_array()) {
                for row in arr {
                    let tokens: Vec<String> = row
                        .as_array()
                        .unwrap()
                        .iter()
                        .map(|s| s.as_str().unwrap().to_string())
                        .collect();
                    policy.add_prefix_rule(&tokens, Decision::Allow).unwrap();
                }
            }
            let cwd = data.get("cwd").unwrap().as_str().unwrap();
            let exec_perm = bool_field(data, "exec_perm");
            let req_perm = bool_field(data, "req_perm");

            let (inst, without) = if let Some(ctx_val) = data.get("path_ctx").filter(|v| !v.is_null()) {
                let cwd_uri = PathUri::parse(ctx_val.get("cwd").unwrap().as_str().unwrap()).unwrap();
                let ws_roots: Vec<PathUri> = ctx_val
                    .get("workspace_roots")
                    .unwrap()
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|s| PathUri::parse(s.as_str().unwrap()).unwrap())
                    .collect();
                let path_ctx = FileSystemSandboxPolicyContext {
                    cwd: &cwd_uri,
                    workspace_roots: &ws_roots,
                    user_home_dir: None,
                    temporary_directories: None,
                };
                PermissionsInstructions::with_and_without_approved_prefixes(
                    &profile,
                    approval,
                    ctx,
                    &policy,
                    Path::new(cwd),
                    Some(&path_ctx),
                    exec_perm,
                    req_perm,
                )
            } else {
                PermissionsInstructions::with_and_without_approved_prefixes(
                    &profile,
                    approval,
                    ctx,
                    &policy,
                    Path::new(cwd),
                    None,
                    exec_perm,
                    req_perm,
                )
            };

            json!({
                "is_empty": inst.is_empty(),
                "inst": fragment_to_json(&inst),
                "without": without.as_ref().map(fragment_to_json),
            })
        }
        other => panic!("unknown op: {other}"),
    }
}

fn main() {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let (op, rest) = line.split_once(' ').unwrap();
        let data: Value = serde_json::from_str(rest).unwrap();
        let res = dispatch(op, &data);
        serde_json::to_writer(&mut out, &res).unwrap();
        out.write_all(b"\n").unwrap();
    }
    out.flush().unwrap();
}
