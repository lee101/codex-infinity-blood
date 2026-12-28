"""Run Codex request.rs and generated Blood on the same offline request matrix."""

import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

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
    for i in 0..48 {
        let mut r = Request::new(http::Method::POST, String::new());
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
        let borrowed = r.prepare_body_for_send().err().unwrap_or_default();
        let p = match r.into_prepared() {
            Ok(p) => p,
            Err(e) => { println!("{borrowed}|{e}"); continue; }
        };
        let get = |k: &str| p.headers.get(k).map(|v|v.to_str().unwrap()).unwrap_or("");
        let wire = p.prepare_wire_body().unwrap().body;
        let trace = match &p.body {
            Some(RequestBody::EncodedJson(b)) => b.trace_bytes(),
            _ => wire.as_deref().unwrap_or_default(),
        };
        println!("{borrowed}|{}|{}|{}|{}|{}|{}", get("content-type"), get("content-encoding"),
            wire.is_some(),p.has_private_body(),hex(wire.as_deref().unwrap_or_default()),hex(trace));
        assert_eq!(wire,p.into_prepared().unwrap().prepare_wire_body().unwrap().body);
    }
}
"""
probe = r"""
namespace probe
fn get(headers: Vec<probe.body.Header>, name: str) -> str {
    let .Some(i) = probe.body.header(headers, name) else { return "" }
    std.text.from_utf8_slice(headers[i].value) ?? "invalid"
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    for i in 0..8 {
        if probe.body.should_compress(i%2==1, i/2%2==1, i>=4) != (i==7) {
            fail std.sys.io(.Invalid, "compression gate")
        }
    }
    let .Ok(traced) = probe.body.into_prepared(probe.body.encode("hello"), [], .Zstd, true) else {
        fail std.sys.io(.Invalid, "trace preparation")
    }
    if std.enc.hex_str(traced.body.trace_bytes()) != "2268656c6c6f22" {
        fail std.sys.io(.Invalid, "trace did not retain uncompressed JSON")
    }
    for i in 0..48 {
        let b = probe.body.encode("hello 猫")
        if i%6 >= 4 { b = probe.body.with_private_json(move b, "\"secret\"") }
        if i%6 == 3 || i%6 == 5 { b.omit_from_logs() }
        if i%6 == 0 { b = probe.body.absent() }
        if i%6 == 1 { b = probe.body.raw([0,255,1]) }
        let headers = Vec.new<probe.body.Header>()
        if i/12%2 == 1 { headers.push(probe.body.Header { name: "Content-Type", value: std.bytes.of_str("custom") }) }
        if i/24 == 1 { headers.push(probe.body.Header { name: "Content-Encoding", value: std.bytes.of_str("other") }) }
        let c = probe.body.responses_request_compression(i/6%2==1, true, true)
        let borrowed = ""
        if probe.body.prepare_body_for_send(b, headers, c) is .Err(err) { borrowed = err.clone() }
        let result = probe.body.into_prepared(move b, move headers, c, false)
        if result is .Err(err) { std.sys.Stdio.write_out("$borrowed|$err\n")?; continue }
        let .Ok(p) = move result else { fail std.sys.io(.Invalid, "prepare") }
        let typ = get(p.headers, "content-type")
        let enc = get(p.headers, "content-encoding")
        let wire = std.enc.hex_str(p.body.as_bytes())
        let trace = std.enc.hex_str(p.body.trace_bytes())
        std.sys.Stdio.write_out("$borrowed|$typ|$enc|${p.body.present()}|${p.body.has_private_body()}|$wire|$trace\n")?
        let probe.body.Prepared { body, headers: saved } = move p
        let .Ok(again) = probe.body.into_prepared(move body, move saved, .None, false) else { fail std.sys.io(.Invalid, "retry") }
        if std.enc.hex_str(again.body.as_bytes()) != wire { fail std.sys.io(.Invalid, "changed retry") }
    }
}
"""


def normalize(line):
    fields = line.split("|")
    if len(fields) == 7 and fields[2] == "zstd":
        for j in (5, 6):
            if j == 5 or fields[j] == line.split("|")[5]:
                fields[j] = subprocess.check_output(
                    ["zstd", "-qdc"], input=bytes.fromhex(fields[j])
                ).hex()
    return fields


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main" }\n'
    )
    (stage / "main.blood").write_text(probe)
    (stage / "body.blood").write_bytes(generated)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output([stage / "probe"], text=True).splitlines()
    packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]
    manifest = (
        '[package]\nname="oracle"\nversion="0.0.0"\nedition="2024"\n[dependencies]\n'
    )
    for name in ["http", "bytes", "serde", "serde_json", "tracing", "zstd"]:
        versions = [p["version"] for p in packages if p["name"] == name]
        version = max(
            versions, key=lambda v: tuple(map(int, v.split("+")[0].split(".")))
        )
        manifest += f'{name}="={version}"\n'
    (stage / "Cargo.toml").write_text(manifest)
    (stage / "src").mkdir()
    (stage / "src/request.rs").write_bytes(source.read_bytes())
    (stage / "src/main.rs").write_text(rust)
    expected = subprocess.check_output(
        ["cargo", "run", "--quiet", "--offline"], cwd=stage, text=True
    ).splitlines()
    assert len(expected) == len(actual) == 48
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        assert normalize(a) == normalize(b), (i, a, b)
    print("48 request cases matched Rust, 8 compression decisions passed")
