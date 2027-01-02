use codex_http_client::HttpClientFactory;
use codex_http_client::OutboundProxyPolicy;
use codex_otel::auth_storage::AuthStorageOriginator;
use codex_otel::auth_storage::secure_error_kind;
use codex_otel::*;
use codex_protocol::SessionId;
use codex_protocol::ThreadId;
use codex_protocol::ToolName;
use codex_protocol::auth::AuthMode;
use codex_protocol::protocol::AgentStatus;
use codex_protocol::protocol::CodexErrorInfo;
use codex_protocol::protocol::SessionSource;
use codex_protocol::protocol::TurnAbortReason;
use codex_protocol::protocol::W3cTraceContext;
use opentelemetry::trace::TraceContextExt;
use opentelemetry_sdk::metrics::InMemoryMetricExporter;
use serde_json::Value;
use serde_json::json;
use std::collections::BTreeMap;
use std::collections::HashMap;
use std::time::Duration;

fn reject() -> serde_json::Error {
    serde_json::Error::io(std::io::Error::new(
        std::io::ErrorKind::InvalidData,
        "rejected",
    ))
}

fn parse_auth_mode(s: &str) -> std::result::Result<AuthMode, serde_json::Error> {
    Ok(match s {
        "api_key" => AuthMode::ApiKey,
        "chatgpt" => AuthMode::Chatgpt,
        "chatgpt_auth_tokens" => AuthMode::ChatgptAuthTokens,
        "headers" => AuthMode::Headers,
        "agent_identity" => AuthMode::AgentIdentity,
        "personal_access_token" => AuthMode::PersonalAccessToken,
        "bedrock_api_key" => AuthMode::BedrockApiKey,
        "bedrock_access_keys" => AuthMode::BedrockAccessKeys,
        _ => return Err(reject()),
    })
}

fn parse_io_kind(s: &str) -> std::io::ErrorKind {
    match s {
        "permission_denied" => std::io::ErrorKind::PermissionDenied,
        "not_connected" => std::io::ErrorKind::NotConnected,
        "would_block" => std::io::ErrorKind::WouldBlock,
        "unsupported" => std::io::ErrorKind::Unsupported,
        "timed_out" => std::io::ErrorKind::TimedOut,
        _ => std::io::ErrorKind::Other,
    }
}

fn summary_json(s: RuntimeMetricsSummary) -> Value {
    json!({
        "tool_calls": [s.tool_calls.count, s.tool_calls.duration_ms],
        "api_calls": [s.api_calls.count, s.api_calls.duration_ms],
        "streaming_events": [s.streaming_events.count, s.streaming_events.duration_ms],
        "websocket_calls": [s.websocket_calls.count, s.websocket_calls.duration_ms],
        "websocket_events": [s.websocket_events.count, s.websocket_events.duration_ms],
        "overhead_ms": s.responses_api_overhead_ms,
        "inference_ms": s.responses_api_inference_time_ms,
        "iapi_ttft_ms": s.responses_api_engine_iapi_ttft_ms,
        "svc_ttft_ms": s.responses_api_engine_service_ttft_ms,
        "iapi_tbt_ms": s.responses_api_engine_iapi_tbt_ms,
        "svc_tbt_ms": s.responses_api_engine_service_tbt_ms,
        "turn_ttft_ms": s.turn_ttft_ms,
        "turn_ttfm_ms": s.turn_ttfm_ms,
    })
}

fn exported_metric_names(exporter: &InMemoryMetricExporter) -> Vec<String> {
    let mut names: Vec<String> = exporter
        .get_finished_metrics()
        .unwrap_or_default()
        .iter()
        .flat_map(opentelemetry_sdk::metrics::data::ResourceMetrics::scope_metrics)
        .flat_map(opentelemetry_sdk::metrics::data::ScopeMetrics::metrics)
        .map(|m| m.name().to_string())
        .collect();
    names.sort();
    names.dedup();
    names
}

fn test_otel_settings() -> OtelSettings {
    OtelSettings {
        headers_helper: None,
        http_client_factory: HttpClientFactory::new(OutboundProxyPolicy::ReqwestDefault),
        environment: "test".to_string(),
        service_name: "codex-test".to_string(),
        service_version: "0.1.0".to_string(),
        exporter: OtelExporter::None,
        trace_exporter: OtelExporter::None,
        metrics_exporter: OtelExporter::None,
        runtime_metrics: false,
        span_attributes: HashMap::new(),
        resource_attributes: HashMap::new(),
        tracestate: BTreeMap::new(),
    }
}

fn run(op: &str, data: &str) -> std::result::Result<Value, serde_json::Error> {
    Ok(match op {
        "bounded_originator" => {
            let input: String = serde_json::from_str(data)?;
            json!(bounded_originator_tag_value(&input))
        }
        "bounded_sku" => {
            let input: Option<String> = serde_json::from_str(data)?;
            json!(bounded_product_sku(input.as_deref()))
        }
        "sanitize_tag" => {
            let input: String = serde_json::from_str(data)?;
            json!(sanitize_metric_tag_value(&input))
        }
        "auth_mode" => {
            let input: String = serde_json::from_str(data)?;
            let mode = parse_auth_mode(&input)?;
            json!(TelemetryAuthMode::from(mode).to_string())
        }
        "decision_source" => {
            let input: String = serde_json::from_str(data)?;
            let src = match input.as_str() {
                "automated_reviewer" => ToolDecisionSource::AutomatedReviewer,
                "config" => ToolDecisionSource::Config,
                "user" => ToolDecisionSource::User,
                _ => return Err(reject()),
            };
            json!([src.to_string(), serde_json::to_value(&src)?])
        }
        "session_tags" => {
            let (auth_mode, session_source, originator, service_name, model, app_version): (
                Option<String>,
                String,
                String,
                Option<String>,
                String,
                String,
            ) = serde_json::from_str(data)?;
            let res = SessionMetricTagValues {
                auth_mode: auth_mode.as_deref(),
                session_source: &session_source,
                originator: &originator,
                service_name: service_name.as_deref(),
                model: &model,
                app_version: &app_version,
            }
            .into_tags();
            match res {
                Ok(tags) => json!(tags),
                Err(_) => return Err(reject()),
            }
        }
        "validate_span_attrs" => {
            let pairs: Vec<(String, String)> = serde_json::from_str(data)?;
            let map: HashMap<String, String> = pairs.into_iter().collect();
            validate_span_attributes(&map).map_err(|_| reject())?;
            json!(true)
        }
        "validate_resource_attrs" => {
            let pairs: Vec<(String, String)> = serde_json::from_str(data)?;
            let map: HashMap<String, String> = pairs.into_iter().collect();
            validate_resource_attributes(&map).map_err(|_| reject())?;
            json!(true)
        }
        "validate_tracestate_member" => {
            let (member_key, pairs): (String, Vec<(String, String)>) = serde_json::from_str(data)?;
            let fields: BTreeMap<String, String> = pairs.into_iter().collect();
            validate_tracestate_member(&member_key, &fields).map_err(|_| reject())?;
            json!(true)
        }
        "validate_tracestate_entries" => {
            let raw: Vec<(String, Vec<(String, String)>)> = serde_json::from_str(data)?;
            let entries: BTreeMap<String, BTreeMap<String, String>> = raw
                .into_iter()
                .map(|(k, v)| (k, v.into_iter().collect()))
                .collect();
            validate_tracestate_entries(&entries).map_err(|_| reject())?;
            json!(true)
        }
        "w3c_roundtrip" => {
            let (tp, ts): (Option<String>, Option<String>) = serde_json::from_str(data)?;
            let w3c = W3cTraceContext {
                traceparent: tp,
                tracestate: ts,
            };
            let ctx = context_from_w3c_trace_context(&w3c).ok_or_else(reject)?;
            let out = w3c_trace_context_from_context(&ctx).ok_or_else(reject)?;
            json!({
                "traceparent": out.traceparent,
                "tracestate": out.tracestate,
            })
        }
        "callback_parent" => {
            let (initial_tp, initial_ts, callback_tp): (String, Option<String>, String) =
                serde_json::from_str(data)?;
            let ctx = context_from_w3c_trace_context(&W3cTraceContext {
                traceparent: Some(initial_tp),
                tracestate: initial_ts,
            })
            .ok_or_else(reject)?;
            // Capture via an explicit OTel span link by constructing a temporary SdkTracerProvider
            let provider = opentelemetry_sdk::trace::SdkTracerProvider::builder().build();
            let tracer = opentelemetry::trace::TracerProvider::tracer(&provider, "parity");
            let layer = tracing_opentelemetry::layer().with_tracer(tracer);
            let subscriber =
                tracing_subscriber::layer::SubscriberExt::with(tracing_subscriber::registry(), layer);
            let verified = tracing::subscriber::with_default(subscriber, || {
                let span = tracing::trace_span!("parent");
                set_parent_from_context(&span, ctx);
                let link = SpanLink::capture(&span)?;
                link.verified_callback_parent(&callback_tp)
            })
            .ok_or_else(reject)?;
            let sc = verified.span().span_context().clone();
            json!({
                "trace_id": sc.trace_id().to_string(),
                "span_id": sc.span_id().to_string(),
                "flags": sc.trace_flags().to_u8(),
                "is_remote": sc.is_remote(),
            })
        }
        "auth_originator" => {
            let name: String = serde_json::from_str(data)?;
            json!(AuthStorageOriginator::from_client_name(&name).as_str())
        }
        "secure_error_kind" => {
            let kind: String = serde_json::from_str(data)?;
            json!(secure_error_kind(parse_io_kind(&kind)))
        }
        "metrics_op" => {
            let (kind, name, val, tags, with_reader, is_statsig, consent): (
                String,
                String,
                i64,
                Vec<(String, String)>,
                bool,
                bool,
                Option<bool>,
            ) = serde_json::from_str(data)?;
            let exporter = InMemoryMetricExporter::default();
            let mut cfg = if is_statsig {
                MetricsConfig::otlp("test", "codex-cli", "0.1.0", OtelExporter::Statsig)
            } else {
                MetricsConfig::in_memory("test", "codex-cli", "0.1.0", exporter.clone())
            };
            if with_reader {
                cfg = cfg.with_runtime_reader();
            }
            let client = MetricsClient::new(cfg).map_err(|_| reject())?;
            let tag_refs: Vec<(&str, &str)> = tags
                .iter()
                .map(|(k, v)| (k.as_str(), v.as_str()))
                .collect();
            let res = match kind.as_str() {
                "counter" => client.counter(&name, val, &tag_refs),
                "counter_consent" => client.counter_with_analytics_consent(
                    &name,
                    val,
                    &tag_refs,
                    consent.unwrap_or(true),
                ),
                "histogram" => client.histogram(&name, val, &tag_refs),
                "gauge" => client.gauge(&name, val, &tag_refs),
                "duration_ms" => {
                    client.record_duration(&name, Duration::from_millis(val.max(0) as u64), &tag_refs)
                }
                "snapshot" => {
                    let _ = client.snapshot().map_err(|_| reject())?;
                    Ok(())
                }
                _ => return Err(reject()),
            };
            res.map_err(|_| reject())?;
            client.shutdown().map_err(|_| reject())?;
            json!(exported_metric_names(&exporter))
        }
        "buffered_validate" => {
            let (count_name, dur_name, tags): (Option<String>, String, Vec<(String, String)>) =
                serde_json::from_str(data)?;
            let tag_refs: Vec<(&str, &str)> = tags
                .iter()
                .map(|(k, v)| (k.as_str(), v.as_str()))
                .collect();
            let res = match count_name.as_deref() {
                Some(cn) => record_global_operation(cn, &dur_name, Duration::from_millis(5), &tag_refs),
                None => record_global_duration(&dur_name, Duration::from_millis(5), &tag_refs),
            };
            res.map_err(|_| reject())?;
            json!(true)
        }
        "session_runtime" => {
            let scenario: String = serde_json::from_str(data)?;
            let exporter = InMemoryMetricExporter::default();
            let cfg = MetricsConfig::in_memory("test", "codex-cli", "0.1.0", exporter.clone())
                .with_runtime_reader();
            let metrics = MetricsClient::new(cfg).map_err(|_| reject())?;
            let tid = ThreadId::from_string("00000000-0000-0000-0000-000000000001").unwrap();
            let child = ThreadId::from_string("00000000-0000-0000-0000-000000000002").unwrap();
            let root_sid = SessionId::from(tid);
            let tel = SessionTelemetry::new(
                tid,
                "gpt-5.1",
                "gpt-5.1",
                Some("acct-1".to_string()),
                None,
                Some(TelemetryAuthMode::Chatgpt),
                "codex_cli_rs".to_string(),
                false,
                "xterm".to_string(),
                SessionSource::Cli,
            )
            .with_metrics(metrics)
            .with_product_sku(Some("codex"));

            match scenario.as_str() {
                "api_and_tools" => {
                    tel.record_api_request(
                        1,
                        Some(200),
                        None,
                        Duration::from_millis(120),
                        true,
                        Some("authorization"),
                        false,
                        None,
                        None,
                        "/responses",
                        None,
                        None,
                        None,
                        None,
                        None,
                    );
                    tel.tool_result_with_tags(
                        &ToolName::plain("shell"),
                        "c1",
                        "{}",
                        Duration::from_millis(35),
                        true,
                        "ok",
                        &[],
                        &[],
                    );
                    tel.record_turn_ttft(Duration::from_millis(80));
                }
                "ws_timing" => {
                    tel.record_websocket_request(Duration::from_millis(90), None, true, None);
                    tel.record_websocket_text_event(
                        r#"{"type":"responsesapi.websocket_timing","timing_metrics":{"responses_duration_excl_engine_and_client_tool_time_ms":42.4,"engine_service_total_ms":300,"engine_iapi_ttft_total_ms":110,"engine_service_ttft_total_ms":120,"engine_iapi_tbt_across_engine_calls_ms":12.5,"engine_service_tbt_across_engine_calls_ms":15.25}}"#,
                        None,
                        Duration::from_millis(10),
                    );
                    tel.record_websocket_text_event("not-json", None, Duration::from_millis(5));
                }
                "turn_cost_valid" => {
                    tel.record_turn_cost("t1", "1.25", false, Some("fast"), Some("high"));
                    tel.record_turn_cost("t2", "0.0000015", true, None, None);
                }
                "turn_cost_invalid" => {
                    tel.record_turn_cost("t1", "-1.0", false, None, None);
                    tel.record_turn_cost("t2", "abc", false, None, None);
                }
                "subagent_lifecycle" => {
                    tel.record_multi_agent_spawned(root_sid, "t1", child);
                    tel.record_multi_agent_turn_lifecycle(
                        "t2",
                        "child",
                        SubagentTurnStatus::Interrupted {
                            reason: &TurnAbortReason::BudgetLimited,
                            error: Some(&CodexErrorInfo::ContextWindowExceeded),
                        },
                    );
                    tel.record_multi_agent_stop_accepted(
                        root_sid,
                        child,
                        "call-9",
                        SubagentStopAction::Interrupt,
                        Some(&AgentStatus::Running),
                    );
                }
                "sse_failed" => {
                    tel.sse_event_failed(
                        Some(&"response.failed".to_string()),
                        Duration::from_millis(22),
                        &"boom",
                    );
                }
                _ => return Err(reject()),
            }

            let summary = tel.runtime_metrics_summary().map(summary_json);
            tel.shutdown_metrics().map_err(|_| reject())?;
            json!({
                "summary": summary,
                "metrics": exported_metric_names(&exporter),
            })
        }
        "provider_scope" => {
            let mode: String = serde_json::from_str(data)?;
            let mut settings = test_otel_settings();
            let grpc = OtelExporter::OtlpGrpc {
                endpoint: "http://127.0.0.1:4317".to_string(),
                headers: HashMap::new(),
                tls: None,
            };
            let res = match mode.as_str() {
                "all_none" => OtelProvider::try_new(&settings).map(|p| p.is_some()),
                "traces_reject_metrics" => {
                    settings.metrics_exporter = OtelExporter::Statsig;
                    OtelProvider::try_new_http_traces(&settings).map(|p| p.is_some())
                }
                "metrics_reject_traces" => {
                    settings.trace_exporter = OtelExporter::Statsig;
                    OtelProvider::try_new_http_metrics(&settings).map(|p| p.is_some())
                }
                "traces_reject_grpc" => {
                    settings.trace_exporter = grpc;
                    OtelProvider::try_new_http_traces(&settings).map(|p| p.is_some())
                }
                "metrics_reject_grpc" => {
                    settings.metrics_exporter = grpc;
                    OtelProvider::try_new_http_metrics(&settings).map(|p| p.is_some())
                }
                "blocking_statsig_debug" => {
                    let svc = BlockingHttpService {
                        environment: "test",
                        name: "codex-host",
                        version: "0.1.0",
                    };
                    svc.metrics(BlockingMetricsDestination::Statsig)
                        .map(|p| p.is_some())
                }
                _ => return Err(reject()),
            };
            match res {
                Ok(present) => json!(present),
                Err(_) => return Err(reject()),
            }
        }
        "buckets_info" => {
            let kind: String = serde_json::from_str(data)?;
            let slice: Vec<f64> = match kind.as_str() {
                "additional_context" => ADDITIONAL_CONTEXT_VALUE_BYTES_BUCKETS.clone(),
                "tool_registrations" => TOOL_REGISTRATIONS_METRIC_BUCKETS.to_vec(),
                "thread_tools" => THREAD_TOOLS_METRIC_BUCKETS.to_vec(),
                "thread_skills_count" => THREAD_SKILLS_COUNT_METRIC_BUCKETS.to_vec(),
                _ => return Err(reject()),
            };
            let first = slice.first().copied().unwrap_or(0.0);
            let last = slice.last().copied().unwrap_or(0.0).round() as i64;
            let mid = slice[slice.len() / 2].round() as i64;
            json!([slice.len(), first.round() as i64, mid, last])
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
