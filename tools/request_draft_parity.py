"""Offline Rust/Blood comparison for the buffered HTTP RequestBuilder."""

import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
source = root / "http-client/src"
fresh = subprocess.check_output(
    [compiler, "request-draft", source, "codex_http_client.request_draft"]
)
assert fresh == Path("crates/codex_http_client/request_draft.blood").read_bytes(), "stale request draft"
packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]


def version(name, prefix):
    [value] = [
        p["version"]
        for p in packages
        if p["name"] == name and p["version"].startswith(prefix)
    ]
    return value


urls = [
    "https://example.com/path",
    "https://user:p%40ss@example.com/path",
    "https://:%E2%98%83@example.com/path",
    "https://%FF:password@example.com/path",
    "https://user:%FF@example.com/path",
    "https://user@example.com/path?existing=1#frag",
    "https://user+a:pass%3Aword@example.com/path?",
    "https://example.com:8443/path?old=a%20b#part",
]
# The original request draft and builder run against a real reqwest client.
# Stand-ins for connection routing are never used to open a socket.
rust = r"""
#![allow(dead_code,unused_imports)]
mod request_draft;
struct RouteAwareClientPool;
impl RouteAwareClientPool { fn protects_sensitive_headers(&self)->bool {true} }
#[derive(Debug)]
enum HttpError { Request(reqwest::Error), Build(String) }
struct HttpResponse;
mod client {
    #[derive(Clone)]
    pub struct TransportClient { pub inner:reqwest::Client }
    pub enum HttpClientBackend { Direct(TransportClient), Routed(std::sync::Arc<super::RouteAwareClientPool>) }
}
mod builder {
BUILDER
    pub fn compare() {
        let client = TransportClient { inner:reqwest::Client::builder().no_proxy().build().unwrap() };
        for url in URLS {
            for i in 0..12 {
                let mut r = RequestBuilder::direct(&client,Method::POST,url);
                r = match i {
                    0 => r,
                    1 => r.header(AUTHORIZATION,"Bearer appended"),
                    2 | 3 => {
                        let mut headers=HeaderMap::new();
                        headers.append(AUTHORIZATION,HeaderValue::from_static("Bearer replacement"));
                        headers.append(CONTENT_TYPE,HeaderValue::from_static("application/custom+json"));
                        if i==3 { headers.append(AUTHORIZATION,HeaderValue::from_static("second")); }
                        r.header(AUTHORIZATION,"first").headers(headers).header(AUTHORIZATION,"last")
                    }
                    4 => r.header(CONTENT_TYPE,"custom").headers(HeaderMap::new()),
                    5 => r.json(&true),
                    6 => r.bearer_auth("token"),
                    7 => r.query(&[("a b","猫+~"),("a b","&=%")]),
                    8 => r.query(&Vec::<(String,String)>::new()),
                    9 => r.header("bad name","a").json(&true),
                    10 => r.bearer_auth("bad\nvalue"),
                    _ => r.same_origin_redirects_only(),
                };
                let r = r.json(&serde_json::json!({"query":"test"})).timeout(Duration::from_secs(7)).version(http::Version::HTTP_2);
                let Ok(d) = r.request else {println!("null");continue};
                let req = d.build(&client).unwrap();
                let fields = ["authorization","content-type"].map(|key|req.headers().get_all(key).iter().map(|v|(v.to_str().unwrap(),v.is_sensitive())).collect::<Vec<_>>());
                println!("{}",serde_json::json!([req.url().as_str(),req.method().as_str(),format!("{:?}",req.version()),req.timeout().unwrap().as_nanos(),req.body().unwrap().as_bytes().unwrap(),fields]));
            }
        }
    }
}
fn main(){builder::compare();}
"""
builder = (source / "request_builder.rs").read_text()
builder = builder[: builder.index("    /// Sets a streaming body")] + "}\n"
builder = builder.replace("use bytes::Bytes;", "").replace(
    "use futures::TryStream;", ""
)
rust = rust.replace("BUILDER", builder).replace("URLS", json.dumps(urls))
driver = r"""
namespace codex_http_client
@derive(std.Json)
struct Payload { query: str }
fn field(name: str, value: str) -> codex_http_client.redirect.Header {
    codex_http_client.redirect.Header { name:name.clone(), value:std.bytes.of_str(value), sensitive:false }
}
pub fn main() needs { std.sys.Stdio } fails { std.Malformed, std.sys.IoError } {
    for url in URLS {
        for i in 0..12 {
            let builder = codex_http_client.request_draft.HttpClient.new().post(std.url.parse(url)?)
            if i == 1 { builder.draft.header("Authorization",std.bytes.of_str("Bearer appended"),false) }
            if i == 2 || i == 3 {
                builder.draft.header("Authorization",std.bytes.of_str("first"),false)
                let h: Vec<codex_http_client.redirect.Header> = [field("authorization","Bearer replacement"),field("Content-Type","application/custom+json")]
                if i == 3 { h.push(field("Authorization","second")) }
                builder.draft.headers(move h)
                builder.draft.header("authorization",std.bytes.of_str("last"),false)
            }
            if i == 4 { builder.draft.header("content-type",std.bytes.of_str("custom"),false); builder.draft.headers([]) }
            if i == 5 { builder.draft.json(true) }
            if i == 6 { builder.draft.bearer_auth("token") }
            if i == 7 {
                builder.draft.query([codex_http_client.request_draft.Param {key:"a b",value:"猫+~"},codex_http_client.request_draft.Param {key:"a b",value:"&=%"}])
            }
            if i == 8 { builder.draft.query([]) }
            if i == 9 { builder.draft.header("bad name",std.bytes.of_str("a"),false); builder.draft.json(true) }
            if i == 10 { builder.draft.bearer_auth("bad\nvalue") }
            if i == 11 { builder.draft.same_origin_redirects_only() }
            builder.draft.json(Payload {query:"test"})
            builder.draft.timeout(7000000000)
            builder.draft.version("HTTP/2.0")
            let .Ok(.Some(built)) = codex_http_client.request_draft.RequestBuilder.send(move builder,
                { move request, logging => Option<codex_http_client.request_draft.Built>.Some(move request) },
                { move draft, move defaults, logging => .None }) else { std.sys.Stdio.write_out("null\n")?; continue }
            let r = built.request
            let w = std.json.Writer.new()
            w.begin_array()
            w.value(r.url.text)
            w.value(r.method)
            w.value(r.version)
            w.value(r.timeout_ns ?? 0)
            w.value(r.body ?? [])
            w.begin_array()
            for key in ["authorization","content-type"] {
                w.begin_array()
                for h in r.headers {
                    if h.name == key {
                        w.begin_array()
                        w.value(std.text.from_utf8_slice(h.value)?)
                        w.value(h.sensitive)
                        w.end_array()
                    }
                }
                w.end_array()
            }
            w.end_array()
            w.end_array()
            std.sys.Stdio.write_out("${std.json.Writer.finish(move w)}\n")?
        }
    }
}
""".replace("URLS", json.dumps(urls))

with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    shutil.copyfile(source / "request_draft.rs", stage / "src/request_draft.rs")
    (stage / "src/main.rs").write_text(rust)
    (stage / "Cargo.toml").write_text(f"""[package]
name="draft-oracle"
version="0.0.0"
edition="2024"
[dependencies]
reqwest={{version="={version("reqwest", "0.12.")}",default-features=false,features=["json","stream"]}}
http="={version("http", "1.")}"
serde="1"
serde_json="1"
serde_urlencoded="0.7"
""")
    for module in ["request_draft", "provider_headers", "redirect"]:
        shutil.copyfile("crates/codex_http_client/" + module + ".blood", stage / (module + ".blood"))
    (stage / "package.blood").write_text(
        'Package { name: "codex_http_client", version: "0.1.0", entry: "codex_http_client.main" }'
    )
    (stage / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output(["./probe"], cwd=stage).splitlines()
    expected = subprocess.check_output(
        ["cargo", "run", "--offline", "--quiet"], cwd=stage
    ).splitlines()
    assert len(expected) == len(urls) * 12
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        assert json.loads(a) == json.loads(b), (i, a, b)
    print(f"{len(expected)} buffered draft constructions matched Rust and reqwest")
