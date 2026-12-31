"""Offline Rust/Blood comparison for request methods, headers and bodies."""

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


methods = ["", "GET", "pOsT", "PROPFIND", "BAD NAME", "GET\nX", "X/Y", "é", "MiXeD-Extension-Method"]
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
        for method in (0..=127u8).map(|b| char::from(b).to_string())
            .chain(METHODS.map(String::from)) {
            let parsed = Method::from_bytes(method.as_bytes()).ok();
            println!("{}",serde_json::json!(parsed.as_ref().map(Method::as_str)));
        }
        // Rust validates these before a HeaderMap can reach RequestBuilder::headers.
        for byte in 0..=127u8 {
            println!("{}", http::HeaderName::from_bytes(&[byte]).is_ok());
        }
        for byte in 0..=255u8 {
            println!("{}", http::HeaderValue::from_bytes(&[byte]).is_ok());
        }
        let client = TransportClient { inner:reqwest::Client::builder().no_proxy().build().unwrap() };
        for url in URLS {
            use http_body_util::BodyExt;
            let input = futures::stream::iter([Ok::<_,std::io::Error>(vec![0u8,255]),Ok(vec![42])]);
            let mut req = RequestBuilder::direct(&client,Method::POST,url)
                .body("replace").body_stream(input).request.unwrap().build(&client).unwrap();
            let replay = req.try_clone().is_some();
            let mut body = req.body_mut().take().unwrap();
            let mut chunks = Vec::new();
            while let Some(frame) = futures::executor::block_on(body.frame()) {
                chunks.push(frame.unwrap().into_data().unwrap().to_vec());
            }
            println!("{}",serde_json::json!([req.url().as_str(),replay,chunks]));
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
builder = builder[: builder.index("    pub async fn send")] + "}\n"
rust = rust.replace("BUILDER", builder).replace("URLS", json.dumps(urls)).replace("METHODS", json.dumps(methods, ensure_ascii=False))
driver = r"""
namespace codex_http_client
@derive(std.Json)
struct Payload { query: str }
struct Chunks { step: u64 }
impl codex_http_client.request_draft.UploadSource for Chunks {
    fn poll_upload(mut s: Self) -> codex_http_client.request_draft.UploadFrame {
        s.step += 1
        if s.step > 2 { return .End }
        let chunk = std.bytes.Bytes.new()
        if s.step == 1 { chunk.push_bytes([0u8,255u8]) } else { chunk.push_bytes([42u8]) }
        .Data(move chunk)
    }
    fn wait_upload(s: Self) {}
    fn release_upload(move s: Self) { assert s.step == 3 }
}
fn field(name: str, value: str) -> codex_http_client.redirect.Header {
    codex_http_client.redirect.Header { name:name.clone(), value:std.bytes.of_str(value), sensitive:false }
}
pub fn main() needs { std.sys.Stdio } fails { std.Malformed, std.sys.IoError } {
    let client = codex_http_client.request_draft.HttpClient.from_parts(.Routed { protected:true },true,[])
    let target = std.url.parse("https://example.com")?
    let methods: Vec<str> = METHODS
    for i in 0..128+methods.len() {
        let method = ""
        if i < 128 { std.text.push_scalar(mut method,i.to_u32()) }
        else { method = methods[i-128].clone() }
        let builder = codex_http_client.request_draft.HttpClient.new().request(method,target.clone())
        let result = codex_http_client.request_draft.RequestBuilder.send(move builder,
            { move built, logging => built.request.method.clone() },
            { move draft, move defaults, logging => assert false; "" })
        if result is .Ok(value) {
            let w = std.json.Writer.new()
            w.value(value)
            std.sys.Stdio.write_out("${std.json.Writer.finish(move w)}\n")?
        } else {
            assert result is .Err(.InvalidMethod)
            std.sys.Stdio.write_out("null\n")?
        }
    }
    for i in 0..384u64 {
        let h = field("x-test","a")
        if i < 128 {
            h.name = ""
            std.text.push_scalar(mut h.name,i.to_u32())
        } else { h.value = [(i-128).to_u8()] }
        let b = codex_http_client.request_draft.RequestBuilder.headers(client.get(target.clone()),[move h])
        let result = codex_http_client.request_draft.RequestBuilder.send(move b,
            { move built, logging => false },
            { move draft, move defaults, logging => true })
        assert result is .Ok(true) || result is .Err(.InvalidHeader)
        std.sys.Stdio.write_out(if result is .Ok(true) { "true\n" } else { "false\n" })?
    }
    for url in URLS {
        let b = codex_http_client.request_draft.HttpClient.new().post(std.url.parse(url)?)
        b.draft.body(std.bytes.of_str("replace"))
        let stream = codex_http_client.request_draft.RequestBuilder.body_stream(move b,Chunks { step:0 })
        let .Ok(row) = codex_http_client.request_draft.StreamingRequest.send(move stream,
            { move req, move u, logging =>
                assert req.request.body is .None
                let w = std.json.Writer.new()
                w.begin_array()
                w.value(req.request.url.text)
                w.value(!req.has_streaming_body())
                w.begin_array()
                loop {
                    let .Data(chunk) = u.poll() else { break }
                    w.value(std.bytes.Bytes.into_vec(move chunk))
                }
                codex_http_client.request_draft.Upload.close(move u)
                w.end_array()
                w.end_array()
                std.json.Writer.finish(move w)
            },
            { move req, move u, move defaults, logging => codex_http_client.request_draft.Upload.close(move u); "" }
        ) else { assert false; return }
        std.sys.Stdio.write_out("$row\n")?
        for i in 0..12 {
            let builder = codex_http_client.request_draft.HttpClient.new().post(std.url.parse(url)?)
            if i == 1 { builder = codex_http_client.request_draft.RequestBuilder.header(move builder,"Authorization",std.bytes.of_str("Bearer appended"),false) }
            if i == 2 || i == 3 {
                builder = codex_http_client.request_draft.RequestBuilder.header(move builder,"Authorization",std.bytes.of_str("first"),false)
                let h: Vec<codex_http_client.redirect.Header> = [field("authorization","Bearer replacement"),field("Content-Type","application/custom+json")]
                if i == 3 { h.push(field("Authorization","second")) }
                builder = codex_http_client.request_draft.RequestBuilder.headers(move builder,move h)
                builder = codex_http_client.request_draft.RequestBuilder.header(move builder,"authorization",std.bytes.of_str("last"),false)
            }
            if i == 4 { builder = codex_http_client.request_draft.RequestBuilder.header(move builder,"content-type",std.bytes.of_str("custom"),false); builder = codex_http_client.request_draft.RequestBuilder.headers(move builder,[]) }
            if i == 5 { builder = codex_http_client.request_draft.RequestBuilder.json(move builder,true) }
            if i == 6 { builder = codex_http_client.request_draft.RequestBuilder.bearer_auth(move builder,"token") }
            if i == 7 {
                builder = codex_http_client.request_draft.RequestBuilder.query(move builder,[codex_http_client.request_draft.Param {key:"a b",value:"猫+~"},codex_http_client.request_draft.Param {key:"a b",value:"&=%"}])
            }
            if i == 8 { builder = codex_http_client.request_draft.RequestBuilder.query(move builder,[]) }
            if i == 9 { builder = codex_http_client.request_draft.RequestBuilder.header(move builder,"bad name",std.bytes.of_str("a"),false); builder = codex_http_client.request_draft.RequestBuilder.json(move builder,true) }
            if i == 10 { builder = codex_http_client.request_draft.RequestBuilder.bearer_auth(move builder,"bad\nvalue") }
            if i == 11 { builder = codex_http_client.request_draft.RequestBuilder.same_origin_redirects_only(move builder) }
            builder = codex_http_client.request_draft.RequestBuilder.json(move builder,Payload {query:"test"})
            builder = codex_http_client.request_draft.RequestBuilder.timeout(move builder,7000000000)
            builder = codex_http_client.request_draft.RequestBuilder.version(move builder,"HTTP/2.0")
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
""".replace("URLS", json.dumps(urls)).replace("METHODS", json.dumps(methods, ensure_ascii=False))

with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    shutil.copyfile(root / "Cargo.lock", stage / "Cargo.lock")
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
bytes="1"
futures="0.3"
http-body-util="0.1"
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
    assert len(expected) == 128 + len(methods) + 384 + len(urls) * 13
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        assert json.loads(a) == json.loads(b), (i, a, b)
    print(f"{128+len(methods)} methods, 384 routed header cases, {len(urls)*12} buffered drafts and {len(urls)} streaming uploads matched Rust and reqwest")
