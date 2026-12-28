"""Compare the original HTTP cookie modules and native Blood using synthetic headers."""

import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
src = root / "http-client/src"
fresh = subprocess.check_output(
    [compiler, "cookies", src, "codex_http_client.cookies"]
)
if fresh != Path("crates/codex_http_client/cookies.blood").read_bytes():
    raise SystemExit("Stale HTTP cookie translation")
packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]


def version(name, prefix):
    [v] = [
        p["version"]
        for p in packages
        if p["name"] == name and p["version"].startswith(prefix)
    ]
    return v


cases = []


def case(headers, target="https://HOST/api/ws", origin="wss://HOST/api/ws"):
    host = f"case{len(cases)}.chatgpt.com"
    cases.append([origin.replace("HOST", host), target.replace("HOST", host), *headers])


for name in [
    "__oailb",
    "__cflb",
    "__cf_bm",
    "__cfruid",
    "__cfseq",
    "__cfwaitingroom",
    "_cfuvid",
    "cf_clearance",
    "cf_ob_info",
    "cf_use_ob",
    "cf_chl_x",
    "cf_chl_",
    "session",
    "auth",
    "__OAILB",
    "__cf_bm_fake",
]:
    for attr in [
        "",
        "; Path=/api; Secure",
        "; Path=/other",
        "; Domain=unrelated.example",
        "; Max-Age=0",
        "; Max-Age=3600",
        "; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
    ]:
        case([name + "=demo" + attr])
for target in [
    "https://HOST/api/ws?x=1",
    "wss://HOST/api/ws",
    "https://HOST:443/api/ws",
    "https://HOST:444/api/ws",
    "http://HOST/api/ws",
    "ws://HOST/api/ws",
    "https://other.chatgpt.com/api/ws",
    "https://HOST/api/other",
    "https://HOST/api/ws/",
    "https://HOST.evil/api/ws",
    "https://api.openai.com/api/ws",
]:
    case(
        [
            "__oailb=parent; Path=/api; Secure",
            "__cflb=second; Path=/; Secure",
            "session=deny",
        ],
        target,
    )
for bad in [
    "https://evilchatgpt.com/api/ws",
    "https://chatgpt.com.evil/api/ws",
    "https://api.openai.com/api/ws",
    "http://HOST/api/ws",
    "ws://HOST/api/ws",
]:
    case(["__oailb=no"], bad, bad)
for name in ["__oailb", "__cflb"]:
    case([name + "=first", name + "=second"])
    case([name + "=new", "__cf_bm=keep", "auth=ignored"])
    case([name + "=a=b=c; HttpOnly; Secure"])
    case([name + "=one; Path=/api/", "session=ignored"])

rust = r"""
mod chatgpt_hosts;
mod chatgpt_cloudflare_cookies;
mod chatgpt_routing_affinity;
use chatgpt_cloudflare_cookies::ChatGptCookieStore;
use chatgpt_routing_affinity::ChatGptRoutingAffinity;
use http::{HeaderMap,HeaderValue,Uri,header::SET_COOKIE};
pub struct HttpClientFactory(ChatGptCookieStore);
impl HttpClientFactory {
    fn chatgpt_cookie_store(&self)->Option<&ChatGptCookieStore>{ Some(&self.0) }
}
fn show(value:Option<HeaderValue>)->String{
    match value{
        None=>String::new(),
        Some(v)=>{assert!(v.is_sensitive());v.to_str().unwrap().to_owned()}
    }
}
fn main(){
    let cases:Vec<Vec<String>>=serde_json::from_reader(std::io::stdin()).unwrap();
    let existing=HeaderValue::from_static("__oailb=old; owner=keep; __cflb=old");
    let factory=HttpClientFactory(ChatGptCookieStore::new(vec![HeaderValue::from_static("configured=local")]));
    for row in cases{
        let origin:Uri=row[0].parse().unwrap();
        let target:Uri=row[1].parse().unwrap();
        let mut headers=HeaderMap::new();
        for h in &row[2..]{headers.append(SET_COOKIE,HeaderValue::from_str(h).unwrap());}
        factory.store_chatgpt_response_cookies(&origin,&headers);
        let pin=ChatGptRoutingAffinity::from_response(&origin,&headers);
        let fields=[
            show(factory.chatgpt_cookie_header(&target)),
            show(pin.as_ref().and_then(|p|p.cookie_header(&target))),
            show(pin.as_ref().and_then(|p|p.merge_cookie_header(&target,Some(&existing)))),
        ];
        println!("{}",serde_json::to_string(&fields).unwrap());
    }
}
"""
driver = r"""
namespace codex_http_client
priv fn show_cookie(value: Option<codex_http_client.redirect.Header>) -> str {
    let .Some(h) = value else { return "" }
    assert h.sensitive
    h.value.to_str() ?? "invalid"
}
pub fn main() fails { std.sys.IoError, std.Malformed, std.json.Bad } {
    provide { std.sys.Host } {
        let cases = std.json.decode<Vec<Vec<str>>>(std.sys.Stdio.read_all_bytes(1048576)?.to_str()?)?
        let jar = codex_http_client.cookies.Infrastructure.new()?
        let now = std.sys.Clock.wall().ns / 1000000000
        for row in cases {
            let headers = Vec.new<str>()
            for i in 2..row.len() { headers.push(row[i].clone()) }
            jar.store(row[0],headers,now)
            let fields = Vec.new<str>()
            fields.push(show_cookie(jar.header(row[1],["configured=local"],now)))
            if codex_http_client.cookies.RoutingPin.capture(row[0],headers,now)? is .Some(pin) {
                fields.push(show_cookie(pin.header(row[1],.None,now)))
                fields.push(show_cookie(pin.header(row[1],.Some("__oailb=old; owner=keep; __cflb=old"),now)))
            } else { fields.push(""); fields.push("") }
            std.sys.Stdio.write_out("${std.json.encode(fields)}\n")?
        }
    }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    for module in [
        "chatgpt_hosts",
        "chatgpt_cloudflare_cookies",
        "chatgpt_routing_affinity",
    ]:
        shutil.copyfile(src / (module + ".rs"), stage / "src" / (module + ".rs"))
    (stage / "src/main.rs").write_text("#![allow(dead_code)]\n" + rust)
    (stage / "Cargo.toml").write_text(f"""[package]
name="cookie-oracle"
version="0.0.0"
edition="2024"
[dependencies]
reqwest={{version="={version("reqwest", "0.12.")}",default-features=false,features=["cookies"]}}
http="={version("http", "1.")}"
url="={version("url", "2.")}"
serde_json="1"
""")
    for file in ["cookies.blood", "redirect.blood"]:
        shutil.copyfile("crates/codex_http_client/" + file, stage / file)
    (stage / "hosts.blood").write_bytes(
        subprocess.check_output(
            [compiler, "endpoints", src, "codex_http_client.hosts"]
        )
    )
    (stage / "main.blood").write_text(driver)
    dep = next(
        line
        for line in Path("crates/codex_http_client/package.blood").read_text().splitlines()
        if 'name: "http"' in line
    )
    grants = (
        Path("workspace.blood")
        .read_text()
        .split("    grants:", 1)[1]
        .split("    toolchain:", 1)[0]
    )
    (stage / "package.blood").write_text(
        'Package { name: "codex_http_client", entry: "codex_http_client.main", deps: ['
        + dep
        + "], grants:"
        + grants
        + "}\n"
    )
    subprocess.run([blood, "pkg", "lock", "--offline"], cwd=stage, check=True)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)

    def run(command):
        data = subprocess.check_output(
            command, cwd=stage, input=json.dumps(cases).encode()
        ).splitlines()
        return [[sorted(v.split("; ")) for v in json.loads(line)] for line in data]

    actual = run(["./probe"])
    expected = run(["cargo", "run", "--offline", "--quiet"])
    for i, (row, a, b) in enumerate(zip(cases, actual, expected, strict=True)):
        if a != b:
            raise SystemExit(f"Mismatch {i}: {row} Blood {a} Rust {b}")
    print(
        f"{len(cases)} synthetic cookie cases matched Rust for shared, pinned and merged headers"
    )
