//! Compare provider policy, not just the serialized configuration.
use codex_model_provider_info::*;
use serde_json::{Value, json};
use std::collections::HashMap;

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "inspect" => {
            let p: ModelProviderInfo = serde_json::from_str(data)?;
            let gateway = p.gateway_oauth.as_ref().map(|g| {
                json!([
                    g.gateway_sso(),
                    g.openai_delivery(),
                    g.forwards_credentials(),
                    g.rejects_redirects(),
                    g.uses_credential_export(),
                    g.requires_gateway_origin()
                ])
            });
            let headers = p.build_header_map().unwrap();
            let headers: HashMap<_, _> = headers
                .iter()
                .map(|(n, v)| (n.as_str(), v.to_str().unwrap()))
                .collect();
            json!([
                p,
                p.validate().err(),
                p.api_key()
                    .map_err(|e| e.to_string())
                    .unwrap_or_else(|e| Some(e)),
                p.is_openai(),
                p.is_deepseek(),
                p.is_amazon_bedrock(),
                p.is_amazon_bedrock_runtime(),
                p.is_gcp(),
                p.uses_openai_actor_authorization(),
                p.supports_codex_backend_routes(),
                p.has_command_auth(),
                p.supports_cyber_access_programs("openai"),
                p.supports_cyber_access_programs("other"),
                p.stream_max_retries(),
                p.request_max_retries(),
                p.stream_idle_timeout().as_millis(),
                p.websocket_connect_timeout().as_millis(),
                gateway,
                headers
            ])
        }
        "builtins" => json!(built_in_model_providers(serde_json::from_str(data)?)),
        "merge" => match merge_configured_model_providers(
            built_in_model_providers(None),
            serde_json::from_str(data)?,
        ) {
            Ok(providers) => json!(providers),
            Err(e) => json!(e),
        },
        "transport" => {
            let (mode, region): (
                Option<codex_protocol::auth::AuthMode>,
                Option<ResidencyRequirement>,
            ) = serde_json::from_str(data)?;
            set_managed_residency_requirement(region);
            let p = ModelProviderInfo::create_openai_provider(None)
                .to_api_provider(mode)
                .unwrap();
            let mut headers: Vec<_> = p
                .headers
                .iter()
                .map(|(n, v)| (n.as_str(), v.to_str().unwrap()))
                .collect();
            headers.sort();
            json!([
                p.name,
                p.base_url,
                headers,
                p.retry.max_attempts,
                p.retry.base_delay.as_millis(),
                p.retry.retry_429,
                p.retry.retry_5xx,
                p.retry.retry_transport,
                p.stream_idle_timeout.as_millis()
            ])
        }
        "delivery" => {
            let (delivery, token): (GatewayOAuthDelivery, String) = serde_json::from_str(data)?;
            match delivery.header(&token) {
                Ok((key, value)) => json!([key.as_str(), value.as_bytes(), value.is_sensitive()]),
                Err(e) => json!(e),
            }
        }
        "session" => json!(serde_json::from_str::<OAuthSessionConfig>(data)?),
        _ => panic!("unknown operation"),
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
