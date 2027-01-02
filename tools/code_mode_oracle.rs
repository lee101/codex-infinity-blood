use std::collections::HashMap;
use std::io::Read;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};

use codex_code_mode::{
    CodeModeOutputTruncation, CodeModeProcessMetricsSample, CodeModeSessionOptions,
    CodeModeSessionProvider, DisabledCodeModeSessionProvider, ExecuteRequest,
    GrpcCodeModeSessionProvider, GrpcSessionOpenError, NoopCodeModeSessionDelegate,
    ToolDefinition, WaitOutcome, WaitRequest, grpc,
};
use prost::Message;
use serde::Deserialize;
use serde_json::{Value, json};
use tonic::body::Body;
use tonic::codegen::Bytes;
use tonic::codegen::http::{Request, Response};
use tower::service_fn;

fn grpc_frame(msg: &[u8]) -> Bytes {
    let mut out = Vec::with_capacity(5 + msg.len());
    out.push(0u8);
    let len = msg.len() as u32;
    out.extend_from_slice(&len.to_be_bytes());
    out.extend_from_slice(msg);
    Bytes::from(out)
}

fn grpc_ok_response(frames: Vec<Bytes>, extra_headers: Vec<(&'static str, String)>) -> Response<Body> {
    let mut all = Vec::new();
    for f in frames {
        all.extend_from_slice(&f);
    }
    let body = http_body_util::Full::new(Bytes::from(all));
    let mut resp = Response::builder()
        .status(200)
        .header("content-type", "application/grpc")
        .header("grpc-status", "0");
    for (k, v) in extra_headers {
        resp = resp.header(k, v);
    }
    resp.body(Body::new(body)).unwrap()
}

fn grpc_err_response(code: i32, msg: &str) -> Response<Body> {
    Response::builder()
        .status(200)
        .header("content-type", "application/grpc")
        .header("grpc-status", code.to_string())
        .header("grpc-message", msg)
        .body(Body::empty())
        .unwrap()
}

fn grpc_streaming_response(first_frame: Bytes, extra_headers: Vec<(&'static str, String)>) -> Response<Body> {
    let (tx, rx) = tokio::sync::mpsc::unbounded_channel();
    let _ = tx.send(first_frame);
    // Keep tx alive via a forgotten clone? No: hold it in a Box::leak? Better: use OneThenPending for static streams.
    // Actually: use tokio::sync::mpsc with a channel stored in the stream itself!
    std::mem::forget(tx);
    grpc_channel_streaming_response(rx, extra_headers)
}

struct ChannelStream {
    rx: tokio::sync::mpsc::UnboundedReceiver<Bytes>,
}

impl futures::Stream for ChannelStream {
    type Item = Result<http_body::Frame<Bytes>, tonic::Status>;
    fn poll_next(
        mut self: std::pin::Pin<&mut Self>,
        cx: &mut std::task::Context<'_>,
    ) -> std::task::Poll<Option<Self::Item>> {
        match self.rx.poll_recv(cx) {
            std::task::Poll::Ready(Some(bytes)) => {
                std::task::Poll::Ready(Some(Ok(http_body::Frame::data(bytes))))
            }
            std::task::Poll::Ready(None) => std::task::Poll::Ready(None),
            std::task::Poll::Pending => std::task::Poll::Pending,
        }
    }
}

fn grpc_channel_streaming_response(
    rx: tokio::sync::mpsc::UnboundedReceiver<Bytes>,
    extra_headers: Vec<(&'static str, String)>,
) -> Response<Body> {
    use http_body_util::StreamBody;
    let mut resp = Response::builder()
        .status(200)
        .header("content-type", "application/grpc");
    for (k, v) in extra_headers {
        resp = resp.header(k, v);
    }
    resp.body(Body::new(StreamBody::new(ChannelStream { rx }))).unwrap()
}

async fn decode_request_body<M: Message + Default>(req: Request<Body>) -> M {
    use http_body_util::BodyExt;
    let bytes = req.into_body().collect().await.unwrap().to_bytes();
    if bytes.len() < 5 {
        return M::default();
    }
    let len = u32::from_be_bytes([bytes[1], bytes[2], bytes[3], bytes[4]]) as usize;
    M::decode(&bytes[5..5 + len]).unwrap_or_default()
}

#[derive(Deserialize)]
struct MetricsCase {
    mode: String,
    #[serde(default)]
    process_id: u32,
    #[serde(default)]
    start: f64,
    #[serde(default)]
    cpu: f64,
    #[serde(default)]
    rss: u64,
    #[serde(default)]
    status_code: i32,
}

#[derive(Deserialize)]
struct OpenCase {
    requested_mode: String,
    session_id: String,
    #[serde(default)]
    host_truncation: Option<i32>,
    #[serde(default)]
    route: Option<String>,
    #[serde(default)]
    fail_times: usize,
    #[serde(default)]
    fail_code: i32,
    #[serde(default)]
    supports_catalog_revision: bool,
    #[serde(default)]
    supports_tool_catalog_signature: bool,
    #[serde(default)]
    supports_namespace_instructions: bool,
}

#[derive(Deserialize)]
struct ExecFlowCase {
    output_truncation: String,
    supports_catalog_revision: bool,
    supports_tool_catalog_signature: bool,
    supports_namespace_instructions: bool,
    #[serde(default)]
    tools: Vec<ToolDefinition>,
    #[serde(default)]
    namespace_instructions: HashMap<String, String>,
    cell_id: String,
    outcome_cell_id: String,
    duration_ns: u64,
    #[serde(default)]
    buffered_ns_header: Option<String>,
    #[serde(default)]
    image_detail: Option<i32>,
    #[serde(default)]
    max_output_tokens: Option<usize>,
    #[serde(default)]
    run_twice: bool,
    #[serde(default)]
    reuse_cell_id: bool,
    #[serde(default)]
    wait_missing: bool,
}

fn handle(rt: &tokio::runtime::Runtime, op: &str, arg: &str) -> Result<String, String> {
    match op {
        "disabled" => {
            let p = DisabledCodeModeSessionProvider;
            let avail = p.availability();
            let sess = rt.block_on(async { p.create_session().await }).map(|_| ());
            Ok(json!({
                "avail_err": avail.err(),
                "sess_err": sess.err(),
            })
            .to_string())
        }
        "validate_endpoint" => {
            let endpoint: String = serde_json::from_str(arg).map_err(|e| e.to_string())?;
            let p = GrpcCodeModeSessionProvider::new(endpoint);
            let res = rt.block_on(async { p.open_session(CodeModeSessionOptions::default()).await });
            match res {
                Ok(_) => Ok(json!({"ok": true}).to_string()),
                Err(e) => Ok(json!({"ok": false, "err": e.to_string()}).to_string()),
            }
        }
        "process_metrics" => {
            let tc: MetricsCase = serde_json::from_str(arg).map_err(|e| e.to_string())?;
            let mode = tc.mode.clone();
            let pid = tc.process_id;
            let start = tc.start;
            let cpu = tc.cpu;
            let rss = tc.rss;
            let code = tc.status_code;
            let transport = service_fn(move |_req: Request<Body>| {
                let mode = mode.clone();
                async move {
                    if mode == "snapshot" {
                        let resp = grpc::GetProcessMetricsResponse {
                            process_id: pid,
                            process_start_time_seconds: start,
                            cpu_seconds_total: cpu,
                            resident_memory_bytes: rss,
                        };
                        Ok::<_, tonic::Status>(grpc_ok_response(
                            vec![grpc_frame(&resp.encode_to_vec())],
                            vec![],
                        ))
                    } else {
                        Ok(grpc_err_response(code, "metrics error"))
                    }
                }
            });
            let provider = GrpcCodeModeSessionProvider::with_transport(transport);
            let res = rt.block_on(async { provider.sample_process_metrics().await });
            let out = match res {
                Ok(CodeModeProcessMetricsSample::Unsupported) => json!({"kind": "unsupported"}),
                Ok(CodeModeProcessMetricsSample::NotRunning) => json!({"kind": "not_running"}),
                Ok(CodeModeProcessMetricsSample::Snapshot(m)) => json!({
                    "kind": "snapshot",
                    "pid": m.process_id,
                    "start": m.process_start_time_seconds,
                    "cpu": m.cpu_seconds_total,
                    "rss": m.resident_memory_bytes,
                }),
                Err(e) => json!({"kind": "err", "is_invalid": e == "invalid code-mode process metrics snapshot", "is_failed": e.starts_with("code-mode process metrics failed:")}),
            };
            Ok(out.to_string())
        }
        "open_session" => {
            let tc: OpenCase = serde_json::from_str(arg).map_err(|e| e.to_string())?;
            let attempts = Arc::new(AtomicUsize::new(0));
            let attempts_c = Arc::clone(&attempts);
            let sid = tc.session_id.clone();
            let host_trunc = tc.host_truncation;
            let route = tc.route.clone();
            let fail_times = tc.fail_times;
            let fail_code = tc.fail_code;
            let sup_cat = tc.supports_catalog_revision;
            let sup_sig = tc.supports_tool_catalog_signature;
            let sup_ns = tc.supports_namespace_instructions;

            let transport = service_fn(move |req: Request<Body>| {
                let attempts = Arc::clone(&attempts_c);
                let sid = sid.clone();
                let route = route.clone();
                async move {
                    let path = req.uri().path().to_string();
                    if path.ends_with("/OpenSession") {
                        let n = attempts.fetch_add(1, Ordering::SeqCst);
                        if n < fail_times {
                            return Ok::<_, tonic::Status>(grpc_err_response(fail_code, "transient"));
                        }
                        let ev = grpc::SessionEvent {
                            event: Some(grpc::session_event::Event::Opened(grpc::SessionOpened {
                                session_id: sid,
                                output_truncation: host_trunc,
                                supports_catalog_revision: sup_cat,
                                supports_tool_catalog_signature: sup_sig,
                                supports_namespace_instructions: sup_ns,
                            })),
                        };
                        let mut headers = vec![];
                        if let Some(r) = route {
                            headers.push(("x-code-mode-route", r));
                        }
                        return Ok(grpc_streaming_response(
                            grpc_frame(&ev.encode_to_vec()),
                            headers,
                        ));
                    }
                    if path.ends_with("/SubscribeToToolCalls") {
                        let hb = grpc::ToolCall {
                            heartbeat: Some(grpc::StreamHeartbeat {}),
                            session_id: sid,
                            ..Default::default()
                        };
                        return Ok(grpc_streaming_response(
                            grpc_frame(&hb.encode_to_vec()),
                            vec![],
                        ));
                    }
                    Ok(grpc_ok_response(vec![grpc_frame(&[])], vec![]))
                }
            });

            let provider = GrpcCodeModeSessionProvider::with_transport(transport);
            let opts = CodeModeSessionOptions {
                output_truncation: if tc.requested_mode == "server" {
                    CodeModeOutputTruncation::Server
                } else {
                    CodeModeOutputTruncation::Client
                },
                ..CodeModeSessionOptions::default()
            };
            let res = rt.block_on(async { provider.open_session(opts).await });
            let out = match res {
                Ok(session) => {
                    let mode = match session.output_truncation() {
                        CodeModeOutputTruncation::Client => "client",
                        CodeModeOutputTruncation::Server => "server",
                    };
                    let _ = rt.block_on(async { session.shutdown().await });
                    json!({"ok": true, "mode": mode, "attempts": attempts.load(Ordering::SeqCst)})
                }
                Err(GrpcSessionOpenError::AdmissionStatus { code, .. }) => json!({
                    "ok": false,
                    "err_kind": "admission_status",
                    "code": code as i32,
                    "attempts": attempts.load(Ordering::SeqCst),
                }),
                Err(GrpcSessionOpenError::AdmissionTimeout(_)) => json!({
                    "ok": false,
                    "err_kind": "admission_timeout",
                    "attempts": attempts.load(Ordering::SeqCst),
                }),
                Err(GrpcSessionOpenError::Other(msg)) => json!({
                    "ok": false,
                    "err_kind": "other",
                    "msg": msg,
                    "attempts": attempts.load(Ordering::SeqCst),
                }),
            };
            Ok(out.to_string())
        }
        "exec_flow" => {
            let tc: ExecFlowCase = serde_json::from_str(arg).map_err(|e| e.to_string())?;
            let seen_exec_reqs = Arc::new(std::sync::Mutex::new(Vec::<Value>::new()));
            let seen_wait_budget = Arc::new(std::sync::Mutex::new(Option::<u64>::None));
            let last_exec_id = Arc::new(std::sync::Mutex::new(String::new()));
            let lease_tx_slot = Arc::new(std::sync::Mutex::new(
                Option::<tokio::sync::mpsc::UnboundedSender<Bytes>>::None,
            ));
            let seen_exec_c = Arc::clone(&seen_exec_reqs);
            let seen_wait_c = Arc::clone(&seen_wait_budget);
            let last_exec_c = Arc::clone(&last_exec_id);
            let lease_tx_c = Arc::clone(&lease_tx_slot);

            let sup_cat = tc.supports_catalog_revision;
            let sup_sig = tc.supports_tool_catalog_signature;
            let sup_ns = tc.supports_namespace_instructions;
            let trunc = if tc.output_truncation == "server" {
                Some(grpc::OutputTruncation::Server as i32)
            } else {
                Some(grpc::OutputTruncation::Client as i32)
            };
            let cell_id = tc.cell_id.clone();
            let outcome_cell_id = tc.outcome_cell_id.clone();
            let duration_ns = tc.duration_ns;
            let buffered_hdr = tc.buffered_ns_header.clone();
            let img_detail = tc.image_detail;
            let exec_counter = Arc::new(AtomicUsize::new(0));
            let exec_counter_c = Arc::clone(&exec_counter);
            let reuse_cell_id = tc.reuse_cell_id;
            let wait_missing = tc.wait_missing;

            let transport = service_fn(move |req: Request<Body>| {
                let seen_exec = Arc::clone(&seen_exec_c);
                let seen_wait = Arc::clone(&seen_wait_c);
                let last_exec = Arc::clone(&last_exec_c);
                let lease_tx_slot = Arc::clone(&lease_tx_c);
                let exec_counter = Arc::clone(&exec_counter_c);
                let cell_id = cell_id.clone();
                let outcome_cell_id = outcome_cell_id.clone();
                let buffered_hdr = buffered_hdr.clone();
                async move {
                    let path = req.uri().path().to_string();
                    if path.ends_with("/OpenSession") {
                        let ev = grpc::SessionEvent {
                            event: Some(grpc::session_event::Event::Opened(grpc::SessionOpened {
                                session_id: "sess-1".to_string(),
                                output_truncation: trunc,
                                supports_catalog_revision: sup_cat,
                                supports_tool_catalog_signature: sup_sig,
                                supports_namespace_instructions: sup_ns,
                            })),
                        };
                        let (tx, rx) = tokio::sync::mpsc::unbounded_channel();
                        let _ = tx.send(grpc_frame(&ev.encode_to_vec()));
                        *lease_tx_slot.lock().unwrap() = Some(tx);
                        return Ok::<_, tonic::Status>(grpc_channel_streaming_response(
                            rx,
                            vec![],
                        ));
                    }
                    if path.ends_with("/SubscribeToToolCalls") {
                        let hb = grpc::ToolCall {
                            heartbeat: Some(grpc::StreamHeartbeat {}),
                            session_id: "sess-1".to_string(),
                            ..Default::default()
                        };
                        return Ok(grpc_streaming_response(
                            grpc_frame(&hb.encode_to_vec()),
                            vec![],
                        ));
                    }
                    if path.ends_with("/Execute") {
                        let er: grpc::ExecuteRequest = decode_request_body(req).await;
                        let exec_idx = exec_counter.fetch_add(1, Ordering::SeqCst);
                        let eff_cell_id = if exec_idx == 0 || reuse_cell_id {
                            cell_id.clone()
                        } else {
                            format!("{cell_id}-{}", exec_idx + 1)
                        };
                        let eff_outcome_cid = if exec_idx == 0 || reuse_cell_id {
                            outcome_cell_id.clone()
                        } else {
                            format!("{outcome_cell_id}-{}", exec_idx + 1)
                        };
                        if exec_idx == 0 {
                            *last_exec.lock().unwrap() = er.execution_id.clone();
                        }
                        let tool_descs: Vec<String> = er
                            .enabled_tools
                            .iter()
                            .map(|t| t.description.clone())
                            .collect();
                        seen_exec.lock().unwrap().push(json!({
                            "catalog_revision": er.catalog_revision,
                            "enabled_tools_len": er.enabled_tools.len(),
                            "ns_len": er.namespace_instructions.len(),
                            "tool_descs": tool_descs,
                        }));
                        let ev1 = grpc::ExecuteEvent {
                            event: Some(grpc::execute_event::Event::Started(
                                grpc::ExecutionStarted {
                                    execution_id: er.execution_id,
                                    cell_id: eff_cell_id,
                                },
                            )),
                        };
                        let mut items = vec![grpc::ContentItem {
                            item: Some(grpc::content_item::Item::Text(grpc::TextContent {
                                text: "hi".to_string(),
                            })),
                        }];
                        if let Some(d) = img_detail {
                            items.push(grpc::ContentItem {
                                item: Some(grpc::content_item::Item::Image(grpc::ImageContent {
                                    image_url: "data:image/png;base64,AA==".to_string(),
                                    detail: Some(d),
                                })),
                            });
                        }
                        let ev2 = grpc::ExecuteEvent {
                            event: Some(grpc::execute_event::Event::Outcome(
                                grpc::ExecutionOutcome {
                                    cell_id: eff_outcome_cid,
                                    content_items: items,
                                    code_mode_host_duration_ns: duration_ns,
                                    outcome: Some(grpc::execution_outcome::Outcome::Yielded(
                                        grpc::ExecutionYielded {},
                                    )),
                                },
                            )),
                        };
                        return Ok(grpc_ok_response(
                            vec![
                                grpc_frame(&ev1.encode_to_vec()),
                                grpc_frame(&ev2.encode_to_vec()),
                            ],
                            vec![],
                        ));
                    }
                    if path.ends_with("/Wait") {
                        let wr: grpc::WaitRequest = decode_request_body(req).await;
                        *seen_wait.lock().unwrap() = wr.max_output_tokens;
                        if let Some(tx) = lease_tx_slot.lock().unwrap().as_ref() {
                            let closed = grpc::SessionEvent {
                                event: Some(grpc::session_event::Event::CellClosed(
                                    grpc::CellClosed {
                                        execution_id: last_exec.lock().unwrap().clone(),
                                        cell_id: wr.cell_id.clone(),
                                        final_tool_call_sequence: 0,
                                    },
                                )),
                            };
                            let _ = tx.send(grpc_frame(&closed.encode_to_vec()));
                        }
                        let oc = grpc::ExecutionOutcome {
                            cell_id: wr.cell_id,
                            content_items: vec![],
                            code_mode_host_duration_ns: duration_ns,
                            outcome: Some(grpc::execution_outcome::Outcome::Completed(
                                grpc::ExecutionCompleted { error_text: None },
                            )),
                        };
                        let resp = grpc::WaitResponse {
                            state: Some(if wait_missing {
                                grpc::wait_response::State::MissingCell(oc)
                            } else {
                                grpc::wait_response::State::LiveCell(oc)
                            }),
                        };
                        let mut hdrs = vec![];
                        if let Some(v) = buffered_hdr {
                            hdrs.push((grpc::RESULT_BUFFERED_FOR_NS_METADATA, v));
                        }
                        return Ok(grpc_ok_response(
                            vec![grpc_frame(&resp.encode_to_vec())],
                            hdrs,
                        ));
                    }
                    Ok(grpc_ok_response(vec![grpc_frame(&[])], vec![]))
                }
            });

            let provider = GrpcCodeModeSessionProvider::with_transport(transport);
            let opts = CodeModeSessionOptions {
                output_truncation: if tc.output_truncation == "server" {
                    CodeModeOutputTruncation::Server
                } else {
                    CodeModeOutputTruncation::Client
                },
                ..CodeModeSessionOptions::default()
            };
            let session = rt
                .block_on(async { provider.open_session(opts).await })
                .map_err(|e| e.to_string())?;
            let delegate = Arc::new(NoopCodeModeSessionDelegate);
            let make_req = || ExecuteRequest {
                tool_call_id: "tc-1".to_string(),
                enabled_tools: tc.tools.clone(),
                namespace_instructions: tc.namespace_instructions.clone(),
                source: "text(1)".to_string(),
                yield_time_ms: Some(1000),
                max_output_tokens: tc.max_output_tokens,
            };

            let exec1 = rt.block_on(async {
                let started = session.execute(make_req(), delegate.clone(), None).await?;
                let cid = started.cell_id.clone();
                let resp = started.initial_response().await?;
                Ok::<_, String>((cid, resp))
            });

            let out = match exec1 {
                Err(e) => {
                    let _ = rt.block_on(async { session.shutdown().await });
                    json!({"ok": false, "err": e, "seen_execs": *seen_exec_reqs.lock().unwrap()})
                }
                Ok((cid, resp)) => {
                    if tc.run_twice {
                        let _ = rt.block_on(async {
                            if let Ok(s2) = session.execute(make_req(), delegate.clone(), None).await {
                                let _ = s2.initial_response().await;
                            }
                        });
                    }
                    let wait_res = rt.block_on(async {
                        session
                            .wait(
                                WaitRequest {
                                    cell_id: cid.clone(),
                                    yield_time_ms: 5000,
                                    max_output_tokens: tc.max_output_tokens,
                                },
                                None,
                            )
                            .await
                    });
                    let _ = rt.block_on(async { session.shutdown().await });
                    let wait_json = match wait_res {
                        Ok(wo) => json!({
                            "ok": true,
                            "is_live": matches!(wo, WaitOutcome::LiveCell(_)),
                            "buffered_ns": wo.result_buffered_for().map(|d| d.as_nanos() as u64),
                            "host_dur_ns": wo.code_mode_host_duration().map(|d| d.as_nanos() as u64),
                        }),
                        Err(e) => json!({"ok": false, "err": e}),
                    };
                    json!({
                        "ok": true,
                        "cell_id": cid.as_str(),
                        "host_dur_ns": resp.code_mode_host_duration().map(|d| d.as_nanos() as u64),
                        "seen_execs": *seen_exec_reqs.lock().unwrap(),
                        "seen_wait_budget": *seen_wait_budget.lock().unwrap(),
                        "wait": wait_json,
                    })
                }
            };
            Ok(out.to_string())
        }
        _ => Err(format!("unknown op {op}")),
    }
}

fn main() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .expect("tokio runtime");
    let mut input = String::new();
    std::io::stdin().read_to_string(&mut input).unwrap();
    for line in input.lines() {
        if line.is_empty() {
            continue;
        }
        let (op, arg) = line.split_once(' ').unwrap_or((line, ""));
        match handle(&rt, op, arg) {
            Ok(v) => println!("{v}"),
            Err(_) => println!("!"),
        }
    }
}
