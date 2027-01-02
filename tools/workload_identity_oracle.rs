use codex_http_client::{DestinationPolicy, HttpClientFactory, NetworkPolicyController, OutboundProxyPolicy};
use codex_workload_identity::*;
use serde_json::{Value, json};
use std::io;
use std::path::PathBuf;
use url::Url;

fn err_tag(err: &WorkloadIdentityError) -> Value {
    let tag = match err {
        WorkloadIdentityError::Policy(d) => format!("policy:{d}"),
        WorkloadIdentityError::InvalidFederationRuleId => "invalid_federation_rule_id".into(),
        WorkloadIdentityError::AssertionFileMustBeAbsolute => "assertion_file_must_be_absolute".into(),
        WorkloadIdentityError::InvalidAssertion => "invalid_assertion".into(),
        WorkloadIdentityError::AssertionTooLarge => "assertion_too_large".into(),
        WorkloadIdentityError::InvalidSpiffeEndpoint => "invalid_spiffe_endpoint".into(),
        WorkloadIdentityError::InvalidSpiffeAudience => "invalid_spiffe_audience".into(),
        WorkloadIdentityError::InvalidSpiffeId => "invalid_spiffe_id".into(),
        WorkloadIdentityError::UnsupportedSpiffePlatform => "unsupported_spiffe_platform".into(),
        WorkloadIdentityError::SpiffeUnavailable => "spiffe_unavailable".into(),
        WorkloadIdentityError::SpiffeRejected(c) => format!("spiffe_rejected:{}", *c as i32),
        WorkloadIdentityError::AmbiguousSpiffeIdentity => "ambiguous_spiffe_identity".into(),
        WorkloadIdentityError::AssertionFile { .. } => "assertion_file".into(),
        WorkloadIdentityError::HttpClientConfiguration => "http_client_configuration".into(),
        WorkloadIdentityError::InvalidTokenUrl => "invalid_token_url".into(),
        WorkloadIdentityError::ExchangeUnavailable => "exchange_unavailable".into(),
        WorkloadIdentityError::ExchangeTlsFailure => "exchange_tls_failure".into(),
        WorkloadIdentityError::ExchangeRejected(code) => format!("exchange_rejected:{code}"),
        WorkloadIdentityError::InvalidExchangeResponse => "invalid_exchange_response".into(),
    };
    json!(["err", tag, err.is_transient(), err.to_string()])
}

fn grpc_code(n: u32) -> tonic::Code {
    tonic::Code::from_i32(n as i32)
}

fn run(rt: &tokio::runtime::Runtime, op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "config" => {
            let (rule_id, path, ctx): (String, String, Option<String>) = serde_json::from_str(data)?;
            match WorkloadIdentityConfig::new(rule_id, PathBuf::from(path), ctx) {
                Ok(_) => json!(["ok"]),
                Err(e) => err_tag(&e),
            }
        }
        "spiffe_api" => {
            let (endpoint, audience, spiffe_id): (String, String, Option<String>) =
                serde_json::from_str(data)?;
            match SpiffeWorkloadApi::new(&endpoint, audience, spiffe_id) {
                Ok(_) => json!(["ok"]),
                Err(e) => err_tag(&e),
            }
        }
        "token_url" => {
            let raw_url: String = serde_json::from_str(data)?;
            let url = match Url::parse(&raw_url) {
                Ok(u) => u,
                Err(_) => return Ok(json!(["parse_err"])),
            };
            let cfg = WorkloadIdentityConfig::new("rule_one".into(), PathBuf::from("/tmp/tok"), None).unwrap();
            let factory = HttpClientFactory::new(OutboundProxyPolicy::ReqwestDefault);
            match WorkloadIdentityExchange::new(cfg, url, factory) {
                Ok(_) => json!(["ok"]),
                Err(e) => err_tag(&e),
            }
        }
        "error_props" => {
            let (kind, arg): (String, u32) = serde_json::from_str(data)?;
            let err = match kind.as_str() {
                "invalid_rule" => WorkloadIdentityError::InvalidFederationRuleId,
                "rel_path" => WorkloadIdentityError::AssertionFileMustBeAbsolute,
                "invalid_assertion" => WorkloadIdentityError::InvalidAssertion,
                "too_large" => WorkloadIdentityError::AssertionTooLarge,
                "invalid_spiffe_endpoint" => WorkloadIdentityError::InvalidSpiffeEndpoint,
                "invalid_spiffe_audience" => WorkloadIdentityError::InvalidSpiffeAudience,
                "invalid_spiffe_id" => WorkloadIdentityError::InvalidSpiffeId,
                "unsupported_spiffe" => WorkloadIdentityError::UnsupportedSpiffePlatform,
                "spiffe_unavail" => WorkloadIdentityError::SpiffeUnavailable,
                "spiffe_rejected" => WorkloadIdentityError::SpiffeRejected(grpc_code(arg)),
                "ambiguous_spiffe" => WorkloadIdentityError::AmbiguousSpiffeIdentity,
                "file_not_found" => WorkloadIdentityError::AssertionFile {
                    path: PathBuf::from("/tmp/id.jwt"),
                    source: io::Error::from(io::ErrorKind::NotFound).into(),
                },
                "file_denied" => WorkloadIdentityError::AssertionFile {
                    path: PathBuf::from("/tmp/id.jwt"),
                    source: io::Error::from(io::ErrorKind::PermissionDenied).into(),
                },
                "file_other" => WorkloadIdentityError::AssertionFile {
                    path: PathBuf::from("/tmp/id.jwt"),
                    source: io::Error::from(io::ErrorKind::InvalidData).into(),
                },
                "http_cfg" => WorkloadIdentityError::HttpClientConfiguration,
                "invalid_url" => WorkloadIdentityError::InvalidTokenUrl,
                "exchange_unavail" => WorkloadIdentityError::ExchangeUnavailable,
                "exchange_tls" => WorkloadIdentityError::ExchangeTlsFailure,
                "exchange_rejected" => WorkloadIdentityError::ExchangeRejected(arg as u16),
                "invalid_response" => WorkloadIdentityError::InvalidExchangeResponse,
                _ => panic!("unknown error kind {kind}"),
            };
            json!([err.is_transient(), err.to_string()])
        }
        "exchange" => {
            let (token_url, assertion_path, ctx): (String, String, Option<String>) =
                serde_json::from_str(data)?;
            let cfg = WorkloadIdentityConfig::new("idpm_rule_one".into(), PathBuf::from(assertion_path), ctx).unwrap();
            let factory = HttpClientFactory::new(OutboundProxyPolicy::ReqwestDefault);
            let ex = WorkloadIdentityExchange::new(cfg, Url::parse(&token_url).unwrap(), factory).unwrap();
            match rt.block_on(ex.resolve()) {
                Ok(tok) => {
                    let meta = match &tok.metadata {
                        WorkloadIdentityMetadata::Chatgpt(m) => json!([
                            "chatgpt",
                            m.chatgpt_account_id,
                            m.chatgpt_account_user_id,
                            m.chatgpt_plan_type,
                            m.scope,
                            m.user_id,
                        ]),
                        WorkloadIdentityMetadata::Api(m) => json!([
                            "api",
                            m.api_organization_id,
                            m.api_project_id,
                            m.user_id,
                        ]),
                    };
                    json!(["ok", tok.access_token, tok.version(), meta])
                }
                Err(e) => err_tag(&e),
            }
        }
        "grant" => {
            let (
                token_url,
                assertion_path,
                workspace_id,
                wif_ep,
                platform_iss,
                broker_iss,
                broker_ep,
                partner_iss,
                managed,
            ): (String, String, String, String, String, String, String, String, bool) =
                serde_json::from_str(data)?;
            let make_factory = |is_managed: bool| {
                let f = HttpClientFactory::new(OutboundProxyPolicy::ReqwestDefault);
                if is_managed {
                    let c = NetworkPolicyController::default();
                    let p = c.policy();
                    c.publish(p.revision(), DestinationPolicy::Unrestricted);
                    f.with_network_policy(p)
                } else {
                    f
                }
            };
            let cfg = WorkloadIdentityConfig::new("idpm_rule_one".into(), PathBuf::from(assertion_path), None).unwrap();
            let ex = WorkloadIdentityExchange::new(cfg, Url::parse(&token_url).unwrap(), make_factory(managed)).unwrap();
            let broker_factory = make_factory(managed);
            let route = WorkloadGrantRoute {
                federation_rule_id: "idpm_rule_one".into(),
                workspace_id,
                wif_token_endpoint: wif_ep,
                platform_issuer: platform_iss,
                broker_issuer: broker_iss,
                broker_token_endpoint: broker_ep,
                partner_issuer: partner_iss,
            };
            match rt.block_on(ex.workload_grant(&route, &broker_factory)) {
                Ok(grant) => json!(["ok", format!("{grant:?}"), serde_json::to_value(grant).unwrap()]),
                Err(e) => err_tag(&e),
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
