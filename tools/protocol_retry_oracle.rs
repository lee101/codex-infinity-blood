use codex_api::{ApiError, TransportError, map_api_error};
use codex_http_client::RetryAfter;
use codex_protocol::error::{CodexErr, CodexErrorDetails, UnexpectedResponseError};
use serde_json::{Value, json};
use std::time::Duration;

fn main() {
    let rows: Vec<Value> = serde_json::from_reader(std::io::stdin()).unwrap();
    for row in rows {
        let status = http::StatusCode::from_u16(row["status"].as_u64().unwrap() as u16).unwrap();
        let body = row["body"].as_str().unwrap().to_owned();
        let mut headers = http::HeaderMap::new();
        if let Some(value) = row["header"].as_str() {
            headers.insert("x-error-json", value.parse().unwrap());
        }
        let advice = row["advice"]
            .as_u64()
            .map(|s| RetryAfter::from_delay(Duration::from_secs(s)).unwrap());
        let kind = row["kind"].as_str().unwrap();
        let mut err = match kind {
            "http" => map_api_error(ApiError::Transport(TransportError::Http {
                status,
                body: Some(body),
                headers: Some(headers),
                url: None,
                retry_after: advice,
            })),
            "unexpected" => CodexErr::UnexpectedStatus(UnexpectedResponseError {
                status,
                body,
                user_message: None,
                url: None,
                cf_ray: None,
                request_id: None,
                identity_authorization_error: None,
                identity_error_code: None,
            }),
            "websocket" => map_api_error(ApiError::WebsocketMessageTooLarge),
            "capacity" => CodexErr::new(CodexErrorDetails::PolicyCapacityUnavailable),
            "filter" => CodexErr::new(CodexErrorDetails::ContentFilter),
            "overload" => CodexErr::ServerOverloaded,
            "quota" => CodexErr::QuotaExceeded,
            "tool" => CodexErr::new(CodexErrorDetails::ToolCollision("tool".into())),
            "timeout" => map_api_error(ApiError::Transport(TransportError::Timeout)),
            "limit" => map_api_error(ApiError::Transport(TransportError::RetryLimit)),
            _ => panic!("unknown case"),
        };
        if kind != "http"
            && let Some(a) = advice
        {
            err = err.with_retry_after(a);
        }
        let attempt = row["attempt"].as_u64().unwrap();
        let class = match err.retry_delay(attempt) {
            None => "terminal",
            Some(d) if d.is_zero() => "zero",
            Some(d) if d > Duration::from_secs(30) && d <= Duration::from_secs(60) => "server",
            Some(d) => {
                let base = 200u128 << (attempt - 1);
                assert!((base * 9 / 10..base * 11 / 10).contains(&d.as_millis()));
                "backoff"
            }
        };
        println!(
            "{}",
            json!([
                class,
                err.requires_http_fallback(),
                err.server_retry_delay().is_some()
            ])
        );
    }
}
