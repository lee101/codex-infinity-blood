"""Compile the HTTP package with no CLI sources, C adapters or other Codex crates."""

import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from libraries import HTTP_DIR


class Redirect(BaseHTTPRequestHandler):
    timeout = 5

    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get("Authorization")))
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/end")
            body = b"redirect"
        elif self.path == "/retry":
            self.send_response(429)
            self.send_header("Retry-After", "30")
            self.send_header("Content-Type", "text/plain; charset=windows-1252")
            body = b"caf\xe9"
        else:
            self.send_response(200)
            body = b'{"result":"done"}'
        self.send_header("X-Request-ID", self.path)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

with tempfile.TemporaryDirectory() as folder:
    stage = Path(folder)
    shutil.copytree(HTTP_DIR, stage / HTTP_DIR, ignore=shutil.ignore_patterns("*_tests.blood"))
    for filename in ("workspace.blood", "package.lock"):
        shutil.copyfile(filename, stage / filename)
    dep = next(line for line in Path("package.blood").read_text().splitlines()
               if 'name: "codex_http_client"' in line)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [' + dep + '] }\n'
    )
    (stage / "main.blood").write_text("""namespace consumer

priv fn read_child(python: str, maximum: u64, revoke: bool) -> bool needs { std.sys.Process } fails { std.sys.IoError } {
    let controller = codex_http_client.network_policy.NetworkPolicyController.new()
    defer codex_http_client.network_policy.NetworkPolicyController.close(move controller)
    let policy = controller.policy()
    defer codex_http_client.network_policy.NetworkPolicy.close(move policy)
    if !controller.publish(policy.revision(), .Unrestricted) { return false }
    let url = std.url.parse("https://example.com") catch { _ => { return false } }
    let permit = policy.acquire(url) catch { _ => { return false } }
    defer codex_http_client.network_policy.NetworkPermit.close(move permit)
    let command = std.sys.argv_command([python.clone(), "-I", "-S", "-c", "print(1234,end='')"])
    let options = std.sys.SpawnOptions {
        stdin: .Pipe, stdout: .Capture, stderr: .Capture,
        own_group: true, reset_sigpipe: true,
    }
    let child = std.sys.spawn_io(command,options)?
    child.close_stdin()
    let body = codex_http_client.response_limit.attach(move child,permit)
    if revoke { policy.invalidate() }
    let result = try codex_http_client.response_limit.bounded_response_bytes(mut body,.None,maximum)
    if revoke || maximum < 4 {
        codex_http_client.response_limit.PolicyBody.abort(move body)
        if revoke { return (move result) is .Err(_) }
        return (move result) is .Ok(.None)
    }
    let output = codex_http_client.response_limit.PolicyBody.close(move body)?
    let .Ok(.Some(data)) = move result else { return false }
    data.len() == 4
}

pub fn main() -> u8 needs { std.sys.Process, std.sys.Env, std.sys.Net, std.sys.Clock, std.sys.Stdio } fails { std.sys.IoError } {
    let pem = std.sys.Stdio.read_all_bytes(65536)?
    let identity = try codex_http_client.client_tls.HttpClientTlsConfig.new().with_client_identity_pem(pem)
    pem.zeroize()
    let .Ok(config) = move identity else { return 18 }
    defer codex_http_client.client_tls.HttpClientTlsConfig.close(move config)
    if !config.https_only() || config.explicit_root() { return 19 }
    let args = std.os.args()
    if args.len() != 3 { return 15 }
    provide { std.tasks.PoolTasks } {
        if !exchange(args[1]) { return 16 }
        if !exchange(args[2]) { return 17 }
    }
    if !read_child(args[0],4,false)? { return 12 }
    if !read_child(args[0],3,false)? { return 13 }
    if !read_child(args[0],4,true)? { return 14 }
    if !codex_http_client.hosts.is_allowed_chatgpt_host("chatgpt.com") { return 1 }
    if codex_http_client.hosts.is_allowed_chatgpt_host("fakechatgpt.com") { return 2 }
    if !codex_http_client.redirect.is_redirect(307) { return 3 }
    if codex_http_client.redirect.is_redirect(304) { return 4 }
    if !codex_http_client.cookies.is_allowed_cloudflare_cookie_name("__cf_bm") { return 5 }
    if codex_http_client.cookies.is_allowed_cloudflare_cookie_name("session") { return 6 }
    if codex_http_client.response_limit.bounded_response_stream(.Some(5),4) is .Some(_) { return 7 }
    let .Some(budget) = codex_http_client.response_limit.bounded_response_stream(.Some(4),4) else { return 8 }
    if !codex_http_client.response_limit.accept_chunk(mut budget,2) { return 9 }
    if codex_http_client.response_limit.accept_chunk(mut budget,3) { return 10 }
    if !codex_http_client.response_limit.accept_chunk(mut budget,2) { return 11 }
    0
}
""")
    shutil.copyfile(Path(__file__).with_name("route_exchange.blood.in"), stage / "exchange.blood")
    subprocess.run([sys.argv[1], "build", "-o", "consumer"], cwd=stage, check=True)
    # Client-only usage must not be rejected by a serverAuth validator. The
    # ephemeral key travels through pipes only, never argv or a fixture file.
    key = subprocess.check_output(
        ["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256"],
        timeout=10,
    )
    cert = subprocess.check_output(
        ["openssl", "req", "-x509", "-key", "/dev/stdin", "-days", "1", "-subj", "/CN=client.test",
         "-addext", "extendedKeyUsage=clientAuth", "-addext", "basicConstraints=critical,CA:FALSE"],
        input=key, timeout=10,
    )
    with HTTPServer(("127.0.0.1", 0), Redirect) as server:
        server.seen = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            start = f"http://127.0.0.1:{server.server_port}/start"
            retry = f"http://127.0.0.1:{server.server_port}/retry"
            subprocess.run([stage / "consumer", sys.executable, start, retry], cwd=stage,
                           input=key + cert, check=True, timeout=20)
        finally:
            server.shutdown()
            thread.join()
        assert server.seen == [("/start", "Bearer fixture"), ("/end", None),
                               ("/retry", "Bearer fixture")], server.seen
        print("Loopback: redirect stripped authorization; bounded JSON and 429 retry diagnostics decoded")
