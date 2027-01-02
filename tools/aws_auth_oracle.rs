use codex_aws_auth::*;
use serde_json::{Value, json};
use std::time::{Duration, UNIX_EPOCH};

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    Ok(match op {
        "discover" => match rt.block_on(discover_aws_profiles()) {
            Ok(profiles) => json!(
                profiles
                    .into_iter()
                    .map(|p| json!({"name": p.name, "region": p.region}))
                    .collect::<Vec<_>>()
            ),
            Err(_) => {
                return Err(serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidData,
                    "discover failed",
                )));
            }
        },
        "validate_profile" => {
            let (profile, region): (String, String) = serde_json::from_str(data)?;
            let factory = codex_http_client::HttpClientFactory::new(
                codex_http_client::OutboundProxyPolicy::ReqwestDefault,
            );
            match rt.block_on(validate_aws_profile(&profile, &region, factory)) {
                Ok(()) => json!("ok"),
                Err(_) => {
                    return Err(serde_json::Error::io(std::io::Error::new(
                        std::io::ErrorKind::InvalidData,
                        "validate failed",
                    )));
                }
            }
        }
        "load_config" => {
            let (mode, profile, region, service): (
                String,
                Option<String>,
                Option<String>,
                String,
            ) = serde_json::from_str(data)?;
            let factory = codex_http_client::HttpClientFactory::new(
                codex_http_client::OutboundProxyPolicy::ReqwestDefault,
            );
            let cfg = AwsAuthConfig {
                profile,
                region,
                service,
            };
            let res = match mode.as_str() {
                "profile" => rt.block_on(AwsAuthContext::load_profile(cfg, factory)),
                "keys" => rt.block_on(AwsAuthContext::load_with_access_keys(
                    cfg,
                    AwsAccessKeys {
                        access_key_id: "AKIAIOSFODNN7EXAMPLE".to_string(),
                        secret_access_key: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY".to_string(),
                        session_token: None,
                    },
                    factory,
                )),
                _ => rt.block_on(AwsAuthContext::load(cfg, factory)),
            };
            match res {
                Ok(ctx) => json!([ctx.region(), ctx.service()]),
                Err(_) => {
                    return Err(serde_json::Error::io(std::io::Error::new(
                        std::io::ErrorKind::InvalidData,
                        "load failed",
                    )));
                }
            }
        }
        "sign" => {
            let (ak, sk, tok, region, service, method, url, headers, body, unix_secs): (
                String,
                String,
                Option<String>,
                String,
                String,
                String,
                String,
                Vec<(String, String)>,
                Vec<u8>,
                u64,
            ) = serde_json::from_str(data)?;
            if service.trim().is_empty() || region.trim().is_empty() {
                return Err(serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidInput,
                    "empty service or region",
                )));
            }
            let parsed_method = method.parse::<http::Method>().map_err(|_| {
                serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidInput,
                    "invalid method",
                ))
            })?;
            let _ = url::Url::parse(&url).map_err(|_| {
                serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidInput,
                    "invalid url",
                ))
            })?;
            let mut hmap = http::HeaderMap::new();
            for (k, v) in &headers {
                let name = http::header::HeaderName::from_bytes(k.as_bytes()).map_err(|_| {
                    serde_json::Error::io(std::io::Error::new(
                        std::io::ErrorKind::InvalidInput,
                        "invalid header name",
                    ))
                })?;
                let val = http::header::HeaderValue::from_str(v).map_err(|_| {
                    serde_json::Error::io(std::io::Error::new(
                        std::io::ErrorKind::InvalidInput,
                        "invalid header value",
                    ))
                })?;
                hmap.append(name, val);
            }
            let creds = aws_credential_types::Credentials::new(ak, sk, tok, None, "parity");
            let identity = creds.into();
            let signable_headers: Vec<(&str, &str)> = hmap
                .iter()
                .map(|(k, v)| (k.as_str(), v.to_str().unwrap()))
                .collect();
            let req = aws_sigv4::http_request::SignableRequest::new(
                parsed_method.as_str(),
                url.as_str(),
                signable_headers.into_iter(),
                aws_sigv4::http_request::SignableBody::Bytes(&body),
            )
            .map_err(|_| {
                serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidInput,
                    "signable request failed",
                ))
            })?;
            let params = aws_sigv4::sign::v4::SigningParams::builder()
                .identity(&identity)
                .region(&region)
                .name(&service)
                .time(UNIX_EPOCH + Duration::from_secs(unix_secs))
                .settings(aws_sigv4::http_request::SigningSettings::default())
                .build()
                .map_err(|_| {
                    serde_json::Error::io(std::io::Error::new(
                        std::io::ErrorKind::InvalidInput,
                        "signing params failed",
                    ))
                })?;
            let (instructions, _sig) = aws_sigv4::http_request::sign(req, &params.into())
                .map_err(|_| {
                    serde_json::Error::io(std::io::Error::new(
                        std::io::ErrorKind::InvalidInput,
                        "signing failed",
                    ))
                })?
                .into_parts();
            let mut auth: Option<String> = None;
            let mut amz_date: Option<String> = None;
            let mut sec_tok: Option<String> = None;
            for (k, v) in instructions.headers() {
                let kl = k.to_ascii_lowercase();
                if kl == "authorization" {
                    auth = Some(v.to_string());
                } else if kl == "x-amz-date" {
                    amz_date = Some(v.to_string());
                } else if kl == "x-amz-security-token" {
                    sec_tok = Some(v.to_string());
                }
            }
            json!([auth, amz_date, sec_tok])
        }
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
