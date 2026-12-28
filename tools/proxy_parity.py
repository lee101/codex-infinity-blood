"""Exercise the original proxy fallback functions using synthetic variables only."""

import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root)
src = root / "http-client/src"
fresh = subprocess.check_output(
    [compiler, "outbound-proxy", src, "codex_infinity_blood.proxy"]
)
if fresh != Path("proxy.blood").read_bytes():
    raise SystemExit("Stale outbound proxy translation")
source = (src / "outbound_proxy.rs").read_text()


def section(start, end):
    a = source.index(start)
    return source[a : source.index(end, a)]


[version] = [
    p["version"]
    for p in tomllib.loads((root / "Cargo.lock").read_text())["package"]
    if p["name"] == "http" and p["version"].startswith("1.")
]
names = [
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
]
schemes = ["http", "ws", "https", "wss", "other"]
rust = (
    """
use std::collections::HashMap;
impl EnvSource for HashMap<String,String> {
    fn var(&self,k:&str)->Option<String>{self.get(k).cloned()}
}
"""
    + section("pub enum OutboundProxyRoute", "impl fmt::Debug for OutboundProxyRoute")
    + section("fn resolve_env_proxy_route(", "fn proxy_resolution_url(")
    + section("trait EnvSource", "struct ProcessEnv")
    + section("fn proxy_env_value(", "#[cfg(test)]")
    + """
fn main(){
    for n in 0..6561 {
        let mut state=n;
        let mut env=HashMap::<String,String>::new();
        for k in NAMES {
            match state%3 {
                1=>{env.insert(k.into(),String::new());},
                2=>{env.insert(k.into(),k.into());},
                _=>{}
            }
            state/=3;
        }
        for s in SCHEMES {
            let kind=EnvProxyKind::from_request_url(&format!("{s}://example.org:443/"));
            match resolve_env_proxy_route(&env,kind) {
                OutboundProxyRoute::Direct=>println!("-"),
                OutboundProxyRoute::Proxy{url,no_proxy}=>println!("{}|{}",url,no_proxy.unwrap_or_default()),
                _=>panic!(),
            }
        }
    }
}
"""
)
driver = r"""namespace codex_infinity_blood.proxy
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    for n in 0..6561 {
        let state = n
        let env = Map.new<str,str>()
        for k in NAMES {
            if state%3 == 1 { env.insert(k.clone(),"") }
            if state%3 == 2 { env.insert(k.clone(),k.clone()) }
            state = state / 3
        }
        for s in SCHEMES {
            match route(env,s,.Unavailable) {
                .Direct => std.sys.Stdio.write_out("-\n")?,
                .Proxy { url,no_proxy } => {
                    let bypass = no_proxy ?? ""
                    std.sys.Stdio.write_out("$url|$bypass\n")?
                },
                _ => { assert false }
            }
        }
    }
}
"""


def render(text):
    return text.replace("NAMES", json.dumps(names)).replace(
        "SCHEMES", json.dumps(schemes)
    )


with tempfile.TemporaryDirectory() as temp:
    stage = Path(temp)
    subprocess.run(
        [
            "cc",
            "-Wall",
            "-Wextra",
            "-Werror",
            "tests/proxy_session.c",
            "-lcurl",
            "-pthread",
            "-o",
            stage / "session",
        ],
        check=True,
    )
    subprocess.run([stage / "session"], check=True)
    (stage / "src").mkdir()
    (stage / "src/main.rs").write_text(render(rust))
    (stage / "Cargo.toml").write_text(
        f'[package]\nname="oracle"\nversion="0.1.0"\nedition="2024"\n[dependencies]\nhttp="={version}"\n'
    )
    expected = subprocess.check_output(
        ["cargo", "run", "--offline", "--quiet"], cwd=stage
    )
    for name in (
        "proxy",
        "tls_fallback",
        "request_draft",
        "redirect",
        "provider_headers",
    ):
        shutil.copyfile(name + ".blood", stage / (name + ".blood"))
    (stage / "package.blood").write_text(
        'Package { name: "codex_infinity_blood", entry: "codex_infinity_blood.proxy.main" }'
    )
    (stage / "main.blood").write_text(render(driver))
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output([stage / "probe"])
    if len(expected.splitlines()) != 32805 or actual != expected:
        raise SystemExit("Proxy route mismatch")
    print("32,805 fallback routes matched Rust")
