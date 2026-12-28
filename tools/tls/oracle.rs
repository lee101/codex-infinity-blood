#![allow(dead_code)]
use client::TransportClient;
use rcgen::{CertifiedKey, generate_simple_self_signed};
use rustls::pki_types::PrivateKeyDer;
use std::error::Error;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::TcpListener;
use std::process::{Command, Stdio};
use std::sync::{Arc, mpsc};
use std::thread;
use std::time::{Duration, Instant};
mod tls_backend_fallback;
mod client {
    #[derive(Clone)]
    pub struct TransportClient(pub reqwest::Client);
    impl TransportClient {
        pub fn new(c: reqwest::Client, _: super::RequestLogging, _: http::HeaderMap) -> Self {
            Self(c)
        }
    }
}
enum RequestLogging {
    Enabled,
}
include!("route.rs");
include!("server.rs");

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let (url, trusted, requests, _) = spawn_successful_tls_fallback_server().unwrap();
    let url = url.replace("/mcp", "/certificate/expired/mcp");
    let native = reqwest::Client::builder()
        .no_proxy()
        .use_native_tls()
        .min_tls_version(reqwest::tls::Version::TLS_1_2)
        .max_tls_version(reqwest::tls::Version::TLS_1_2)
        .timeout(Duration::from_secs(5))
        .build()
        .unwrap();
    let err = native
        .post(&url)
        .body("mcp-initialize")
        .send()
        .await
        .unwrap_err();
    assert!(
        tls_backend_fallback::should_retry_with_rustls(&err),
        "{err:?}"
    );
    let mut messages = vec![];
    let mut codes = vec![];
    let mut source = err.source();
    while let Some(e) = source {
        messages.push(e.to_string());
        codes.push(e.downcast_ref::<io::Error>().and_then(|v| v.raw_os_error()));
        source = e.source();
    }
    let mut p = Command::new("./probe")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut input = p.stdin.take().unwrap();
    let mut output = BufReader::new(p.stdout.take().unwrap());
    writeln!(
        input,
        "{}",
        serde_json::json!({"url":url,"messages":messages,"codes":codes,
        "connect":err.is_connect(),"timeout":err.is_timeout()})
    )
    .unwrap();
    for (expected, status) in [("mcp-initialize", 200), ("private-initialize", 307)] {
        let mut line = String::new();
        output.read_line(&mut line).unwrap();
        assert_eq!(line.trim(), format!("1 {expected}"));
        let body = line.trim().strip_prefix("1 ").unwrap().to_owned();
        let response = trusted
            .0
            .post(&url)
            .timeout(Duration::from_secs(5))
            .body(body)
            .send()
            .await
            .unwrap();
        assert_eq!(response.status().as_u16(), status);
        if status == 307 {
            assert_eq!(response.headers()[http::header::LOCATION], "/redirected");
        }
        assert_eq!(response.text().await.unwrap(), "ok");
        input
            .write_all(if status == 307 { b"2" } else { b"1" })
            .unwrap();
    }
    drop(input);
    assert!(p.wait().unwrap().success());
    assert_eq!(
        requests
            .recv_timeout(Duration::from_secs(5))
            .unwrap()
            .unwrap(),
        ["mcp-initialize", "private-initialize"]
    );
    println!("Native TLS alert, Blood replay, rustls trust and cache reuse passed on loopback");
}
