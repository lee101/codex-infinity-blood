"""Compare generated destination checks against Codex and its locked url crate, offline."""

import json
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
src = root / "http-client/src"
policy = (src / "openai_endpoints.rs").read_text()
generated = subprocess.check_output(
    [compiler, "endpoints", src, "codex_infinity_blood.hosts"], text=True
)
if not Path("routes.blood").read_text().endswith(generated):
    raise SystemExit("Stale generated endpoint policy")
packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]
[version] = [
    p["version"]
    for p in packages
    if p["name"] == "url" and p["version"].startswith("2.")
]
cases = re.findall(r'"(https?://[^"]+)"', policy)
cases += [
    "",
    "not a url",
    "file:///tmp/example",
    "data:,a",
    "https://",
    "https:///api.openai.com/a",
    "https://api.openai.com:65536",
    "https://api.openai.com:abc",
    "http://[::1",
    "https://foo%00.bar",
    "https://api.openai.com\\host/path",
    " \thTTps://API.OPENAI.COM/a/../b\n",
    "https://api.openai.com/%2e%2e/b",
    "https://api.openai.com/a b?q=hi there",
    "https://api.openai.com/猫",
    "https://api.openai.com/#",
    "https://api.openai.com/?x=1#bad",
    "https://user:pass@api.openai.com/",
    "https://api.openai.com@other.test/",
]
hosts = [
    "api.openai.com",
    "openai.com",
    "other.openai.org",
    "openai.org",
    "notopenai.com",
    "mtls.api.openai.com",
    "sg.api.openai.com",
    "openai-staging.com",
    "api.openai-staging.com",
    "chatgpt.com",
    "demo.chatgpt.com",
    "chatgpt-staging.com",
    "prod.chatgpt-staging.com",
    "chat.openai.com",
    "foo.chat.openai.com",
    "example.org",
    "API.OPENAI.COM",
    "api.openai.com.",
    "api.openai.com..",
    "chatgpt.com...",
    "api%2eopenai.com",
    "api.openai.com.evil.test",
    "api。openai.com",
    "ＡＰＩ.openai.com",
    "é.chatgpt.com",
    "xn--.chatgpt.com",
    "xn--a.chatgpt.com",
    "xn--9ca.chatgpt.com",
    "xn--abc-.chatgpt.com",
    "xn--bcher-kva.chatgpt.com",
    "xn--.example.org",
    "xn--a.example.org",
    "localhost",
    "LOCALHOST",
    "localhost.",
    "127.0.0.1",
    "127.1",
    "127.255.1.2",
    "127.0.0.1.example",
    "127.invalid",
    "[::1]",
    "[::ffff:127.0.0.1]",
    "[0:0:0:0:0:0:0:1]",
    "0x7f000001",
    "2130706433",
    "0177.1",
    "128.0.0.1",
    "[::]",
]
for host in hosts:
    for scheme in ("https", "http", "ws", "ftp"):
        for port in ("", ":", ":443", ":80", ":8443"):
            cases.append(f"{scheme}://{host}{port}/v1")
    for user in ("@", ":@", "user@", "user:secret@", "user@@"):
        cases.append(f"https://{user}{host}/")
cases = list(dict.fromkeys(cases))
oracle = r"""
use url::{Url,Host};
extern crate url as reqwest;
mod chatgpt_hosts;
use chatgpt_hosts::is_allowed_chatgpt_host;
mod openai_endpoints;
fn main(){
    let cases:Vec<String>=serde_json::from_reader(std::io::stdin()).unwrap();
    for value in cases{
        let endpoint=validate_endpoint_url(&value,"endpoint").map(|url|url.to_string()).unwrap_or_else(|e|e);
        let secure=validate_https_endpoint_url(&value,"endpoint").map(|url|url.to_string()).unwrap_or_else(|e|e);
        let class=format!("{:?}",openai_endpoints::classify_openai_api_url(&value));
        let allowed=openai_endpoints::is_openai_api_url(&value);
        let trusted=validate_https_endpoint_url(&value,"endpoint").ok().filter(|_|allowed).map(|url|url.to_string());
        println!("{}",serde_json::json!([class,endpoint,secure,allowed,trusted]));
    }
}
"""
probe = r"""
namespace probe
priv fn result(r: Result<std.url.Url,str>) -> str {
    match r { .Ok(url) => url.text.clone(), .Err(e) => e.clone() }
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError, std.Malformed, std.json.Bad } {
    let cases = std.json.decode<Vec<str>>(std.sys.Stdio.read_all_bytes(16777216)?.to_str()?)?
    for value in cases {
        let class = std.json.encode(codex_infinity_blood.hosts.classify_openai_api_url(value))
        let endpoint = std.json.encode(result(codex_infinity_blood.hosts.validate_endpoint_url(value,"endpoint")))
        let secure = std.json.encode(result(codex_infinity_blood.hosts.validate_https_endpoint_url(value,"endpoint")))
        let allowed = codex_infinity_blood.hosts.is_openai_api_url(value)
        let trusted = std.json.encode(codex_infinity_blood.hosts.trusted_api_url(value))
        std.sys.Stdio.write_out("[$class,$endpoint,$secure,$allowed,$trusted]\n")?
    }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    for name in ["openai_endpoints.rs", "chatgpt_hosts.rs"]:
        (stage / "src" / name).write_bytes((src / name).read_bytes())
    validators = (
        "pub fn validate_endpoint_url"
        + (src / "lib.rs").read_text().split("pub fn validate_endpoint_url", 1)[1]
    )
    (stage / "src/main.rs").write_text(oracle + validators)
    (stage / "Cargo.toml").write_text(
        f'[package]\nname="endpoint-oracle"\nversion="0.1.0"\nedition="2024"\n[dependencies]\nurl="={version}"\nserde_json="1"\n'
    )
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main" }\n'
    )
    (stage / "main.blood").write_text(probe)
    (stage / "hosts.blood").write_text(generated)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    subprocess.run(
        ["cargo", "build", "--quiet", "--offline", "--target-dir", "target"],
        cwd=stage,
        check=True,
    )

    def run(path):
        raw = subprocess.check_output(
            [stage / path], input=json.dumps(cases), text=True, timeout=20
        )
        return [json.loads(line) for line in raw.splitlines()]

    errors = [
        (case, a, b)
        for case, a, b in zip(
            cases, run("target/debug/endpoint-oracle"), run("probe"), strict=True
        )
        if a != b
    ]
    if errors:
        raise SystemExit(f"{len(errors)} mismatches: {errors[:6]}")
    print(
        f"{len(cases)} URL classifications, canonical destinations and validator results matched Rust"
    )
