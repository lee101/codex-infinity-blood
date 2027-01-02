use std::io::{Read, Write};
use std::net::TcpListener;
use std::thread;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use codex_http_client::HttpClientBuilder;
use codex_plugin_archive_verification::{
    ArchiveVerificationFailure, BundleDownloadError, PluginArchiveVerification,
    PluginInstallTelemetry, PluginReleaseId, RemotePluginArchiveDownload, SigningKeyCache,
};
use http::HeaderMap;
use http::header::{HeaderName, HeaderValue};
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Deserialize)]
struct VerifyInput {
    download: Value,
    archive_base64: String,
    scope: String,
    #[serde(default)]
    headers: Vec<(String, String)>,
    #[serde(default)]
    status: u16,
    #[serde(default)]
    redirect_to: Option<String>,
    #[serde(default)]
    keys_body: String,
}

#[derive(Deserialize)]
struct TelemetryInput {
    kind: String,
    #[serde(default)]
    verification: Option<String>,
    #[serde(default)]
    scope: Option<String>,
    #[serde(default)]
    reason: Option<String>,
    #[serde(default)]
    release_id: Option<String>,
    #[serde(default)]
    failure: Option<String>,
    #[serde(default)]
    requested: Option<String>,
    #[serde(default)]
    catalog: Option<String>,
}

fn parse_bundle_err(s: &str) -> BundleDownloadError {
    match s {
        "unsigned_blocked" => BundleDownloadError::UnsignedBlocked,
        "signature_rejected" => BundleDownloadError::SignatureRejected,
        "invalid_metadata" => BundleDownloadError::InvalidMetadata,
        _ => BundleDownloadError::UrlUnavailable,
    }
}

fn parse_failure(s: &str) -> ArchiveVerificationFailure {
    match s {
        "malformed_metadata" => ArchiveVerificationFailure::MalformedMetadata,
        "unsupported_archive_algorithm" => ArchiveVerificationFailure::UnsupportedArchiveAlgorithm,
        "digest_mismatch" => ArchiveVerificationFailure::DigestMismatch,
        "digest_computation_failed" => ArchiveVerificationFailure::DigestComputationFailed,
        "authentication_required" => ArchiveVerificationFailure::AuthenticationRequired,
        "signing_keys_unavailable" => ArchiveVerificationFailure::SigningKeysUnavailable,
        "invalid_signing_keys_response" => ArchiveVerificationFailure::InvalidSigningKeysResponse,
        "unknown_signing_key" => ArchiveVerificationFailure::UnknownSigningKey,
        "unsupported_key_purpose" => ArchiveVerificationFailure::UnsupportedKeyPurpose,
        "unsupported_key_algorithm" => ArchiveVerificationFailure::UnsupportedKeyAlgorithm,
        "invalid_public_key" => ArchiveVerificationFailure::InvalidPublicKey,
        _ => ArchiveVerificationFailure::SignatureMismatch,
    }
}

fn spawn_one_shot_http(status: u16, body: String, redirect_location: Option<String>) -> (String, thread::JoinHandle<()>) {
    let listener = TcpListener::bind("127.0.0.1:0").expect("bind loopback");
    let addr = listener.local_addr().expect("local_addr");
    let handle = thread::spawn(move || {
        // Set a short accept timeout so unused servers (when verification fails before fetch) exit promptly.
        let _ = listener.set_nonblocking(false);
        if let Ok((mut stream, _)) = listener.accept() {
            let mut buf = [0u8; 4096];
            let _ = stream.read(&mut buf);
            let reason = match status {
                200 => "OK",
                307 => "Temporary Redirect",
                403 => "Forbidden",
                503 => "Service Unavailable",
                _ => "Error",
            };
            let mut resp = format!(
                "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n",
                body.len()
            );
            if let Some(loc) = redirect_location {
                resp.push_str(&format!("Location: {loc}\r\n"));
            }
            resp.push_str("\r\n");
            let _ = stream.write_all(resp.as_bytes());
            let _ = stream.write_all(body.as_bytes());
            let _ = stream.flush();
        }
    });
    (format!("http://127.0.0.1:{}", addr.port()), handle)
}

fn handle(rt: &tokio::runtime::Runtime, op: &str, arg: &str) -> Result<String, String> {
    match op {
        "decode_download" => {
            let dl: RemotePluginArchiveDownload =
                serde_json::from_str(arg).map_err(|e| e.to_string())?;
            let persisted = serde_json::to_value(&dl).map_err(|e| e.to_string())?;
            let release_id = dl
                .release_id()
                .map(|id| serde_json::to_value(id).unwrap())
                .unwrap_or(Value::Null);
            let dbg = format!("{dl:?}");
            let redacts_url = match &dl.bundle_download_url {
                Some(u) if !u.is_empty() => !dbg.contains(u),
                _ => true,
            };
            Ok(json!({
                "bundle_download_url": dl.bundle_download_url,
                "bundle_size_bytes": dl.bundle_size_bytes,
                "bundle_download_error": dl.bundle_download_error.map(|e| e.as_str()),
                "release_id": release_id,
                "persisted": persisted,
                "redacts_url": redacts_url,
            })
            .to_string())
        }
        "verify_live" => {
            let inp: VerifyInput = serde_json::from_str(arg).map_err(|e| e.to_string())?;
            let dl: RemotePluginArchiveDownload =
                serde_json::from_value(inp.download).map_err(|e| e.to_string())?;
            let archive = STANDARD
                .decode(&inp.archive_base64)
                .map_err(|e| e.to_string())?;

            let mut target_guard = None;
            let redirect_loc = if let Some(ref target_body) = inp.redirect_to {
                let (target_url, th) = spawn_one_shot_http(200, target_body.clone(), None);
                target_guard = Some((target_url.clone(), th));
                Some(format!("{target_url}/ps/plugins/signing-keys"))
            } else {
                None
            };

            let status = if inp.status == 0 { 200 } else { inp.status };
            let (base_url, server_handle) = if status != 200 || !inp.keys_body.is_empty() || redirect_loc.is_some() {
                let (u, h) = spawn_one_shot_http(status, inp.keys_body.clone(), redirect_loc);
                (u, Some(h))
            } else {
                (String::new(), None)
            };

            let mut header_map = HeaderMap::new();
            for (k, v) in &inp.headers {
                if let (Ok(hn), Ok(hv)) = (
                    HeaderName::from_bytes(k.as_bytes()),
                    HeaderValue::from_str(v),
                ) {
                    header_map.insert(hn, hv);
                }
            }

            let cache = SigningKeyCache::default();
            let scope: &'static str = match inp.scope.as_str() {
                "eval" => "eval",
                _ => "marketplace",
            };

            let result = rt.block_on(async {
                dl.verify(archive.clone(), scope, &base_url, &cache, move |url| {
                    let headers = header_map.clone();
                    async move {
                        let client = HttpClientBuilder::new()
                            .build_direct()
                            .map_err(|_| ArchiveVerificationFailure::SigningKeysUnavailable)?;
                        Ok((client.get(url), headers))
                    }
                })
                .await
            });

            // Poke unaccepted one-shot listeners on loopback so threads exit cleanly
            if let Some(h) = server_handle {
                if let Some(port_str) = base_url.rsplit(':').next() {
                    if let Ok(port) = port_str.parse::<u16>() {
                        let _ = std::net::TcpStream::connect(("127.0.0.1", port));
                    }
                }
                let _ = h.join();
            }
            if let Some((turl, th)) = target_guard {
                if let Some(port_str) = turl.rsplit(':').next() {
                    if let Ok(port) = port_str.parse::<u16>() {
                        let _ = std::net::TcpStream::connect(("127.0.0.1", port));
                    }
                }
                let _ = th.join();
            }

            let out = match result {
                Ok((returned_bytes, outcome)) => json!({
                    "ok": true,
                    "outcome": outcome.as_str(),
                    "bytes_match": returned_bytes == archive,
                }),
                Err(failure) => json!({
                    "ok": false,
                    "failure": failure.as_str(),
                    "message": failure.to_string(),
                }),
            };
            Ok(out.to_string())
        }
        "install_telemetry" => {
            let inp: TelemetryInput = serde_json::from_str(arg).map_err(|e| e.to_string())?;
            let rid: Option<PluginReleaseId> = inp
                .release_id
                .as_deref()
                .map(|s| serde_json::from_value(json!({"id": s})).unwrap())
                .and_then(|d: RemotePluginArchiveDownload| d.release_id().cloned());
            match inp.kind.as_str() {
                "installed" => {
                    let v = match inp.verification.as_deref() {
                        Some("verified") => PluginArchiveVerification::Verified,
                        _ => PluginArchiveVerification::NotRequired,
                    };
                    let mut t = PluginInstallTelemetry::installed(v);
                    let sc: Option<&'static str> = match inp.scope.as_deref() {
                        Some("marketplace") => Some("marketplace"),
                        Some("eval") => Some("eval"),
                        _ => None,
                    };
                    t = t.with_plugin_scope(sc);
                    Ok(serde_json::to_string(&t).unwrap())
                }
                "missing_download_url" => {
                    let r = inp.reason.as_deref().map(parse_bundle_err);
                    let t = PluginInstallTelemetry::missing_download_url(r, rid);
                    Ok(serde_json::to_string(&t).unwrap())
                }
                "archive_failed" => {
                    let f = parse_failure(inp.failure.as_deref().unwrap_or("signature_mismatch"));
                    let (err_type, reason, t) = PluginInstallTelemetry::archive_failed(f, rid);
                    Ok(json!({
                        "error_type": err_type,
                        "reason": reason,
                        "telemetry": serde_json::to_value(&t).unwrap(),
                    })
                    .to_string())
                }
                "remote_plugin_id" => {
                    let req = inp.requested.unwrap_or_default();
                    let out = PluginInstallTelemetry::remote_plugin_id(&req, inp.catalog.as_deref());
                    Ok(json!({ "id": out }).to_string())
                }
                _ => Err("unknown telemetry kind".to_string()),
            }
        }
        "failure_labels" => {
            let all = [
                ArchiveVerificationFailure::MalformedMetadata,
                ArchiveVerificationFailure::UnsupportedArchiveAlgorithm,
                ArchiveVerificationFailure::DigestMismatch,
                ArchiveVerificationFailure::DigestComputationFailed,
                ArchiveVerificationFailure::AuthenticationRequired,
                ArchiveVerificationFailure::SigningKeysUnavailable,
                ArchiveVerificationFailure::InvalidSigningKeysResponse,
                ArchiveVerificationFailure::UnknownSigningKey,
                ArchiveVerificationFailure::UnsupportedKeyPurpose,
                ArchiveVerificationFailure::UnsupportedKeyAlgorithm,
                ArchiveVerificationFailure::InvalidPublicKey,
                ArchiveVerificationFailure::SignatureMismatch,
            ];
            let rows: Vec<Value> = all
                .iter()
                .map(|f| json!({"code": f.as_str(), "msg": f.to_string()}))
                .collect();
            Ok(json!({
                "failures": rows,
                "bundle_errors": [
                    BundleDownloadError::UnsignedBlocked.as_str(),
                    BundleDownloadError::SignatureRejected.as_str(),
                    BundleDownloadError::InvalidMetadata.as_str(),
                    BundleDownloadError::UrlUnavailable.as_str(),
                ],
                "verifications": [
                    PluginArchiveVerification::Verified.as_str(),
                    PluginArchiveVerification::NotRequired.as_str(),
                ],
            })
            .to_string())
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
