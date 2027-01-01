//! Exercise the upstream client modules without a live HTTP server.
#![allow(dead_code)]
extern crate self as codex_http_client;

mod provider;
mod retry;
mod sse;
mod telemetry;

use http::{HeaderMap, Method, StatusCode};
use provider::{Provider, RetryConfig};
use retry::{RetryOn, RetryOperation, RetryPolicy};
use std::time::Duration;

pub enum RequestCompression {
    None,
}
pub struct Request {
    method: Method,
    url: String,
    headers: HeaderMap,
    body: Option<()>,
    compression: RequestCompression,
    timeout: Option<Duration>,
    response_body_limit_bytes: Option<u64>,
}

#[derive(Clone, Copy)]
pub struct RetryAfter(tokio::time::Instant);
impl RetryAfter {
    fn remaining_delay(self) -> Duration {
        self.0
            .saturating_duration_since(tokio::time::Instant::now())
    }
    fn deadline(self) -> tokio::time::Instant {
        self.0
    }
}

#[derive(Debug)]
pub enum TransportError {
    Http { status: StatusCode },
    Timeout,
    Connection(()),
    Network(()),
    Build(()),
    RetryLimit,
    Policy(()),
    ResponseTooLarge {},
}
impl TransportError {
    fn retry_after(&self) -> Option<RetryAfter> {
        None
    }
}
pub enum StreamError {
    Stream(String),
    Timeout,
}
impl std::fmt::Display for StreamError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Stream(e) => write!(f, "stream failed: {e}"),
            Self::Timeout => f.write_str("timeout"),
        }
    }
}
pub type ByteStream =
    std::pin::Pin<Box<dyn futures::Stream<Item = Result<Vec<u8>, String>> + Send>>;

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let mut p = Provider {
        name: "AzUrE".into(),
        base_url: String::new(),
        query_params: Some([("version".into(), "2025".into())].into()),
        headers: HeaderMap::new(),
        retry: RetryConfig {
            max_attempts: 2,
            base_delay: Duration::ZERO,
            retry_429: true,
            retry_5xx: true,
            retry_transport: true,
        },
        stream_idle_timeout: Duration::from_secs(1),
    };
    for input in std::io::stdin().lines() {
        let line = input.unwrap();
        let (kind, value) = line.split_once('\t').unwrap();
        match kind {
            "provider" => {
                let (base, path) = value.split_once('\t').unwrap();
                p.base_url = base.into();
                let request = p.build_request(Method::GET, path);
                let ws = p.websocket_url_for_path(path).ok().map(String::from);
                println!("{}", serde_json::json!([request.url, ws]));
            }
            "retry" => {
                let status = value.parse::<u16>().unwrap();
                let e = match status {
                    0 => TransportError::Timeout,
                    1 => TransportError::Connection(()),
                    2 => TransportError::Network(()),
                    3 => TransportError::Build(()),
                    4 => TransportError::RetryLimit,
                    5 => TransportError::Policy(()),
                    6 => TransportError::ResponseTooLarge {},
                    _ => TransportError::Http {
                        status: StatusCode::from_u16(status).unwrap(),
                    },
                };
                let mut results = vec![];
                for flags in 0..8 {
                    let policy = RetryOn {
                        retry_429: flags & 1 != 0,
                        retry_5xx: flags & 2 != 0,
                        retry_transport: flags & 4 != 0,
                    };
                    for attempt in 0..3 {
                        results.push(policy.should_retry(&e, attempt, 2));
                    }
                }
                println!("{}", serde_json::json!(results));
            }
            "events" | "bytes" => {
                let chunks: Vec<Vec<u8>> = if kind == "events" {
                    let parts: Vec<String> = serde_json::from_str(value).unwrap();
                    parts.into_iter().map(String::into_bytes).collect()
                } else {
                    serde_json::from_str(value).unwrap()
                };
                let source = futures::stream::iter(chunks.into_iter().map(Ok));
                let (tx, mut rx) = tokio::sync::mpsc::channel(1);
                sse::sse_stream(Box::pin(source), Duration::from_secs(5), tx);
                let mut events = vec![];
                let mut valid = true;
                while let Some(event) = rx.recv().await {
                    match event {
                        Ok(data) => events.push(data),
                        Err(StreamError::Stream(e)) if kind == "bytes" && e.starts_with("UTF8 error:") => {
                            valid = false;
                        }
                        Err(StreamError::Stream(e)) => {
                            assert_eq!(e, "stream closed before completion")
                        }
                        Err(StreamError::Timeout) => panic!("unexpected timeout"),
                    }
                }
                if kind == "bytes" {
                    println!("{}", serde_json::json!([valid, events]));
                } else {
                    println!("{}", serde_json::json!(events));
                }
            }
            _ => unreachable!(),
        }
    }
    let calls = std::cell::Cell::new(0);
    let result = retry::run_with_retry(
        p.retry.to_policy(),
        || {
            calls.set(calls.get() + 1);
            p.build_request(Method::GET, "responses")
        },
        |_, attempt| async move {
            if attempt < 2 {
                Err(TransportError::Network(()))
            } else {
                Ok(attempt)
            }
        },
    )
    .await
    .unwrap();
    assert_eq!((result, calls.get()), (2, 3));
}
