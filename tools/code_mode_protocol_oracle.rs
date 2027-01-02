use std::collections::{BTreeMap, HashMap};
use std::time::Duration;

use codex_code_mode_protocol::grpc;
use codex_code_mode_protocol::{
    CodeModeNestedToolCall, CodeModeToolKind, DeferredToolDiscovery, ExecuteRequest,
    ExecuteToPendingOutcome, FunctionCallOutputContentItem, ImageDetailVisibility,
    RuntimeResponse, SchemaComposition, TerminateRequest, ToolCatalogFormat, ToolDefinition,
    ToolNamespaceDescription, WaitOutcome, WaitRequest, WaitToPendingOutcome,
    augment_tool_definition, build_exec_tool_description_and_definitions,
    build_wait_tool_description, description_with_instructions, enabled_tool_metadata,
    is_code_mode_nested_tool, normalize_code_mode_identifier, parse_exec_source,
    render_code_mode_sample, render_code_mode_signature, render_json_schema_to_typescript,
    split_tool_declaration,
};
use codex_protocol::openai_models::CodeModeToolMessages;
use prost::Message;
use serde::Deserialize;
use serde_json::{Value, json};

fn hex_encode(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(out, "{b:02x}");
    }
    out
}

fn parse_composition(s: &str) -> SchemaComposition {
    match s {
        "intersect_siblings" => SchemaComposition::IntersectSiblings,
        _ => SchemaComposition::Legacy,
    }
}

fn parse_catalog_format(s: &str) -> ToolCatalogFormat {
    match s {
        "structured" => ToolCatalogFormat::Structured,
        _ => ToolCatalogFormat::Legacy,
    }
}

fn parse_image_vis(s: &str) -> ImageDetailVisibility {
    match s {
        "hidden" => ImageDetailVisibility::Hidden,
        _ => ImageDetailVisibility::Visible,
    }
}

fn parse_discovery(s: &str) -> DeferredToolDiscovery {
    match s {
        "ranked_search" => DeferredToolDiscovery::RankedSearch,
        _ => DeferredToolDiscovery::Catalog,
    }
}

#[derive(Deserialize)]
struct ExecDescInput {
    enabled_tools: Vec<ToolDefinition>,
    #[serde(default)]
    deferred_tools: Vec<ToolDefinition>,
    #[serde(default)]
    namespace_descriptions: BTreeMap<String, NsDescIn>,
    default_exec_yield_time_ms: u64,
    code_mode_only: bool,
    image_detail_visibility: String,
    deferred_tool_discovery: String,
    incremental_exec_enabled: bool,
    catalog_format: String,
    composition: String,
    #[serde(default)]
    messages: Option<CodeModeToolMessages>,
}

#[derive(Deserialize)]
struct NsDescIn {
    name: String,
    description: String,
}

#[derive(Deserialize)]
struct ToolAndComp {
    tool: ToolDefinition,
    composition: String,
    #[serde(default)]
    input_schema_max_bytes: Option<usize>,
}

#[derive(Deserialize)]
struct SampleInput {
    description: String,
    tool_name: String,
    input_name: String,
    input_type: String,
    output_type: String,
}

#[derive(Deserialize)]
struct SplitInput {
    description: String,
    signature: Option<String>,
    instructions: String,
}

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "parse_exec_source" => {
            let input: String = serde_json::from_str(data)?;
            match parse_exec_source(&input) {
                Ok(parsed) => json!({
                    "ok": true,
                    "code": parsed.code,
                    "yield_time_ms": parsed.yield_time_ms,
                    "max_output_tokens": parsed.max_output_tokens,
                }),
                Err(_) => json!({ "ok": false }),
            }
        }
        "normalize_id" => {
            let input: String = serde_json::from_str(data)?;
            json!({
                "normalized": normalize_code_mode_identifier(&input),
                "is_nested": is_code_mode_nested_tool(&input),
            })
        }
        "render_schema" => {
            let schema: Value = serde_json::from_str(data)?;
            json!({ "ts": render_json_schema_to_typescript(&schema) })
        }
        "render_signature" => {
            let mut input: ToolAndComp = serde_json::from_str(data)?;
            input.tool.input_schema_max_bytes = input.input_schema_max_bytes;
            let comp = parse_composition(&input.composition);
            let sig = render_code_mode_signature(&input.tool, comp);
            let aug = augment_tool_definition(input.tool.clone(), comp);
            let meta = enabled_tool_metadata(&input.tool);
            json!({
                "signature": sig,
                "augmented_description": aug.description,
                "meta": serde_json::to_value(meta)?,
            })
        }
        "render_sample" => {
            let input: SampleInput = serde_json::from_str(data)?;
            json!({
                "sample": render_code_mode_sample(
                    &input.description,
                    &input.tool_name,
                    &input.input_name,
                    input.input_type,
                    input.output_type,
                )
            })
        }
        "split_decl" => {
            let input: SplitInput = serde_json::from_str(data)?;
            let (body, decl) = split_tool_declaration(&input.description, input.signature.as_deref());
            let merged = description_with_instructions(
                &input.description,
                input.signature.as_deref(),
                &input.instructions,
            );
            json!({ "body": body, "decl": decl, "merged": merged })
        }
        "build_exec_desc" => {
            let input: ExecDescInput = serde_json::from_str(data)?;
            let ns_map: BTreeMap<String, ToolNamespaceDescription> = input
                .namespace_descriptions
                .into_iter()
                .map(|(k, v)| {
                    (
                        k,
                        ToolNamespaceDescription {
                            name: v.name,
                            description: v.description,
                        },
                    )
                })
                .collect();
            let (desc, defs) = build_exec_tool_description_and_definitions(
                &input.enabled_tools,
                &input.deferred_tools,
                &ns_map,
                input.default_exec_yield_time_ms,
                input.code_mode_only,
                parse_image_vis(&input.image_detail_visibility),
                parse_discovery(&input.deferred_tool_discovery),
                input.incremental_exec_enabled,
                parse_catalog_format(&input.catalog_format),
                parse_composition(&input.composition),
                input.messages.as_ref(),
            );
            let entries: Vec<Value> = defs
                .entries
                .into_iter()
                .map(|e| json!({ "key": e.key, "description": e.description }))
                .collect();
            json!({
                "description": desc,
                "helper_signatures": defs.helper_signatures,
                "entries": entries,
            })
        }
        "wait_desc" => {
            json!({ "description": build_wait_tool_description() })
        }
        "rt_content_item" => match serde_json::from_str::<FunctionCallOutputContentItem>(data) {
            Ok(v) => json!({ "ok": true, "value": serde_json::to_value(&v)? }),
            Err(_) => json!({ "ok": false }),
        },
        "rt_execute_req" => match serde_json::from_str::<ExecuteRequest>(data) {
            Ok(v) => json!({ "ok": true, "value": serde_json::to_value(&v)? }),
            Err(_) => json!({ "ok": false }),
        },
        "rt_wait_req" => match serde_json::from_str::<WaitRequest>(data) {
            Ok(v) => json!({ "ok": true, "value": serde_json::to_value(&v)? }),
            Err(_) => json!({ "ok": false }),
        },
        "rt_terminate_req" => match serde_json::from_str::<TerminateRequest>(data) {
            Ok(v) => json!({ "ok": true, "value": serde_json::to_value(&v)? }),
            Err(_) => json!({ "ok": false }),
        },
        "rt_response" => match serde_json::from_str::<RuntimeResponse>(data) {
            Ok(v) => {
                let dur = v.code_mode_host_duration();
                let updated = v.clone().with_code_mode_host_duration(Duration::new(3, 42));
                json!({
                    "ok": true,
                    "value": serde_json::to_value(&v)?,
                    "has_duration": dur.is_some(),
                    "updated": serde_json::to_value(&updated)?,
                })
            }
            Err(_) => json!({ "ok": false }),
        },
        "rt_wait_outcome" => match serde_json::from_str::<WaitOutcome>(data) {
            Ok(v) => {
                let buffered = v.result_buffered_for().map(|d| json!({"secs": d.as_secs(), "nanos": d.subsec_nanos()}));
                let dur = v.code_mode_host_duration().map(|d| json!({"secs": d.as_secs(), "nanos": d.subsec_nanos()}));
                json!({
                    "ok": true,
                    "value": serde_json::to_value(&v)?,
                    "buffered": buffered,
                    "duration": dur,
                })
            }
            Err(_) => json!({ "ok": false }),
        },
        "rt_exec_pending" => match serde_json::from_str::<ExecuteToPendingOutcome>(data) {
            Ok(v) => json!({ "ok": true, "value": serde_json::to_value(&v)? }),
            Err(_) => json!({ "ok": false }),
        },
        "rt_wait_pending" => match serde_json::from_str::<WaitToPendingOutcome>(data) {
            Ok(v) => json!({ "ok": true, "value": serde_json::to_value(&v)? }),
            Err(_) => json!({ "ok": false }),
        },
        "rt_nested_call" => match serde_json::from_str::<CodeModeNestedToolCall>(data) {
            Ok(v) => json!({ "ok": true, "value": serde_json::to_value(&v)? }),
            Err(_) => json!({ "ok": false }),
        },
        "grpc_encode" => {
            let v: Value = serde_json::from_str(data)?;
            let kind = v["kind"].as_str().unwrap();
            let bytes = match kind {
                "metrics" => grpc::GetProcessMetricsResponse {
                    process_id: v["process_id"].as_u64().unwrap() as u32,
                    process_start_time_seconds: v["start"].as_f64().unwrap(),
                    cpu_seconds_total: v["cpu"].as_f64().unwrap(),
                    resident_memory_bytes: v["rss"].as_u64().unwrap(),
                }
                .encode_to_vec(),
                "open_session" => grpc::OpenSessionRequest {
                    cell_execution_limits: v["has_limits"].as_bool().unwrap().then(|| {
                        grpc::SessionCellExecutionLimits {
                            max_yield_time_ms: v["max_yield"].as_u64(),
                            max_heap_size_bytes: v["max_heap"].as_u64(),
                        }
                    }),
                    output_truncation: v["truncation"].as_i64().map(|x| x as i32),
                    max_pending_delegate_calls: v["max_pending"].as_u64().map(|x| x as u32),
                    heartbeat_interval_s: v["hb"].as_u64().unwrap() as u32,
                }
                .encode_to_vec(),
                "session_opened" => grpc::SessionEvent {
                    event: Some(grpc::session_event::Event::Opened(grpc::SessionOpened {
                        session_id: v["sid"].as_str().unwrap().to_string(),
                        output_truncation: v["truncation"].as_i64().map(|x| x as i32),
                        supports_catalog_revision: v["cat_rev"].as_bool().unwrap(),
                        supports_tool_catalog_signature: v["sig"].as_bool().unwrap(),
                        supports_namespace_instructions: v["ns_inst"].as_bool().unwrap(),
                    })),
                }
                .encode_to_vec(),
                "wait_response" => grpc::WaitResponse {
                    state: Some(grpc::wait_response::State::LiveCell(grpc::ExecutionOutcome {
                        cell_id: v["cell_id"].as_str().unwrap().to_string(),
                        content_items: vec![
                            grpc::ContentItem {
                                item: Some(grpc::content_item::Item::Text(grpc::TextContent {
                                    text: v["text"].as_str().unwrap().to_string(),
                                })),
                            },
                            grpc::ContentItem {
                                item: Some(grpc::content_item::Item::Image(grpc::ImageContent {
                                    image_url: v["image_url"].as_str().unwrap().to_string(),
                                    detail: v["detail"].as_i64().map(|x| x as i32),
                                })),
                            },
                        ],
                        code_mode_host_duration_ns: v["dur_ns"].as_u64().unwrap(),
                        outcome: Some(grpc::execution_outcome::Outcome::Completed(
                            grpc::ExecutionCompleted {
                                error_text: v["error_text"].as_str().map(str::to_string),
                            },
                        )),
                    })),
                }
                .encode_to_vec(),
                "execute_req" => {
                    let mut ns = HashMap::new();
                    if let Some(obj) = v["ns"].as_object() {
                        for (k, val) in obj {
                            ns.insert(k.clone(), val.as_str().unwrap().to_string());
                        }
                    }
                    let req = grpc::ExecuteRequest {
                        session_id: v["sid"].as_str().unwrap().to_string(),
                        execution_id: v["eid"].as_str().unwrap().to_string(),
                        tool_call_id: v["tcid"].as_str().unwrap().to_string(),
                        source: v["src"].as_str().unwrap().to_string(),
                        enabled_tools: vec![grpc::ToolDefinition {
                            name: v["tname"].as_str().unwrap().to_string(),
                            tool_name: Some(grpc::ToolName {
                                name: v["tname"].as_str().unwrap().to_string(),
                                namespace: v["tns"].as_str().map(str::to_string),
                            }),
                            description: v["tdesc"].as_str().unwrap().to_string(),
                            kind: v["tkind"].as_i64().unwrap() as i32,
                            input_schema_json: v["in_json"].as_str().map(|s| s.as_bytes().to_vec()),
                            output_schema_json: None,
                            signature: v["tsig"].as_str().map(str::to_string),
                        }],
                        yield_time_ms: v["yield_ms"].as_u64(),
                        max_output_tokens: v["max_tok"].as_u64(),
                        catalog_revision: v["cat_rev"].as_u64(),
                        namespace_instructions: ns,
                    };
                    req.encode_to_vec()
                }
                "yield_obs" => grpc::YieldObservationRequest {
                    session_id: v["sid"].as_str().unwrap().to_string(),
                    observation: if let Some(e) = v["eid"].as_str() {
                        Some(grpc::yield_observation_request::Observation::ExecutionId(e.to_string()))
                    } else {
                        v["wid"].as_str().map(|w| grpc::yield_observation_request::Observation::WaitId(w.to_string()))
                    },
                }
                .encode_to_vec(),
                other => panic!("unknown grpc kind: {other}"),
            };
            json!({ "hex": hex_encode(&bytes) })
        }
        _ => panic!("unknown op: {op}"),
    })
}

fn main() {
    let _ = CodeModeToolKind::Function;
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
