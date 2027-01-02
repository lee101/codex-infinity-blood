use codex_code_mode_runtime::{
    CellId, CodeModeNestedToolCall, CodeModeOutputTruncation, CodeModeSessionDelegate,
    CodeModeSessionOptions, CodeModeToolKind, CodeModeToolResult, ExecuteRequest,
    FunctionCallOutputContentItem, ImageDetail, InProcessCodeModeSession, NotificationFuture,
    RuntimeResponse, ToolDefinition, ToolInvocationFuture, ToolPreload, V8JitMode, WaitOutcome,
    WaitRequest, initialize_v8, run_ui_sandbox,
};
use codex_protocol::models::ToolName;
use serde_json::{Value, json};
use std::collections::HashMap;
use std::io::{self, BufRead, Write};
use std::sync::{Arc, Mutex};
use tokio_util::sync::CancellationToken;

struct ScriptedDelegate {
    notifications: Arc<Mutex<Vec<String>>>,
}

impl ScriptedDelegate {
    fn new() -> (Self, Arc<Mutex<Vec<String>>>) {
        let notifications = Arc::new(Mutex::new(Vec::new()));
        (
            Self {
                notifications: Arc::clone(&notifications),
            },
            notifications,
        )
    }
}

impl CodeModeSessionDelegate for ScriptedDelegate {
    fn invoke_tool<'a>(
        &'a self,
        invocation: CodeModeNestedToolCall,
        _cancellation_token: CancellationToken,
    ) -> ToolInvocationFuture<'a> {
        Box::pin(async move {
            let name = invocation.tool_name.name.as_str();
            match name {
                "echo" => Ok(CodeModeToolResult::Json(json!({
                    "tool": name,
                    "input": invocation.input.unwrap_or(Value::Null),
                }))),
                "free_echo" => Ok(CodeModeToolResult::Json(json!({
                    "kind": "freeform",
                    "input": invocation.input.unwrap_or(Value::Null),
                }))),
                "mcp_echo" => Ok(CodeModeToolResult::McpCallToolResult(json!({
                    "structuredContent": {"n": 42},
                    "content": [{"type": "text", "text": "{\"n\":42}"}],
                    "isError": false
                }))),
                "mcp_mismatch" => Ok(CodeModeToolResult::McpCallToolResult(json!({
                    "structuredContent": {"n": 42},
                    "content": [{"type": "text", "text": "{\"n\":99}"}],
                    "isError": false
                }))),
                "mcp_error" => Ok(CodeModeToolResult::McpCallToolResult(json!({
                    "structuredContent": {"n": 42},
                    "content": [{"type": "text", "text": "{\"n\":42}"}],
                    "isError": true
                }))),
                "fail_tool" => Err("nested tool failed".to_string()),
                other => Ok(CodeModeToolResult::Json(json!({
                    "tool": other,
                    "input": invocation.input.unwrap_or(Value::Null),
                }))),
            }
        })
    }

    fn notify<'a>(
        &'a self,
        _call_id: String,
        _cell_id: CellId,
        text: String,
        _cancellation_token: CancellationToken,
    ) -> NotificationFuture<'a> {
        let notifications = Arc::clone(&self.notifications);
        Box::pin(async move {
            notifications.lock().unwrap().push(text);
            Ok(())
        })
    }

    fn cell_closed(&self, _cell_id: &CellId) {}
}

fn detail_str(d: Option<ImageDetail>) -> Value {
    match d {
        Some(ImageDetail::Auto) => Value::String("auto".into()),
        Some(ImageDetail::Low) => Value::String("low".into()),
        Some(ImageDetail::High) => Value::String("high".into()),
        Some(ImageDetail::Original) => Value::String("original".into()),
        None => Value::Null,
    }
}

fn item_json(item: &FunctionCallOutputContentItem) -> Value {
    match item {
        FunctionCallOutputContentItem::InputText { text } => {
            json!({"type": "input_text", "text": text})
        }
        FunctionCallOutputContentItem::InputImage { image_url, detail } => {
            json!({"type": "input_image", "image_url": image_url, "detail": detail_str(*detail)})
        }
        FunctionCallOutputContentItem::InputAudio { audio_url } => {
            json!({"type": "input_audio", "audio_url": audio_url})
        }
    }
}

fn response_json(resp: &RuntimeResponse) -> Value {
    match resp {
        RuntimeResponse::Yielded { content_items, .. } => json!({
            "kind": "yielded",
            "content_items": content_items.iter().map(item_json).collect::<Vec<_>>(),
        }),
        RuntimeResponse::Result {
            content_items,
            error_text,
            ..
        } => json!({
            "kind": "result",
            "content_items": content_items.iter().map(item_json).collect::<Vec<_>>(),
            "error_text": error_text,
        }),
    }
}

fn parse_tool_defs(v: &Value) -> Vec<ToolDefinition> {
    let Some(arr) = v.as_array() else {
        return Vec::new();
    };
    arr.iter()
        .map(|t| {
            let name = t["name"].as_str().unwrap_or("").to_string();
            let tool_name_str = t["tool_name"].as_str().unwrap_or(&name).to_string();
            let ns = t["namespace"].as_str().map(str::to_string);
            let description = t["description"].as_str().unwrap_or("").to_string();
            let kind = match t["kind"].as_str().unwrap_or("function") {
                "freeform" => CodeModeToolKind::Freeform,
                _ => CodeModeToolKind::Function,
            };
            ToolDefinition {
                name,
                tool_name: ToolName {
                    name: tool_name_str,
                    namespace: ns,
                },
                description,
                signature: t["signature"].as_str().map(str::to_string),
                kind,
            }
        })
        .collect()
}

fn parse_ns_instructions(v: &Value) -> HashMap<String, String> {
    let mut map = HashMap::new();
    if let Some(obj) = v.as_object() {
        for (k, val) in obj {
            if let Some(s) = val.as_str() {
                map.insert(k.clone(), s.to_string());
            }
        }
    }
    map
}

static TEST_PRELOADS: &[ToolPreload] = &[ToolPreload {
    tool: "helper_tool",
    tool_name: "helper_tool",
    tool_namespace: None,
    source: "globalThis.PRELOADED = 'yes';",
}];

async fn run_op(op: &str, data: &Value) -> Value {
    match op {
        "v8_init" => {
            let first = initialize_v8(V8JitMode::Enabled);
            let second = initialize_v8(V8JitMode::Enabled);
            let conflict = initialize_v8(V8JitMode::Disabled);
            json!({
                "first_ok": first.is_ok(),
                "second_ok": second.is_ok(),
                "conflict": conflict.err(),
            })
        }
        "session_script" => {
            let trunc = match data["output_truncation"].as_str().unwrap_or("client") {
                "server" => CodeModeOutputTruncation::Server,
                _ => CodeModeOutputTruncation::Client,
            };
            let preloads: &'static [ToolPreload] = if data["with_preload"].as_bool().unwrap_or(false)
            {
                TEST_PRELOADS
            } else {
                &[]
            };
            let opts = CodeModeSessionOptions {
                output_truncation: trunc,
                ..CodeModeSessionOptions::default()
            };
            let session = InProcessCodeModeSession::with_options_and_tool_preloads(
                opts,
                None,
                preloads,
            );
            let (delegate, notifications) = ScriptedDelegate::new();
            let delegate: Arc<dyn CodeModeSessionDelegate> = Arc::new(delegate);
            let mut results = Vec::new();
            let mut last_cell_id: Option<CellId> = None;

            if let Some(steps) = data["steps"].as_array() {
                for (idx, step) in steps.iter().enumerate() {
                    let action = step["action"].as_str().unwrap_or("execute");
                    match action {
                        "execute" => {
                            let req = ExecuteRequest {
                                tool_call_id: format!("call_{idx}"),
                                enabled_tools: parse_tool_defs(&step["enabled_tools"]),
                                namespace_instructions: parse_ns_instructions(
                                    &step["namespace_instructions"],
                                ),
                                source: step["source"].as_str().unwrap_or("").to_string(),
                                yield_time_ms: step["yield_time_ms"].as_u64(),
                                max_output_tokens: step["max_output_tokens"]
                                    .as_u64()
                                    .map(|n| n as usize),
                            };
                            let rev = step["catalog_revision"].as_u64();
                            match session
                                .execute_with_catalog(req, rev, Arc::clone(&delegate), None)
                                .await
                            {
                                Ok(started) => {
                                    last_cell_id = Some(started.cell_id.clone());
                                    match started.initial_response().await {
                                        Ok(resp) => results.push(json!({
                                            "ok": true,
                                            "response": response_json(&resp),
                                        })),
                                        Err(e) => results.push(json!({"ok": false, "error": e})),
                                    }
                                }
                                Err(e) => results.push(json!({"ok": false, "error": e})),
                            }
                        }
                        "wait" => {
                            let cid = step["cell_id"]
                                .as_str()
                                .map(CellId::from)
                                .or_else(|| last_cell_id.clone())
                                .unwrap_or_else(|| CellId::from("missing"));
                            let wreq = WaitRequest {
                                cell_id: cid,
                                yield_time_ms: step["yield_time_ms"].as_u64().unwrap_or(1000),
                                max_output_tokens: step["max_output_tokens"]
                                    .as_u64()
                                    .map(|n| n as usize),
                            };
                            match session.wait(wreq, None).await {
                                Ok(WaitOutcome::LiveCell(resp)) => results.push(json!({
                                    "ok": true,
                                    "outcome": "live",
                                    "response": response_json(&resp),
                                })),
                                Ok(WaitOutcome::MissingCell(resp)) => results.push(json!({
                                    "ok": true,
                                    "outcome": "missing",
                                    "response": response_json(&resp),
                                })),
                                Err(e) => results.push(json!({"ok": false, "error": e})),
                            }
                        }
                        "shutdown" => match session.shutdown().await {
                            Ok(()) => results.push(json!({"ok": true, "shutdown": true})),
                            Err(e) => results.push(json!({"ok": false, "error": e})),
                        },
                        _ => results.push(json!({"ok": false, "error": "unknown action"})),
                    }
                }
            }
            let _ = session.shutdown().await;
            let notes = notifications.lock().unwrap().clone();
            json!({
                "results": results,
                "notifications": notes,
            })
        }
        _ => json!({"error": format!("unknown op {op}")}),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.get(1).map(String::as_str) == Some("--ui-sandbox") {
        let rt = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let _ = rt.block_on(run_ui_sandbox());
        return;
    }

    let rt = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .unwrap();
    let stdin = io::stdin();
    let mut stdout = io::stdout().lock();
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        if line.trim().is_empty() {
            continue;
        }
        let (op, rest) = match line.split_once(' ') {
            Some((a, b)) => (a, b),
            None => (line.as_str(), "null"),
        };
        let data: Value = serde_json::from_str(rest).unwrap_or(Value::Null);
        let out = rt.block_on(run_op(op, &data));
        writeln!(stdout, "{}", serde_json::to_string(&out).unwrap()).unwrap();
    }
    stdout.flush().unwrap();
}
