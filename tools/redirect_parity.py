"""Exercise the original reqwest redirect helpers and generated Blood offline."""

import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
source = root / "http-client/src/route_aware_redirect.rs"
generated = subprocess.check_output([compiler, "redirect", source, "probe"])
if (
    generated.replace(b"namespace probe", b"namespace codex_http_client.redirect")
    != Path("crates/codex_http_client/redirect.blood").read_bytes()
):
    raise SystemExit("stale redirect.blood")

fixtures = {
    "methods": ["POST", "HEAD", "PUT", "GET", "PATCH"],
    "locations": [
        "../next?q=1",
        "//example.com:443/x",
        "https://other.test/",
        "https://example.com:444/a",
        "http://example.com/a",
        "https://[::1]/",
        "https://[invalid",
        "#anchor",
    ],
    "names": [
        "authorization",
        "cookie",
        "cookie2",
        "proxy-authorization",
        "www-authenticate",
        "content-type",
        "content-encoding",
        "transfer-encoding",
        "content-length",
        "referer",
        "x-secret",
        "x-secret",
        "accept",
    ],
    "statuses": [200, 300, 301, 302, 303, 304, 307, 308, 400],
}
rust = r"""
mod policy;
use policy::*;
use reqwest::{Request,ResponseBuilderExt,Url};
use http::{Method,HeaderMap,HeaderValue,Version,StatusCode};
use std::time::Duration;
fn main(){
    let prev=Url::parse("https://user:pass@example.com:443/a/b?hidden#fragment").unwrap();
    println!("{}",MAX_REDIRECTS);
    for location in @locations@ {
        let response:reqwest::Response=http::Response::builder().url(prev.clone()).header("location",location).body("").unwrap().into();
        let Some(url)=redirect_url(&response) else {println!("invalid");continue};
        println!("{}",url);
        for status in @statuses@ {
            let status=StatusCode::from_u16(status).unwrap();
            println!("{}",is_redirect(status));
            for method in @methods@ {
                let method:Method=method.parse().unwrap();
                for replay in [false,true] {
                    for protect in [false,true] {
                        let mut h=HeaderMap::new();
                        for (i,key) in @names@.into_iter().enumerate(){
                            let mut v=HeaderValue::from_static("v");
                            v.set_sensitive(i==11);
                            h.append(key,v);
                        }
                        let mut r=Request::new(method.clone(),prev.clone());
                        *r.headers_mut()=h.clone();
                        *r.body_mut()=Some("body".into());
                        *r.version_mut()=Version::HTTP_2;
                        *r.timeout_mut()=Some(Duration::from_nanos(123));
                        let Some(mut req)=redirect_request(status,method.clone(),h,r.version(),r.timeout().copied(),replay.then_some(r),url.clone()) else{println!("none");continue};
                        assert_eq!(req.version(),Version::HTTP_2);
                        assert_eq!(req.timeout(),Some(&Duration::from_nanos(123)));
                        assert_eq!(req.url(),&url);
                        remove_sensitive_headers(req.headers_mut(),&prev,&url,protect);
                        insert_referer(req.headers_mut(),&prev,&url);
                        let mut fields:Vec<_>=req.headers().iter().map(|(k,v)|format!("{}={}:{}",k,v.to_str().unwrap(),v.is_sensitive())).collect();
                        fields.sort();
                        let body=req.body().map_or("",|b|std::str::from_utf8(b.as_bytes().unwrap()).unwrap());
                        println!("{}|{}|{}",req.method(),body,fields.join(","));
                    }
                }
            }
        }
    }
}
"""
probe = r"""
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError, std.Malformed } {
    let prev = std.url.parse("https://user:pass@example.com:443/a/b?hidden#fragment")?
    std.sys.Stdio.write_out("${max_redirects()}\n")?
    let names: Vec<str> = @names@
    let statuses: Vec<u64> = @statuses@
    for location in @locations@ {
        let .Some(url) = redirect_url(prev, location) else { std.sys.Stdio.write_out("invalid\n")?; continue }
        std.sys.Stdio.write_out("${url.text}\n")?
        for status in statuses {
            std.sys.Stdio.write_out("${is_redirect(status)}\n")?
            for method in @methods@ {
                for replay in [false,true] {
                    for protect in [false,true] {
                        let h = Vec.new<Header>()
                        for i in 0..names.len() {
                            h.push(Header { name: names[i].clone(), value: std.bytes.of_str("v"), sensitive: i == 11 })
                        }
                        let req = Request { method: method.clone(), url: std.url.parse(prev.text)?, headers: move h, version: "HTTP/2", timeout_ns: .Some(123), body: .Some(std.bytes.of_str("body")) }
                        let .Some(r) = redirect_request(status, move req, replay, std.url.parse(url.text)?) else { std.sys.Stdio.write_out("none\n")?; continue }
                        if r.version != "HTTP/2" || r.timeout_ns != .Some(123) || r.url != url { fail std.sys.io(.Invalid, "metadata") }
                        remove_sensitive_headers(mut r.headers, prev, url, protect)
                        insert_referer(mut r.headers, prev, url)
                        let fields = Vec.new<str>()
                        for v in r.headers {
                            let value = std.text.from_utf8_slice(v.value)?
                            fields.push("${v.name}=$value:${v.sensitive}")
                        }
                        fields.sort_by { a,b => a.cmp(b) }
                        let data = if r.body is .Some(b) { std.text.from_utf8_slice(b)?.clone() } else { "" }
                        let joined = ""
                        for f in fields { if !joined.is_empty() { joined.push(",") }; joined.push(f) }
                        std.sys.Stdio.write_out("${r.method}|$data|$joined\n")?
                    }
                }
            }
        }
    }
}
"""
for key, values in fixtures.items():
    rust = rust.replace(f"@{key}@", json.dumps(values))
    probe = probe.replace(f"@{key}@", json.dumps(values))
with tempfile.TemporaryDirectory() as temp:
    wd = Path(temp)
    (wd / "src").mkdir()
    (wd / "src/main.rs").write_text(rust)
    (wd / "src/policy.rs").write_bytes(source.read_bytes())
    packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]
    manifest = '[package]\nname="redirect-oracle"\nversion="0.0.0"\nedition="2024"\n[dependencies]\n'
    for name, prefix in [("http", "1."), ("reqwest", "0.12.")]:
        (version,) = [
            p["version"]
            for p in packages
            if p["name"] == name and p["version"].startswith(prefix)
        ]
        manifest += f'{name}={{version="={version}",default-features=false}}\n'
    (wd / "Cargo.toml").write_text(manifest)
    (wd / "main.blood").write_text(generated.decode() + probe)
    (wd / "package.blood").write_text('Package { name:"probe",entry:"probe.main" }\n')
    expected = subprocess.check_output(
        [
            "cargo",
            "run",
            "--quiet",
            "--offline",
            "--target-dir",
            Path("target/redirect").resolve(),
        ],
        cwd=wd,
        text=True,
    ).splitlines()
    subprocess.run([blood, "build", "-o", "probe"], cwd=wd, check=True)
    actual = subprocess.check_output(["./probe"], cwd=wd, text=True).splitlines()
    assert len(expected) == 1332
    for i, (want, got) in enumerate(zip(expected, actual, strict=True)):
        assert want == got, (i, want, got)
    print(f"{len(actual)} redirect observations matched Rust")
