"""Run the CA probe as a consumer, with the original PEM cases and live TLS."""

import argparse
import shutil
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from libraries import HTTP_DIR

PRIMARY = "CODEX_CA_CERTIFICATE"
FALLBACK = "SSL_CERT_FILE"
URL = "CODEX_CUSTOM_CA_PROBE_URL"
PROXY = "CODEX_CUSTOM_CA_PROBE_PROXY"
TLS13 = "CODEX_CUSTOM_CA_PROBE_TLS13"


def build(stage, blood):
    shutil.copytree(HTTP_DIR, stage / HTTP_DIR, ignore=shutil.ignore_patterns("*_tests.blood"))
    for name in ("workspace.blood", "package.lock"):
        shutil.copyfile(name, stage / name)
    dep = next(line for line in Path("package.blood").read_text().splitlines()
               if 'name: "codex_http_client"' in line)
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main", deps: [' + dep + '] }\n'
    )
    (stage / "main.blood").write_text("""namespace probe
pub fn main() -> u8 needs { std.sys.Env, std.sys.Fs, std.sys.Net, std.sys.Clock,
    std.sys.Poll, std.sys.Random, std.sys.TlsRoots, std.sys.Dns, std.sys.Stdio } fails { std.sys.IoError } {
    provide { std.tasks.PoolTasks } { codex_http_client.bin_custom_ca_probe.probe_main()? }
}
""")
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def probe(exe, env, *errors):
    # No inherited trust, proxy, credentials or target URL.
    result = subprocess.run([exe], capture_output=True, env=env, timeout=12, text=True)
    if not errors:
        assert (result.returncode, result.stdout, result.stderr) == (0, "ok\n", ""), result
        return
    assert result.returncode == 1 and not result.stdout, result
    for error in errors:
        assert error in result.stderr, result.stderr


def pem_cases(exe, stage, fixtures):
    root = fixtures / "test-ca.pem"
    other = fixtures / "test-intermediate.pem"
    bundle = stage / "test.pem"
    probe(exe, {PRIMARY: root})
    probe(exe, {FALLBACK: root})
    probe(exe, {PRIMARY: root, FALLBACK: stage / "missing"})
    bundle.write_bytes(root.read_bytes() + b"\n" + other.read_bytes())
    probe(exe, {PRIMARY: bundle})
    bundle.write_bytes(b"")
    probe(exe, {PRIMARY: bundle}, "no certificates found in PEM file", PRIMARY, FALLBACK)
    bundle.write_text("-----BEGIN CERTIFICATE-----\n!!!\n-----END CERTIFICATE-----\n")
    probe(exe, {PRIMARY: bundle}, "failed to parse PEM file", PRIMARY, FALLBACK)
    probe(exe, {PRIMARY: fixtures / "test-ca-trusted.pem"})
    bundle.write_bytes(root.read_bytes() + b"\n-----BEGIN X509 CRL-----\nMIIC\n-----END X509 CRL-----")
    probe(exe, {PRIMARY: bundle})
    # Even if an earlier certificate worked, an invalid trust anchor must fail.
    bundle.write_bytes(root.read_bytes() + b"\n-----BEGIN CERTIFICATE-----\nAA==\n-----END CERTIFICATE-----")
    probe(exe, {PRIMARY: bundle}, "certificate #2", PRIMARY)
    probe(exe, {PRIMARY: "", FALLBACK: root})
    probe(exe, {PRIMARY: stage / "missing", FALLBACK: root}, "Failed to read", PRIMARY)


def tls_server_context(stage, *, extra_names=""):
    def generate(*args):
        subprocess.run(["openssl", *args], cwd=stage, check=True, capture_output=True, timeout=15)

    p256 = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes"]
    generate("req", "-x509", *p256, "-days", "1", "-subj", "/CN=Local Test Root",
             "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=keyCertSign",
             "-keyout", "ca.key", "-out", "ca.pem")
    generate("req", *p256, "-subj", "/CN=localhost", "-keyout", "site.key", "-out", "site.csr")
    (stage / "site.ext").write_text(
        f"basicConstraints=critical,CA:FALSE\nsubjectAltName=IP:127.0.0.1,DNS:localhost{extra_names}\n"
        "extendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature\n"
    )
    generate("x509", "-req", "-CA", "ca.pem", "-CAkey", "ca.key", "-in", "site.csr",
             "-days", "1", "-set_serial", "2", "-extfile", "site.ext", "-out", "site.pem")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(stage / "site.pem", stage / "site.key")
    return ctx


class Fixture(BaseHTTPRequestHandler):
    timeout = 6

    def do_CONNECT(self):
        self.server.connects.append(self.path)
        if self.path != self.server.expected:
            self.connection.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                                    b"Content-Length: 6\r\n\r\ndenied")
            return
        self.send_response_only(200)
        self.end_headers()
        # Terminate the loopback tunnel in-process. Never forward to the network.
        with self.server.ctx.wrap_socket(self.connection, server_side=True) as stream:
            Fixture(stream, self.client_address, self.server)

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.posts.append((self.path, self.headers["Content-Type"], data))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def exchanges(exe, stage, *, rust=False):
    ctx = tls_server_context(stage)
    with (ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as origin,
          ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as proxy):
        origin.socket = ctx.wrap_socket(origin.socket, server_side=True)
        proxy.ctx = ctx
        proxy.connects = []
        origin.posts = proxy.posts = []
        proxy.expected = f"127.0.0.1:{origin.server_port}"
        workers = [threading.Thread(target=s.serve_forever, daemon=True) for s in (origin, proxy)]
        for worker in workers:
            worker.start()
        try:
            env = {PRIMARY: stage / "ca.pem", URL: "https://" + proxy.expected + "/token"}
            # The server requires 1.3. Native-tls can negotiate it but rejects
            # reqwest's explicit TLS_1_3 minimum on Linux during construction.
            if not rust:
                env[TLS13] = "1"
            probe(exe, env)
            probe(exe, {URL: env[URL]}, "probe request failed")
            via = {**env, PROXY: f"http://127.0.0.1:{proxy.server_port}"}
            probe(exe, via)
            probe(exe, {**via, URL: "https://localhost:443/token"},
                  "ProxyAuthRequired" if rust else "proxy returned 407")
        finally:
            for server, worker in zip((origin, proxy), workers):
                server.shutdown()
                worker.join()
        assert proxy.connects == [proxy.expected, "localhost:443"], proxy.connects
        assert origin.posts == [("/token", "application/x-www-form-urlencoded",
                                 b"grant_type=authorization_code&code=test")] * 2, origin.posts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("blood")
    parser.add_argument("--rust-probe", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        exe = build(stage, args.blood)
        fixtures = args.root / "http-client/tests/fixtures"
        pem_cases(exe, stage, fixtures)
        exchanges(exe, stage)
        if args.rust_probe:
            rust = stage / "rust"
            rust.mkdir()
            pem_cases(args.rust_probe.resolve(), rust, fixtures)
            exchanges(args.rust_probe.resolve(), rust, rust=True)
        print("HTTP CA probe: 11 PEM cases and 4 TLS/CONNECT exchanges passed;"
              f" Rust comparison: {bool(args.rust_probe)}")


if __name__ == "__main__":
    main()
