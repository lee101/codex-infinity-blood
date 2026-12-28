"""Run the upstream fallback tests and replay a real negotiation failure on loopback."""

import ast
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
    [compiler, "tls-fallback", source, "codex_http_client.tls_fallback"]
)
assert fresh == Path("crates/codex_http_client/tls_fallback.blood").read_bytes(), "stale TLS fallback"
packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]


def version(name, prefix):
    [v] = [
        p["version"]
        for p in packages
        if p["name"] == name and p["version"].startswith(prefix)
    ]
    return v


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    src = stage / "src"
    src.mkdir()
    for name in ["tls_fallback", "request_draft", "redirect", "provider_headers", "network_policy",
                 "route_pool", "client_builder", "proxy"]:
        shutil.copyfile("crates/codex_http_client/" + name + ".blood", stage / (name + ".blood"))
    shutil.copyfile("tools/tls/probe.blood.in", stage / "probe.blood")
    (stage / "package.blood").write_text(
        'Package { name: "codex_http_client", version: "0.1.0", entry: "codex_http_client.tls_fallback.main" }'
    )
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    shutil.copyfile("tools/tls/oracle.rs", src / "main.rs")
    shutil.copyfile(source / "tls_backend_fallback.rs", src / "tls_backend_fallback.rs")
    tests = (source / "tls_backend_fallback_tests.rs").read_text()
    # Run the exact upstream message matrix against Blood as well.
    matrix = tests.split("let errors = ", 1)[1].split("];", 1)[0] + "]"
    cases = ast.literal_eval(matrix.replace("true", "True").replace("false", "False"))
    checks = [
        "namespace codex_http_client.tls_fallback",
        'test "upstream negotiation messages" {',
    ]
    for message, expected in cases:
        value = json.dumps(message, ensure_ascii=False)
        checks.append(
            f"    assert has_retryable_tls_error([Cause {{ message: {value}, raw_os_error: .None }}]) == {str(expected).lower()}"
        )
    (stage / "messages.blood").write_text("\n".join(checks + ["}", ""]))
    subprocess.run([blood, "test"], cwd=stage, check=True)
    print(f"{len(cases)} upstream TLS message cases matched Blood")
    # Keep all upstream assertions and replace only their client factory.
    tests = tests[: tests.index("fn direct_rustls_client()")].replace(
        "use crate::HttpClientBuilder;", ""
    )
    (src / "tls_backend_fallback_tests.rs").write_text(
        tests
        + """
fn direct_rustls_client() -> crate::client::TransportClient {
    crate::client::TransportClient(reqwest::Client::builder().no_proxy().use_rustls_tls().build().unwrap())
}
"""
    )
    route = (source / "outbound_proxy.rs").read_text()
    (src / "route.rs").write_text(
        route[
            route.index(
                "#[derive(Clone, Hash, PartialEq, Eq)]\npub enum OutboundProxyRoute"
            ) : route.index("impl fmt::Debug for OutboundProxyRoute")
        ]
    )
    upstream = (source / "route_aware_tls_fallback_tests.rs").read_text()
    alert = next(
        line
        for line in upstream.splitlines()
        if line.startswith("const PROTOCOL_VERSION_TLS_ALERT:")
    )
    typedef = upstream[
        upstream.index("type SuccessfulTlsFallbackServer") : upstream.index(
            "#[tokio::test]"
        )
    ]
    server = upstream[
        upstream.index("fn spawn_successful_tls_fallback_server") : upstream.index(
            "fn spawn_protocol_version_rejection_server"
        )
    ]
    server = server.replace(
        "codex_utils_rustls_provider::ensure_rustls_crypto_provider();",
        "let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();",
    )
    assert 'TcpListener::bind(("127.0.0.1", 0))' in server
    (src / "server.rs").write_text(alert + "\n" + typedef + server)
    (stage / "Cargo.toml").write_text(f'''[package]
name="tls-oracle"
version="0.0.0"
edition="2024"
[dependencies]
reqwest={{version="={version("reqwest", "0.12.")}",features=["native-tls","rustls-tls"]}}
rustls="={version("rustls", "0.23.")}"
http="={version("http", "1.")}"
rcgen="={version("rcgen", "0.14.")}"
tokio={{version="={version("tokio", "1.")}",features=["rt","macros"]}}
serde_json="1"
[dev-dependencies]
pretty_assertions="1"
''')
    subprocess.run(["cargo", "test", "--offline", "--quiet"], cwd=stage, check=True)
    subprocess.run(["cargo", "build", "--offline", "--quiet"], cwd=stage, check=True)
    subprocess.run(
        [stage / "target/debug/tls-oracle"], cwd=stage, check=True, timeout=20
    )
