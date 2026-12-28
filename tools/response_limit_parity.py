"""Compare admission, rejection position and remaining bytes with the Rust transport."""

import itertools
import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
transport = root / "http-client/src/transport.rs"
ns = "codex_http_client.response_limit"
code = subprocess.check_output([compiler, "response-limit", transport, ns,
                                transport.with_name("response.rs"), "codex_http_client.network_policy"])
integrated = subprocess.check_output([compiler, "response-limit", transport, "codex_infinity_blood.response_limit",
    transport.with_name("response.rs"), "codex_http_client.network_policy",
    "--transport", "codex_infinity_blood.transport", "--budget", ns])
if code != Path("crates/codex_http_client/response_limit.blood").read_bytes():
    raise SystemExit("Stale shared response reader")
if integrated != Path("response_limit.blood").read_bytes():
    raise SystemExit("Stale response_limit.blood")
source = transport.read_text()
start = source.index("fn bounded_response_stream(")
end = source.index("#[cfg(test)]", start)
packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]


def version(name):
    [v] = [p["version"] for p in packages if p["name"] == name]
    return v


# Give both original functions a deterministic chunk source. No network or sleeps.
adapter = """
use bytes::{Bytes, BytesMut};
use futures::{StreamExt,stream::BoxStream};
type ByteStream = BoxStream<'static, Result<Bytes, TransportError>>;
enum TransportError { ResponseTooLarge { max_bytes: usize } }
struct HttpResponse { length: Option<u64>, sizes: std::vec::IntoIter<usize> }
struct Io;
impl Io { fn without_url(self) -> Self { self } }
struct ReqwestTransport;
impl ReqwestTransport { fn map_error(_: Io) -> TransportError { unreachable!() } }
impl HttpResponse {
    fn content_length(&self) -> Option<u64> { self.length }
    async fn chunk(&mut self) -> Result<Option<Bytes>,Io> {
        Ok(self.sizes.next().map(|n| Bytes::from(vec![7; n])))
    }
}
"""
oracle = """
fn main() {
    let cases: Vec<Vec<usize>> = serde_json::from_reader(std::io::stdin()).unwrap();
    futures::executor::block_on(async {
        for c in cases {
            let limit = c[0];
            let input = || HttpResponse {
                length: if c[1] == 0 {None} else {Some(c[1] as u64 - 1)},
                sizes: c[2..].to_vec().into_iter()
            };
            let full = bounded_response_bytes(input(), limit).await;
            let report = match bounded_response_stream(input(), limit) {
                Err(TransportError::ResponseTooLarge{max_bytes}) => {
                    assert_eq!(max_bytes, limit);
                    assert!(full.is_err());
                    "header".to_owned()
                }
                Ok(mut stream) => {
                    let (mut count, mut used) = (0,0);
                    loop {
                        match stream.next().await {
                            Some(Ok(chunk)) => {count += 1; used += chunk.len();}
                            Some(Err(TransportError::ResponseTooLarge{max_bytes})) => {
                                assert_eq!(max_bytes, limit);
                                assert!(full.is_err() && stream.next().await.is_none());
                                break format!("chunk {count} {}", limit-used)
                            }
                            None => {
                                assert_eq!(full.ok().unwrap(), vec![7; used]);
                                break format!("ok {count} {}", limit-used)
                            }
                        }
                    }
                }
            };
            println!("{report}");
        }
    });
}
"""
driver = r"""
namespace codex_http_client.response_limit
priv fn report(c: Vec<u64>) -> str {
    let length: Option<u64> = if c[1] == 0 { .None } else { .Some(c[1]-1) }
    let .Some(budget) = bounded_response_stream(length, c[0]) else { return "header" }
    for i in 2..c.len() {
        if !accept_chunk(mut budget, c[i]) { return "chunk ${i-2} ${budget.remaining}" }
    }
    "ok ${c.len()-2} ${budget.remaining}"
}
pub fn main() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    let raw = std.sys.Stdio.read_all_bytes(1048576)?
    let text = raw.to_str() catch { _ => { return 1 } }
    let cases = std.json.decode<Vec<Vec<u64>>>(text) catch { _ => { return 2 } }
    for c in cases { std.sys.Stdio.write_out("${report(c)}\n")? }
    0
}
"""
cases = [
    [limit, encoded, *chunks]
    for limit in [0, 1, 4, 7, 2**64 - 1]
    for encoded in [0, 1, 2, 5, 9]
    for n in range(4)
    for chunks in itertools.product([0, 1, 2, 4, 8], repeat=n)
]
payload = json.dumps(cases).encode()
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    (stage / "Cargo.toml").write_text(f"""
[package]
name="response-oracle"
version="0.1.0"
edition="2024"
[dependencies]
bytes="={version("bytes")}"
futures="={version("futures")}"
serde_json="={version("serde_json")}"
""")
    (stage / "src/main.rs").write_text(
        "#![allow(private_interfaces)]\n" + adapter + source[start:end] + oracle
    )
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", "target"], cwd=stage, check=True
    )
    (stage / "package.blood").write_text(
        f'Package {{ name: "codex_http_client", version: "0.1.0", entry: "{ns}.main" }}\n'
    )
    (stage / "network_policy.blood").write_bytes(Path("crates/codex_http_client/network_policy.blood").read_bytes())
    (stage / "library.blood").write_bytes(code)
    (stage / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)

    def run(path):
        return subprocess.check_output(
            [stage / path], input=payload, timeout=20
        ).splitlines()

    for case, expected, actual in zip(
        cases, run("target/debug/response-oracle"), run("probe"), strict=True
    ):
        if expected != actual:
            raise ValueError(f"{case} Rust {expected!r} Blood {actual!r}")
    print(
        f"{len(cases)} response limits, rejection positions and remaining budgets matched"
    )
