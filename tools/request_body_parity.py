"""Run Codex request.rs and generated Blood on the same offline request matrix."""

import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from client_parity import stage_consumer

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
source = root / "http-client/src/request.rs"
generated = subprocess.check_output(
    [compiler, "request-body", source, root / "core/src/client.rs", "probe.body"]
)
if (
    generated.replace(
        b"namespace probe.body", b"namespace codex_http_client.request_body"
    )
    != Path("crates/codex_http_client/request_body.blood").read_bytes()
):
    raise SystemExit("stale request_body.blood")

rust = r"""
#![allow(dead_code)]
mod request;
use request::*;
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
fn main() {
    for index in 0..96 {
        let _subscriber = (index >= 48).then(|| tracing::subscriber::set_default(tracing_subscriber::registry()));
        let i = index % 48;
        let mut r = Request::new(http::Method::POST, "https://example.invalid/".into());
        r.timeout = Some(std::time::Duration::from_nanos(77));
        r.response_body_limit_bytes = Some(9);
        let mut b = EncodedJsonBody::encode("hello 猫").unwrap();
        if i%6 >= 4 { b = b.with_private_json(r#""secret""#.into()); }
        if i%6 == 3 || i%6 == 5 { b.omit_from_logs(); }
        r.body = match i%6 {
            0 => None,
            1 => Some(RequestBody::Raw(vec![0,255,1].into())),
            _ => Some(RequestBody::EncodedJson(b)),
        };
        if i/6%2 == 1 { r.compression = RequestCompression::Zstd; }
        if i/12%2 == 1 { r.headers.insert("content-type","custom".parse().unwrap()); }
        if i/24 == 1 { r.headers.insert("content-encoding","other".parse().unwrap()); }
        let preview = r.prepare_body_for_send();
        let borrowed = preview.as_ref().err().cloned().unwrap_or_default();
        let p = match r.into_prepared() {
            Ok(p) => p,
            Err(e) => { println!("{borrowed}|{e}"); continue; }
        };
        assert_eq!(p.method, http::Method::POST);
        assert_eq!(p.url, "https://example.invalid/");
        assert_eq!(p.timeout, Some(std::time::Duration::from_nanos(77)));
        assert_eq!(p.response_body_limit_bytes, Some(9));
        assert_eq!(p.compression, RequestCompression::None);
        assert_eq!(preview, p.prepare_body_for_send());
        let get = |k: &str| p.headers.get(k).map(|v|v.to_str().unwrap()).unwrap_or("");
        let wire = p.prepare_wire_body().unwrap().body;
        let trace = match &p.body {
            Some(RequestBody::EncodedJson(b)) => b.trace_bytes(),
            _ => wire.as_deref().unwrap_or_default(),
        };
        let retry = p.clone().into_prepared().unwrap();
        assert_eq!(wire,retry.prepare_wire_body().unwrap().body);
        let trace_changed = match &retry.body {
            Some(RequestBody::EncodedJson(b)) => b.trace_bytes() != trace,
            _ => false,
        };
        println!("{borrowed}|{}|{}|{}|{}|{}|{}|{trace_changed}", get("content-type"), get("content-encoding"),
            wire.is_some(),p.has_private_body(),hex(wire.as_deref().unwrap_or_default()),hex(trace));
    }
}
"""
probe = r"""
namespace consumer
fn get(headers: Vec<codex_http_client.request_body.Header>, name: str) -> str {
    let .Some(i) = codex_http_client.request_body.header(headers, name) else { return "" }
    std.text.from_utf8_slice(headers[i].value) ?? "invalid"
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    for i in 0..8 {
        if codex_http_client.request_body.should_compress(i%2==1, i/2%2==1, i>=4) != (i==7) {
            fail std.sys.io(.Invalid, "compression gate")
        }
    }
    let .Ok(traced) = codex_http_client.request_body.into_prepared(codex_http_client.request_body.encode("hello"), [], .Zstd, true) else {
        fail std.sys.io(.Invalid, "trace preparation")
    }
    if std.enc.hex_str(traced.body.trace_bytes()) != "2268656c6c6f22" {
        fail std.sys.io(.Invalid, "trace did not retain uncompressed JSON")
    }
    for index in 0..96 {
        let i = index % 48
        let b = codex_http_client.request_body.encode("hello 猫")
        if i%6 >= 4 { b = codex_http_client.request_body.with_private_json(move b, "\"secret\"") }
        if i%6 == 3 || i%6 == 5 { b.omit_from_logs() }
        if i%6 == 0 { b = codex_http_client.request_body.absent() }
        if i%6 == 1 { b = codex_http_client.request_body.raw([0,255,1]) }
        let headers = Vec.new<codex_http_client.request_body.Header>()
        if i/12%2 == 1 { headers.push(codex_http_client.request_body.Header { name: "Content-Type", value: std.bytes.of_str("custom") }) }
        if i/24 == 1 { headers.push(codex_http_client.request_body.Header { name: "Content-Encoding", value: std.bytes.of_str("other") }) }
        let c = codex_http_client.request_body.responses_request_compression(i/6%2==1, true, true)
        let req = codex_http_client.transport.Request.new("POST","https://example.invalid/")
        req.timeout_ns = .Some(77)
        req.response_body_limit_bytes = .Some(9)
        req.body = move b
        req.headers = move headers
        req.compression = c
        let preview = req.prepare_body_for_send()
        let borrowed = ""
        if preview is .Err(err) { borrowed = err.clone() }
        let result = codex_http_client.transport.Request.into_prepared(move req,index >= 48)
        if result is .Err(err) { std.sys.Stdio.write_out("$borrowed|$err\n")?; continue }
        let .Ok(p) = move result else { fail std.sys.io(.Invalid, "prepare") }
        assert p.method == "POST" && p.url == "https://example.invalid/"
        assert p.timeout_ns == .Some(77) && p.response_body_limit_bytes == .Some(9)
        assert p.compression == .None
        if preview is .Ok(value) {
            let .Ok(replay) = p.prepare_body_for_send() else { fail std.sys.io(.Invalid, "preview") }
            assert replay.body.as_bytes().eq(value.body.as_bytes())
            assert replay.headers.len() == value.headers.len()
            for j in 0..value.headers.len() {
                assert replay.headers[j].name == value.headers[j].name
                assert replay.headers[j].value == value.headers[j].value
            }
        } else { assert p.prepare_body_for_send() is .Err(_) }
        let typ = get(p.headers, "content-type")
        let enc = get(p.headers, "content-encoding")
        let wire = std.enc.hex_str(p.body.as_bytes())
        let trace = std.enc.hex_str(p.body.trace_bytes())
        let present = p.body.present()
        let private = p.body.has_private_body()
        let .Ok(again) = codex_http_client.transport.Request.into_prepared(move p) else { fail std.sys.io(.Invalid, "retry") }
        if std.enc.hex_str(again.body.as_bytes()) != wire { fail std.sys.io(.Invalid, "changed retry") }
        let changed = std.enc.hex_str(again.body.trace_bytes()) != trace
        std.sys.Stdio.write_out("$borrowed|$typ|$enc|$present|$private|$wire|$trace|$changed\n")?
    }
}
"""


def normalize(line):
    fields = line.split("|")
    if len(fields) == 8 and fields[2] == "zstd":
        fields.append(fields[5] == fields[6])
        for j in (5, 6):
            if j == 5 or fields[j] == line.split("|")[5]:
                fields[j] = subprocess.check_output(
                    ["zstd", "-qdc"], input=bytes.fromhex(fields[j])
                ).hex()
    return fields


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    consumer = stage_consumer(stage, executable=True)
    (consumer / "main.blood").write_text(probe)
    subprocess.run([blood, "build", "-o", "probe"], cwd=consumer, check=True)
    actual = subprocess.check_output([consumer / "probe"], text=True).splitlines()
    lock = (root / "Cargo.lock").read_text()
    (stage / "Cargo.lock").write_text(lock)
    packages = tomllib.loads(lock)["package"]
    manifest = (
        '[package]\nname="oracle"\nversion="0.0.0"\nedition="2024"\n[dependencies]\n'
    )
    for name in ["http", "bytes", "serde", "serde_json", "tracing", "zstd"]:
        versions = [p["version"] for p in packages if p["name"] == name]
        version = max(
            versions, key=lambda v: tuple(map(int, v.split("+")[0].split(".")))
        )
        manifest += f'{name}="={version}"\n'
    manifest += 'tracing-subscriber={version="0.3",default-features=false,features=["registry"]}\n'
    (stage / "Cargo.toml").write_text(manifest)
    (stage / "src").mkdir()
    (stage / "src/request.rs").write_bytes(source.read_bytes())
    (stage / "src/main.rs").write_text(rust)
    expected = subprocess.check_output(
        ["cargo", "run", "--quiet", "--offline"], cwd=stage, text=True
    ).splitlines()
    assert len(expected) == len(actual) == 96
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        assert normalize(a) == normalize(b), (i, a, b)
    print("96 request cases matched Rust, 8 compression decisions passed")
