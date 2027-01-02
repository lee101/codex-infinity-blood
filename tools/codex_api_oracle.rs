use codex_api::*;
use codex_http_client::ClientRouteClass;
use codex_http_client::HttpClientFactory;
use codex_http_client::OutboundProxyPolicy;
use codex_http_client::RetryAfter;
use codex_protocol::config_types::ReasoningSummary;
use codex_protocol::config_types::Verbosity;
use codex_protocol::error::AudioInputErrorKind;
use codex_protocol::error::CodexErr;
use codex_protocol::error::SpendLimitScope;
use codex_protocol::models::ResponseItem;
use codex_protocol::openai_models::ReasoningEffort;
use codex_protocol::protocol::ConversationTextParams;
use codex_protocol::protocol::ThreadSource;
use codex_protocol::protocol::W3cTraceContext;
use futures::StreamExt;
use http::HeaderMap;
use http::HeaderName;
use http::HeaderValue;
use http::StatusCode;
use serde_json::Value;
use serde_json::json;
use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

fn reject() -> serde_json::Error {
    serde_json::Error::io(std::io::Error::new(
        std::io::ErrorKind::InvalidData,
        "rejected",
    ))
}

fn headers_from_pairs(pairs: &[(String, String)]) -> HeaderMap {
    let mut map = HeaderMap::new();
    for (k, v) in pairs {
        if let (Ok(name), Ok(val)) = (k.parse::<HeaderName>(), HeaderValue::from_str(v)) {
            map.insert(name, val);
        }
    }
    map
}

fn headers_to_sorted_pairs(map: &HeaderMap) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = map
        .iter()
        .filter_map(|(k, v)| {
            v.to_str()
                .ok()
                .map(|vs| (k.as_str().to_string(), vs.to_string()))
        })
        .collect();
    out.sort();
    out
}

fn codex_err_summary(err: &CodexErr) -> Value {
    json!({
        "info": err.to_codex_protocol_error(),
        "subreason": err.subreason(),
        "status": err.http_status_code_value(),
        "display": err.to_string(),
    })
}

fn response_event_summary(ev: ResponseEvent) -> Value {
    match ev {
        ResponseEvent::Created {
            response_id,
            cyber_access_program,
        } => json!({
            "kind": "Created",
            "response_id": response_id,
            "cyber_access_program": cyber_access_program,
        }),
        ResponseEvent::OutputItemDone(item) => {
            json!({"kind": "OutputItemDone", "item": item})
        }
        ResponseEvent::OutputItemAdded(item) => {
            json!({"kind": "OutputItemAdded", "item": item})
        }
        ResponseEvent::ServerReasoningIncluded(v) => {
            json!({"kind": "ServerReasoningIncluded", "value": v})
        }
        ResponseEvent::ServerModel(m) => json!({"kind": "ServerModel", "model": m}),
        ResponseEvent::Completed {
            interrupted,
            response_id,
            cyber_access_program,
            token_usage,
            end_turn,
            ..
        } => json!({
            "kind": "Completed",
            "interrupted": interrupted,
            "response_id": response_id,
            "cyber_access_program": cyber_access_program,
            "token_usage": token_usage,
            "end_turn": end_turn,
        }),
        ResponseEvent::OutputTextDelta(d) => json!({"kind": "OutputTextDelta", "delta": d}),
        ResponseEvent::ToolCallInputDelta {
            item_id,
            call_id,
            delta,
        } => json!({
            "kind": "ToolCallInputDelta",
            "item_id": item_id,
            "call_id": call_id,
            "delta": delta,
        }),
        ResponseEvent::ReasoningSummaryDelta {
            delta,
            summary_index,
        } => json!({"kind": "ReasoningSummaryDelta", "delta": delta, "summary_index": summary_index}),
        ResponseEvent::ReasoningSummaryDone {
            item_id,
            text,
            summary_index,
        } => json!({
            "kind": "ReasoningSummaryDone",
            "item_id": item_id,
            "text": text,
            "summary_index": summary_index,
        }),
        ResponseEvent::ReasoningContentDelta {
            delta,
            content_index,
        } => json!({"kind": "ReasoningContentDelta", "delta": delta, "content_index": content_index}),
        ResponseEvent::ReasoningSummaryPartAdded { summary_index } => {
            json!({"kind": "ReasoningSummaryPartAdded", "summary_index": summary_index})
        }
        ResponseEvent::RateLimits(snap) => json!({"kind": "RateLimits", "snapshot": snap}),
        ResponseEvent::ModelsEtag(etag) => json!({"kind": "ModelsEtag", "etag": etag}),
        ResponseEvent::ModelEtag(etag) => json!({"kind": "ModelEtag", "etag": etag}),
        ResponseEvent::GuardianAssessment(_) => json!({"kind": "GuardianAssessment"}),
        ResponseEvent::SafetyBuffering(_) => json!({"kind": "SafetyBuffering"}),
        ResponseEvent::ModelVerifications(v) => json!({"kind": "ModelVerifications", "v": v}),
        ResponseEvent::TurnModerationMetadata(m) => {
            json!({"kind": "TurnModerationMetadata", "m": m})
        }
    }
}

struct TestAuth {
    mode: String,
    token: Option<String>,
    account_id: Option<String>,
}

impl AuthProvider for TestAuth {
    fn add_auth_headers(&self, headers: &mut HeaderMap) -> Result<(), AuthError> {
        match self.mode.as_str() {
            "build_err" => return Err(AuthError::Build("bad auth".to_string())),
            "transient_err" => return Err(AuthError::Transient("temp err".to_string())),
            _ => {}
        }
        if let Some(tok) = &self.token {
            headers.insert(
                http::header::AUTHORIZATION,
                HeaderValue::from_str(&format!("Bearer {tok}"))
                    .map_err(|e| AuthError::Build(e.to_string()))?,
            );
        }
        if let Some(acct) = &self.account_id {
            headers.insert(
                HeaderName::from_static("chatgpt-account-id"),
                HeaderValue::from_str(acct).map_err(|e| AuthError::Build(e.to_string()))?,
            );
        }
        Ok(())
    }
}

fn make_provider(base_url: String) -> Provider {
    Provider {
        name: "openai".to_string(),
        base_url,
        query_params: None,
        headers: HeaderMap::new(),
        retry: RetryConfig {
            max_attempts: 1,
            base_delay: Duration::from_millis(50),
            retry_429: false,
            retry_5xx: false,
            retry_transport: false,
        },
        stream_idle_timeout: Duration::from_secs(10),
    }
}

fn make_transport(base_url: &str) -> ReqwestTransport {
    let factory = HttpClientFactory::new(OutboundProxyPolicy::ReqwestDefault);
    let client = factory
        .build_client(base_url, ClientRouteClass::Api)
        .expect("build http client");
    ReqwestTransport::from_http_client(client)
}

fn no_auth() -> SharedAuthProvider {
    Arc::new(TestAuth {
        mode: "ok".to_string(),
        token: None,
        account_id: None,
    })
}

fn run(rt: &tokio::runtime::Runtime, op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "is_azure" => {
            let (name, base_url): (String, Option<String>) = serde_json::from_str(data)?;
            json!(is_azure_responses_provider(&name, base_url.as_deref()))
        }
        "session_headers" => {
            let (sid, tid): (Option<String>, Option<String>) = serde_json::from_str(data)?;
            json!(headers_to_sorted_pairs(&build_session_headers(sid, tid)))
        }
        "realtime_headers" => {
            let (sid, tid, src): (String, String, Option<String>) = serde_json::from_str(data)?;
            let ts = match src {
                None => None,
                Some(s) => Some(
                    serde_json::from_value::<ThreadSource>(Value::String(s))
                        .map_err(|_| reject())?,
                ),
            };
            json!(headers_to_sorted_pairs(&build_realtime_thread_headers(
                sid, tid, ts
            )))
        }
        "api_bridge" => {
            let spec: Value = serde_json::from_str(data)?;
            let kind = spec["kind"].as_str().ok_or_else(reject)?;
            let err = match kind {
                "context_window" => ApiError::ContextWindowExceeded,
                "quota" => ApiError::QuotaExceeded,
                "usage_not_included" => ApiError::UsageNotIncluded,
                "session_budget" => ApiError::SessionBudgetExceeded,
                "ws_too_large" => ApiError::WebsocketMessageTooLarge,
                "content_filter" => ApiError::ContentFilter,
                "flex_unavailable" => ApiError::FlexUnavailable,
                "server_overloaded" => ApiError::ServerOverloaded { retry_after: None },
                "spend_limit" => {
                    let scope = match spec["scope"].as_str().unwrap_or("organization") {
                        "api_key" => SpendLimitScope::ApiKey,
                        "project" => SpendLimitScope::Project,
                        "organization" => SpendLimitScope::Organization,
                        _ => return Err(reject()),
                    };
                    ApiError::SpendLimitExceeded(scope)
                }
                "stream" => ApiError::Stream(spec["message"].as_str().unwrap_or("").to_string()),
                "retryable" => ApiError::Retryable {
                    message: spec["message"].as_str().unwrap_or("").to_string(),
                    retry_after: spec["delay_ms"]
                        .as_u64()
                        .and_then(|ms| RetryAfter::from_delay(Duration::from_millis(ms))),
                },
                "invalid_request" => ApiError::InvalidRequest {
                    message: spec["message"].as_str().unwrap_or("").to_string(),
                },
                "invalid_audio" => {
                    let akind = match spec["audio_kind"].as_str().unwrap_or("recording") {
                        "recording" => AudioInputErrorKind::Recording,
                        "recording_too_long" => AudioInputErrorKind::RecordingTooLong,
                        "combined_too_large" => AudioInputErrorKind::CombinedTooLarge,
                        "unknown_size_limit" => AudioInputErrorKind::UnknownSizeLimit,
                        _ => return Err(reject()),
                    };
                    ApiError::InvalidAudioInput {
                        message: spec["message"].as_str().unwrap_or("").to_string(),
                        kind: akind,
                    }
                }
                "bio_policy" => ApiError::BioPolicy {
                    message: spec["message"].as_str().unwrap_or("").to_string(),
                },
                "timeout" => ApiError::Transport(TransportError::Timeout),
                "network" => ApiError::Transport(TransportError::Network(
                    spec["message"].as_str().unwrap_or("").to_string(),
                )),
                "build" => ApiError::Transport(TransportError::Build(
                    spec["message"].as_str().unwrap_or("").to_string(),
                )),
                "http" => {
                    let status_code = spec["status"].as_u64().ok_or_else(reject)? as u16;
                    let status = StatusCode::from_u16(status_code).map_err(|_| reject())?;
                    let body = spec["body"].as_str().map(|s| s.to_string());
                    let pairs: Vec<(String, String)> = spec
                        .get("headers")
                        .and_then(|v| serde_json::from_value(v.clone()).ok())
                        .unwrap_or_default();
                    let hdrs = if pairs.is_empty() {
                        None
                    } else {
                        Some(headers_from_pairs(&pairs))
                    };
                    ApiError::Transport(TransportError::Http {
                        status,
                        url: spec["url"].as_str().map(|s| s.to_string()),
                        headers: hdrs,
                        body,
                        retry_after: None,
                    })
                }
                _ => return Err(reject()),
            };
            let api_display = err.to_string();
            let mapped = map_api_error(err);
            json!({
                "api_display": api_display,
                "mapped": codex_err_summary(&mapped),
            })
        }
        "http_responses_sse" => {
            let base_url: String = serde_json::from_str(data)?;
            let transport = make_transport(&base_url);
            let provider = make_provider(base_url);
            let client = ResponsesClient::new(transport, provider, no_auth());
            let req = ResponsesApiRequest {
                model: "gpt-5".to_string(),
                stream: true,
                service_tier: None,
                input: Vec::new(),
                tools: None,
                tool_choice: "auto".to_string(),
                parallel_tool_calls: false,
                reasoning: None,
                store: false,
                stream_options: None,
                include: Vec::new(),
                prompt_cache_key: None,
                prompt_cache_options: None,
                text: None,
                client_metadata: None,
                access_programs: None,
                request_country: Default::default(),
            };
            rt.block_on(async move {
                match client.stream_request(req, ResponsesOptions::default()).await {
                    Err(err) => {
                        let api_display = err.to_string();
                        let mapped = map_api_error(err);
                        json!({
                            "phase": "open_err",
                            "api_display": api_display,
                            "mapped": codex_err_summary(&mapped),
                        })
                    }
                    Ok(mut stream) => {
                        let mut events = Vec::new();
                        while let Some(item) = stream.next().await {
                            match item {
                                Ok(ev) => events.push(json!({"ok": response_event_summary(ev)})),
                                Err(err) => {
                                    let api_display = err.to_string();
                                    let mapped = map_api_error(err);
                                    events.push(json!({
                                        "err": {
                                            "api_display": api_display,
                                            "mapped": codex_err_summary(&mapped),
                                        }
                                    }));
                                }
                            }
                        }
                        json!({"phase": "stream", "events": events})
                    }
                }
            })
        }
        "http_chat_sse" => {
            let base_url: String = serde_json::from_str(data)?;
            let transport = make_transport(&base_url);
            let provider = make_provider(base_url);
            let req = ChatRequestBuilder::new("gpt-5", "Be brief", &[], &[])
                .build(&provider)
                .map_err(|_| reject())?;
            let client = ChatClient::new(transport, provider, no_auth());
            rt.block_on(async move {
                match client.stream_request(req).await {
                    Err(err) => {
                        let api_display = err.to_string();
                        let mapped = map_api_error(err);
                        json!({
                            "phase": "open_err",
                            "api_display": api_display,
                            "mapped": codex_err_summary(&mapped),
                        })
                    }
                    Ok(mut stream) => {
                        let mut events = Vec::new();
                        while let Some(item) = stream.next().await {
                            match item {
                                Ok(ev) => events.push(json!({"ok": response_event_summary(ev)})),
                                Err(err) => {
                                    let api_display = err.to_string();
                                    let mapped = map_api_error(err);
                                    events.push(json!({
                                        "err": {
                                            "api_display": api_display,
                                            "mapped": codex_err_summary(&mapped),
                                        }
                                    }));
                                }
                            }
                        }
                        json!({"phase": "stream", "events": events})
                    }
                }
            })
        }
        "http_usage" => {
            let (base_url, request_url): (String, String) = serde_json::from_str(data)?;
            let transport = make_transport(&base_url);
            let provider = make_provider(base_url);
            let res = rt.block_on(get_current_user_usage(
                transport,
                provider,
                no_auth(),
                request_url,
            ));
            match res {
                Ok(spend) => json!({
                    "used_usd": spend.used_usd,
                    "limit_usd": spend.limit_usd,
                    "used_percent": spend.used_percent,
                    "reached": spend.reached,
                    "period_start": spend.period_start,
                    "resets_at": spend.resets_at,
                }),
                Err(_) => return Err(reject()),
            }
        }
        "models_url" => {
            let (base_url, query_params, catalog_url, version): (
                String,
                Option<HashMap<String, String>>,
                Option<String>,
                String,
            ) = serde_json::from_str(data)?;
            let mut provider = make_provider(base_url);
            provider.query_params = query_params;
            match catalog_url {
                None => json!(ModelsClient::<ReqwestTransport>::request_url(&provider, &version)),
                Some(cu) => match ModelsClient::<ReqwestTransport>::catalog_request_url(
                    &provider, &cu, &version,
                ) {
                    Ok(u) => json!(u),
                    Err(_) => return Err(reject()),
                },
            }
        }
        "http_models" => {
            let (base_url, client_version): (String, String) = serde_json::from_str(data)?;
            let transport = make_transport(&base_url);
            let provider = make_provider(base_url);
            let req_url = ModelsClient::<ReqwestTransport>::request_url(&provider, &client_version);
            let client = ModelsClient::new(transport, provider, no_auth());
            let res = rt.block_on(client.list_models(req_url, HeaderMap::new(), None));
            match res {
                Ok((models, etag)) => json!({
                    "count": models.len(),
                    "first_slug": models.first().map(|m| m.slug.clone()),
                    "etag": etag,
                }),
                Err(_) => return Err(reject()),
            }
        }
        "text_param" => {
            let (verbosity_str, schema, strict): (Option<String>, Option<Value>, bool) =
                serde_json::from_str(data)?;
            let verbosity = match verbosity_str.as_deref() {
                None => None,
                Some("low") => Some(Verbosity::Low),
                Some("medium") => Some(Verbosity::Medium),
                Some("high") => Some(Verbosity::High),
                Some(_) => return Err(reject()),
            };
            let param = create_text_param_for_request(verbosity, &schema, strict);
            serde_json::to_value(param)?
        }
        "reasoning_json" => {
            let (effort_str, summary_str, context_str): (
                Option<String>,
                Option<String>,
                Option<String>,
            ) = serde_json::from_str(data)?;
            let effort = match effort_str {
                None => None,
                Some(s) => Some(
                    serde_json::from_value::<ReasoningEffort>(Value::String(s))
                        .map_err(|_| reject())?,
                ),
            };
            let summary = match summary_str {
                None => None,
                Some(s) => Some(
                    serde_json::from_value::<ReasoningSummary>(Value::String(s))
                        .map_err(|_| reject())?,
                ),
            };
            let context = match context_str.as_deref() {
                None => None,
                Some("auto") => Some(ReasoningContext::Auto),
                Some("current_turn") => Some(ReasoningContext::CurrentTurn),
                Some("all_turns") => Some(ReasoningContext::AllTurns),
                Some(_) => return Err(reject()),
            };
            let r = Reasoning {
                effort,
                summary,
                context,
            };
            serde_json::to_value(r)?
        }
        "ws_client_metadata" => {
            let (base, tp, ts): (
                Option<HashMap<String, String>>,
                Option<String>,
                Option<String>,
            ) = serde_json::from_str(data)?;
            let trace = if tp.is_some() || ts.is_some() {
                Some(W3cTraceContext {
                    traceparent: tp,
                    tracestate: ts,
                })
            } else {
                None
            };
            let res = response_create_client_metadata(base, trace.as_ref());
            serde_json::to_value(res)?
        }
        "chat_request" => {
            let spec: Value = serde_json::from_str(data)?;
            let model = spec["model"].as_str().ok_or_else(reject)?;
            let instructions = spec["instructions"].as_str().ok_or_else(reject)?;
            let input: Vec<ResponseItem> =
                serde_json::from_value(spec["input"].clone()).map_err(|_| reject())?;
            let tools: Vec<Value> =
                serde_json::from_value(spec["tools"].clone()).map_err(|_| reject())?;
            let session_id = spec["session_id"].as_str().map(|s| s.to_string());
            let effort = spec["reasoning_effort"].as_str();
            let enable_thinking = spec["enable_thinking"].as_bool().unwrap_or(false);
            let provider = make_provider("https://api.openai.com/v1".to_string());
            let req = ChatRequestBuilder::new(model, instructions, &input, &tools)
                .session_id(session_id)
                .reasoning(effort, enable_thinking)
                .build(&provider)
                .map_err(|_| reject())?;
            json!({
                "body": req.body,
                "headers": headers_to_sorted_pairs(&req.headers),
            })
        }
        "image_request" => {
            let spec: Value = serde_json::from_str(data)?;
            let mode = spec["mode"].as_str().ok_or_else(reject)?;
            match mode {
                "gen" => {
                    let req = ImageGenerationRequest {
                        prompt: spec["prompt"].as_str().ok_or_else(reject)?.to_string(),
                        model: spec["model"].as_str().unwrap_or("gpt-image-1").to_string(),
                        n: spec["n"].as_u64(),
                        size: spec["size"].as_str().map(|s| s.to_string()),
                        quality: match spec["quality"].as_str() {
                            None => None,
                            Some("auto") => Some(ImageQuality::Auto),
                            Some("low") => Some(ImageQuality::Low),
                            Some("medium") => Some(ImageQuality::Medium),
                            Some("high") => Some(ImageQuality::High),
                            _ => return Err(reject()),
                        },
                        background: match spec["background"].as_str() {
                            None => None,
                            Some("auto") => Some(ImageBackground::Auto),
                            Some("opaque") => Some(ImageBackground::Opaque),
                            Some("transparent") => Some(ImageBackground::Transparent),
                            _ => return Err(reject()),
                        },
                        output: if spec["gif"].as_bool() == Some(true) {
                            Some(ImageOutput::Gif(GifOptions {
                                frame_count: spec["frame_count"].as_u64().map(|v| v as u32),
                                frame_duration_ms: spec["frame_duration_ms"]
                                    .as_u64()
                                    .map(|v| v as u32),
                            }))
                        } else {
                            None
                        },
                    };
                    serde_json::to_value(req)?
                }
                "decode_resp" => {
                    let raw = spec["raw"].as_str().ok_or_else(reject)?;
                    let resp: ImageResponse = serde_json::from_str(raw).map_err(|_| reject())?;
                    json!({
                        "created": resp.created,
                        "count": resp.data.len(),
                        "first_b64": resp.data.first().map(|d| d.b64_json.clone()),
                        "first_gen_id": resp.data.first().and_then(|d| d.generation_id.clone()),
                        "background": resp.background,
                        "size": resp.size,
                    })
                }
                _ => return Err(reject()),
            }
        }
        "search_action" => {
            let uri: String = serde_json::from_str(data)?;
            match search_mcp_resource_action(&uri) {
                Some(action) => json!(action),
                None => return Err(reject()),
            }
        }
        "search_request" => {
            let (q, recency): (String, Option<u64>) = serde_json::from_str(data)?;
            let req = SearchRequest {
                id: "req-1".to_string(),
                model: "gpt-5".to_string(),
                reasoning: None,
                input: Some(SearchInput::Text("find info".to_string())),
                commands: Some(SearchCommands {
                    search_query: Some(vec![SearchQuery {
                        q,
                        recency,
                        domains: None,
                    }]),
                    ..Default::default()
                }),
                settings: None,
                max_output_tokens: Some(1024),
            };
            serde_json::to_value(req)?
        }
        "realtime_session_json" => {
            let spec: Value = serde_json::from_str(data)?;
            let parser = match spec["parser"].as_str().ok_or_else(reject)? {
                "v1" => RealtimeEventParser::V1,
                "v2" => RealtimeEventParser::RealtimeV2,
                "frameless" => RealtimeEventParser::FramelessBidi,
                _ => return Err(reject()),
            };
            let mode = match spec["mode"].as_str().unwrap_or("conversational") {
                "conversational" => RealtimeSessionMode::Conversational,
                "transcription" => RealtimeSessionMode::Transcription,
                _ => return Err(reject()),
            };
            let modality = match spec["modality"].as_str().unwrap_or("audio") {
                "audio" => RealtimeOutputModality::Audio,
                "text" => RealtimeOutputModality::Text,
                _ => return Err(reject()),
            };
            let cfg = RealtimeSessionConfig {
                instructions: spec["instructions"].as_str().unwrap_or("").to_string(),
                initial_items: Vec::<ConversationTextParams>::new(),
                delegation_ack_filler: spec["delegation_ack_filler"].as_bool(),
                model: spec["model"].as_str().map(|s| s.to_string()),
                session_id: spec["session_id"].as_str().map(|s| s.to_string()),
                event_parser: parser,
                session_mode: mode,
                output_modality: modality,
            };
            session_update_session_json(cfg).map_err(|_| reject())?
        }
        "auth_telemetry" => {
            let (mode, token, account_id): (String, Option<String>, Option<String>) =
                serde_json::from_str(data)?;
            let auth = TestAuth {
                mode,
                token,
                account_id,
            };
            match auth_header_telemetry(&auth) {
                Ok(t) => json!({"attached": t.attached, "name": t.name}),
                Err(_) => return Err(reject()),
            }
        }
        _ => panic!("unknown operation: {op}"),
    })
}

fn main() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(&rt, op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
