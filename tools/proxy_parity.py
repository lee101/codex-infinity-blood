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
    [compiler, "outbound-proxy", src, "codex_http_client.proxy"]
)
if fresh != Path("crates/codex_http_client/proxy.blood").read_bytes():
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
    + "enum ProxyRouting { Direct, TransportDefault }\n"
    + section("fn reusable_default_proxy(", "impl PartialEq for HttpClientFactory")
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
        for disabled in [None, Some(false), Some(true)] {
            let lookup: fn()->Option<bool> = match disabled {
                None => ||None, Some(true) => ||Some(true), Some(false) => ||Some(false),
            };
            match reusable_default_proxy(&env,lookup) {
                None=>println!("N"),
                Some(ProxyRouting::Direct)=>println!("D"),
                Some(ProxyRouting::TransportDefault)=>println!("T"),
            }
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
driver = r"""namespace codex_http_client.proxy
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    for n in 0..6561 {
        let state = n
        let env = Map.new<str,str>()
        for k in NAMES {
            if state%3 == 1 { env.insert(k.clone(),"") }
            if state%3 == 2 { env.insert(k.clone(),k.clone()) }
            state = state / 3
        }
        let states: Vec<Option<bool>> = [.None,.Some(false),.Some(true)]
        for state in states {
            match reusable_default_proxy(env,{ => state }) {
                .None => std.sys.Stdio.write_out("N\n")?,
                .Some(.Direct) => std.sys.Stdio.write_out("D\n")?,
                .Some(.TransportDefault) => std.sys.Stdio.write_out("T\n")?
            }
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


windows = (src / "outbound_proxy/windows.rs").read_text()
bypass = windows[
    windows.index("fn proxy_bypass_matches_origin(") : windows.index("#[cfg(test)]")
]
# The pure Windows rules have a cfg(test) gate on non-Windows hosts.
rules = section("fn no_proxy_matches_origin(", "trait EnvSource").replace(
    '#[cfg(any(test, target_os = "windows"))]', ""
)
lists = [
    "",
    "DIRECT",
    "direct",
    "http=p:80 https=q:443",
    "https=",
    "http=x",
    "https=socks5://x:80",
    "HTTPS=proxy:443",
    "SOCKS s:9",
    "SOCKS4 v4:8",
    "socks5 v5:9",
    "http [::1]:90",
    "HTTPS tls:9443",
    "PROXY tunnel:8080",
    "proxy\tserver",
    "bad unknown",
    "ftp=unrelated",
    "a:1 b:2 c:3",
    "PROXY http://x?q=a",
    "PROXY\u2003unicode:42",
    "https://explicit",
    "http://[::1]:8080",
    "https=; DIRECT",
]
hosts = [
    "localhost",
    "intranet",
    "service.corp",
    "deep.service.corp",
    "corp",
    "badcorp",
    "127.0.0.1",
    "::1",
    "a.b.c",
    "foo.example.org",
    "foofoo",
]
ports = [0, 80, 443, 8080, 65535]
patterns = [
    "",
    "*",
    "<LOCAL>",
    "<local> *.corp",
    "*.CORP",
    "http://.corp",
    ".corp:443",
    "service.corp:80",
    "service.corp:+443",
    "[::1]",
    "::1",
    "[::1]:443",
    "127.0.0.1:8080",
    "*.example.org",
    "foo*foo",
    "*foo",
    "a**b*c",
    "*.*.*",
    "a.b.c:65535",
    "a.b.c:65536",
    "intranet:0",
    "corp;127.0.0.1,::1",
    "X\u00a0intranet",
    "https://*.corp:443",
    "[corp]",
    "service.corp:000443",
]
rust += rules + bypass + """
struct RequestOrigin {host:String,port:u16}
fn windows_checks(){
    for s in SCHEMES {
        for a in LISTS {
            for b in LISTS {
                match parse_proxy_list(&format!("{a}; {b}"),s) {
                    ParsedProxyListDecision::Direct=>println!("D"),
                    ParsedProxyListDecision::Proxy(url)=>println!("P{url}"),
                    _=>println!("U")
                }
            }
        }
    }
    for h in HOSTS {
        let test_ports = PORTS;
        for p in test_ports {
            let origin=RequestOrigin{host:h.to_owned(),port:p};
            for patterns in PATTERNS {
                println!("{}",proxy_bypass_matches_origin(patterns,&origin));
            }
        }
    }
}
"""
rust = rust.replace("fn main(){", "fn main(){ windows_checks();")
driver = driver.replace(
    "    for n in 0..6561",
    r"""    for s in SCHEMES {
        for a in LISTS {
            for b in LISTS {
                match windows_list("$a; $b",s) {
                    .Direct => std.sys.Stdio.write_out("D\n")?,
                    .Proxy { url } => std.sys.Stdio.write_out("P$url\n")?,
                    .Unavailable => std.sys.Stdio.write_out("U\n")?
                }
            }
        }
    }
    for h in HOSTS {
        let test_ports: Vec<u64> = PORTS
        for p in test_ports {
            for patterns in PATTERNS {
                let yes = windows_bypass(patterns,h,p)
                std.sys.Stdio.write_out("$yes\n")?
            }
        }
    }
    for n in 0..6561""",
)
windows_count = len(schemes) * len(lists) ** 2 + len(hosts) * len(ports) * len(patterns)


def render(text):
    for token, values in [
        ("NAMES", names),
        ("SCHEMES", schemes),
        ("LISTS", lists),
        ("HOSTS", hosts),
        ("PORTS", ports),
        ("PATTERNS", patterns),
    ]:
        text = text.replace(token, json.dumps(values, ensure_ascii=False))
    return text


with tempfile.TemporaryDirectory() as temp:
    stage = Path(temp)
    subprocess.run(
        [
            "cc",
            "-Wall",
            "-Wextra",
            "-Werror",
            "tests/proxy_session.c",
            *(["-framework", "Security", "-framework", "CoreFoundation",
               "-framework", "SystemConfiguration"] if sys.platform == "darwin" else []),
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
        shutil.copyfile("crates/codex_http_client/" + name + ".blood", stage / (name + ".blood"))
    (stage / "package.blood").write_text(
        'Package { name: "codex_http_client", entry: "codex_http_client.proxy.main" }'
    )
    (stage / "main.blood").write_text(render(driver))
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output([stage / "probe"])
    if len(expected.splitlines()) != 32805 + 19683 + windows_count or actual != expected:
        for i, (a, b) in enumerate(
            zip(expected.splitlines(), actual.splitlines(), strict=True)
        ):
            if a != b:
                raise SystemExit(f"row {i}: Rust {a!r}, Blood {b!r}")
        raise SystemExit("Proxy route mismatch")
    print(
        f"32,805 fallback routes, 19,683 pool decisions and {windows_count:,} Windows decisions matched Rust"
    )
