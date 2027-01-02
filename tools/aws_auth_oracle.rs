use codex_aws_auth::*;
use serde_json::{Value, json};
use std::time::{Duration, UNIX_EPOCH};

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "discover" => {
            let rt = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap();
            match rt.block_on(discover_aws_profiles()) {
                Ok(profiles) => json!(
                    profiles
                        .into_iter()
                        .map(|p| json!({"name": p.name, "region": p.region}))
                        .collect::<Vec<_>>()
                ),
                Err(_) => json!("err"),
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
            let creds = aws_credential_types::Credentials::new(ak, sk, tok, None, "parity");
            let identity = creds.into();
            let signable_headers: Vec<(&str, &str)> = headers
                .iter()
                .map(|(k, v)| (k.as_str(), v.as_str()))
                .collect();
            let req = aws_sigv4::http_request::SignableRequest::new(
                method.as_str(),
                url.as_str(),
                signable_headers.into_iter(),
                aws_sigv4::http_request::SignableBody::Bytes(&body),
            )
            .unwrap();
            let params = aws_sigv4::sign::v4::SigningParams::builder()
                .identity(&identity)
                .region(&region)
                .name(&service)
                .time(UNIX_EPOCH + Duration::from_secs(unix_secs))
                .settings(aws_sigv4::http_request::SigningSettings::default())
                .build()
                .unwrap();
            let (instructions, _sig) =
                aws_sigv4::http_request::sign(req, &params.into())
                    .unwrap()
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
