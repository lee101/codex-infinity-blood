"""Exercise the public WebSocket library against loopback-only peers."""

import base64
import contextlib
import hashlib
import json
import os
import select
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from http_probe import tls_server_context
from package_consumer import build_consumer


def frame(stream):
    head = stream.read(2)
    assert len(head) == 2 and head[0] & 0x80 and head[1] & 0x80, head
    length = head[1] & 127
    assert length < 126, length
    key = stream.read(4)
    data = stream.read(length)
    assert len(key) == 4 and len(data) == length
    return head[0] & 15, bytes(c ^ key[i % 4] for i, c in enumerate(data))


def end_tls(stream):
    if isinstance(stream, ssl.SSLSocket):
        # Rustls reports unexpected EOF after the close frame if a peer
        # drops the TCP channel instead of sending TLS close_notify.
        stream.settimeout(1)
        with contextlib.suppress(OSError):
            stream.unwrap().close()


class Server(ThreadingHTTPServer):
    daemon_threads = False

    def get_request(self):
        connection, addr = super().get_request()
        connection.settimeout(7)
        if self.tls:
            try:
                connection = self.tls.wrap_socket(connection, server_side=True)
            except OSError:
                connection.close()
                raise
        return connection, addr

    def handle_error(self, request, client_address):
        self.errors.append(sys.exception())


class Peer(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 7

    def log_message(self, *args):
        pass

    def do_CONNECT(self):
        self.close_connection = True
        self.server.connects.append((self.path, self.headers.get("Proxy-Authorization")))
        # This is a fixture, never an open proxy. Ignore the requested endpoint.
        if not self.server.target or self.path != f"127.0.0.1:{self.server.target}":
            self.connection.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                                    b"Content-Length: 6\r\n\r\ndenied")
            return
        with socket.create_connection(("127.0.0.1", self.server.target), timeout=7) as origin:
            self.connection.sendall(b"HTTP/1.1 200 Established\r\n\r\n")
            peers = [origin, self.connection]
            while True:
                ready = select.select(peers, [], [], 7)[0]
                if not ready:
                    raise TimeoutError("CONNECT relay stalled")
                for stream in ready:
                    data = stream.recv(32768)
                    if not data:
                        end_tls(self.connection)
                        return
                    (origin if stream is self.connection else self.connection).sendall(data)

    def do_GET(self):
        self.close_connection = True
        self.server.requests.append((self.path, self.headers.get("Cookie")))
        assert self.headers.get("Proxy-Authorization") is None
        assert self.headers["Upgrade"].lower() == "websocket"
        key = self.headers["Sec-WebSocket-Key"]
        assert len(base64.b64decode(key, validate=True)) == 16
        if self.path == "/timeout":
            time.sleep(0.4)
            return
        if self.path in ("/reject", "/cookies/refresh"):
            self.connection.sendall(b"HTTP/1.1 429 Too Many Requests\r\nX-Fixture: rejected\r\n"
                                    b"Set-Cookie: __cf_bm=refresh; Path=/; Secure\r\n"
                                    b"Content-Length: 4\r\n\r\nslow")
            return
        assert self.headers["X-Test"] == "ok"
        accept = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
        ).digest())
        if self.path == "/bad-key":
            accept = b"mismatch"
        response = (b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                    b"X-Fixture: ok\r\nSet-Cookie: __oailb=pin; Path=/; Secure\r\n"
                    b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        if self.path in ("/revoke", "/blocked", "/bad-key"):
            self.connection.sendall(response)
            assert not self.rfile.read(1)
            return
        if self.path == "/limit":
            self.connection.sendall(response)
            assert frame(self.rfile) == (1, b"start")
            self.connection.sendall(b"\x81\x09123456789")
            return
        # Split the terminator; coalesce the first frame with the second half.
        self.connection.sendall(response[:-2])
        self.connection.sendall(response[-2:] + b"\x81\x02hi")
        assert frame(self.rfile) == (1, b"hello")
        self.connection.sendall(b"\x01\x02he\x89\x01*\x80\x03llo")
        assert frame(self.rfile) == (10, b"*")
        assert frame(self.rfile) == (2, b"\x00\xff\x01")
        self.connection.sendall(b"\x82\x03\x00\xff\x01\x88\x02\x03\xe8")
        assert frame(self.rfile) == (8, b"\x03\xe8")
        end_tls(self.connection)


class Socks(socketserver.StreamRequestHandler):
    def handle(self):
        version, count = self.rfile.read(2)
        methods = self.rfile.read(count)
        assert version == 5 and methods in (b"\0", b"\0\2")
        if 2 in methods:
            self.wfile.write(b"\5\2")
            assert self.rfile.read(1) == b"\1"
            assert self.rfile.read(self.rfile.read(1)[0]) == b"user"
            assert self.rfile.read(self.rfile.read(1)[0]) == b"p@ss"
            self.wfile.write(b"\1\0")
        else:
            self.wfile.write(b"\5\0")
        assert self.rfile.read(3) == b"\5\1\0"
        kind = self.rfile.read(1)
        if kind == b"\3":
            assert self.rfile.read(self.rfile.read(1)[0]) == b"fixture.invalid"
        else:
            assert kind == b"\1" and self.rfile.read(4) == b"\x7f\0\0\1"
        assert int.from_bytes(self.rfile.read(2), "big") == 80
        self.server.connects.append((methods, kind))
        self.wfile.write(b"\5\0\0\3\4test\0\x50")
        Peer(self.connection, self.client_address, self.server)


@contextlib.contextmanager
def serve(tls=None, target=None, handler=Peer):
    with Server(("127.0.0.1", 0), handler) as server:
        server.tls = tls
        server.target = target
        server.errors = []
        server.connects = []
        server.requests = []
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()
    assert not server.errors, server.errors


def exercises(exe, stage, *, rust=False):
    ctx = tls_server_context(stage, extra_names=",DNS:fixture.chatgpt.com")
    with (serve() as ws, serve(ctx) as wss, serve(handler=Socks) as socks,
          serve(target=wss.server_port) as proxy, serve(ctx, wss.server_port) as secure):
        clear = f"ws://127.0.0.1:{ws.server_port}"
        tls = f"wss://127.0.0.1:{wss.server_port}"
        http_proxy = f"http://user:p%40ss@127.0.0.1:{proxy.server_port}"
        https_proxy = f"https://127.0.0.1:{secure.server_port}"
        ca = stage / "ca.pem"

        def run(mode, url=clear, **env):
            # Do not inherit the machine's proxy, credentials or trust overrides.
            result = subprocess.run([exe, mode, f"{url}/{mode}"], cwd=stage, timeout=12,
                                    env={"CODEX_CA_CERTIFICATE": ca, **env})
            if result.returncode:
                raise AssertionError((mode, result.returncode, ws.errors, wss.errors))

        run("direct")
        run("local", clear.replace("127.0.0.1", "localhost"), HTTP_PROXY=http_proxy)
        run("local-denied", "ws://192.0.2.1:80")
        run("denied")
        run("default", CODEX_CA_CERTIFICATE=stage / "missing")
        run("invalid-ca", CODEX_CA_CERTIFICATE=stage / "missing")
        for mode in ("reject", "bad-key", "revoke", "blocked", "limit", "timeout"):
            run(mode)
        run("tls", tls)
        run("untrusted", tls, CODEX_CA_CERTIFICATE="")
        # The Blood consumer injects a loopback-only DNS service. Rust uses
        # system DNS, so never send this synthetic hostname to that consumer.
        if not rust:
            run("cookies", tls.replace("127.0.0.1", "fixture.chatgpt.com"))
        run("bypass", tls, HTTPS_PROXY=http_proxy, NO_PROXY=f"127.0.0.1:{wss.server_port}")
        assert not proxy.connects
        run("http", tls, HTTPS_PROXY=http_proxy)
        run("https", tls, HTTPS_PROXY=https_proxy)
        run("proxy-denied", HTTP_PROXY=http_proxy)
        run("socks", "ws://127.0.0.1", ALL_PROXY=f"socks5://127.0.0.1:{socks.server_port}")
        run("socks-auth", "ws://fixture.invalid", ALL_PROXY=f"socks5h://user:p%40ss@127.0.0.1:{socks.server_port}")
        assert socks.connects == [(b"\0", b"\1"), (b"\0\2", b"\3")], socks.connects
        expected = f"127.0.0.1:{wss.server_port}"
        assert secure.connects == [(expected, None)], secure.connects
        auth = "Basic " + base64.b64encode(b"user:p@ss").decode()
        assert proxy.connects == [(expected, auth), (f"127.0.0.1:{ws.server_port}", auth)], proxy.connects
        if not rust:
            assert ("/cookies/refresh", "pref=1") in wss.requests
            assert ("/cookies", "__cf_bm=refresh; pref=1") in wss.requests, wss.requests
        assert all(path.startswith("/cookies") or value is None for path, value in wss.requests)
        assert not any(path in {"/denied", "/invalid-ca", "/proxy-denied"} or value
                       for path, value in ws.requests)
    label = "Rust" if rust else "Blood (including cookies)"
    print(f"WebSocket {label}: direct, policy, frames, trust, HTTP/HTTPS CONNECT and SOCKS5 passed")


def rust_consumer(stage, root):
    source = stage / "src"
    source.mkdir()
    shutil.copyfile(Path(__file__).with_name("fixtures") / "websocket_oracle.rs", source / "main.rs")
    shutil.copyfile(root / "Cargo.lock", stage / "Cargo.lock")
    patches = (root / "Cargo.toml").read_text().split("[patch.crates-io]", 1)[1]
    forks = [line for line in patches.split("\n[", 1)[0].splitlines()
             if line.startswith(("tungstenite =", "tokio-tungstenite ="))]
    (stage / "Cargo.toml").write_text(f"""[package]
name = "websocket-oracle"
edition = "2024"
version = "0.1.0"
[dependencies]
codex-websocket-client = {{ path = {json.dumps(str(root / "websocket-client"))} }}
codex-http-client = {{ path = {json.dumps(str(root / "http-client"))} }}
codex-utils-rustls-provider = {{ path = {json.dumps(str(root / "utils/rustls-provider"))} }}
tokio = {{ version = "1", features = ["macros", "time", "rt"] }}
tokio-tungstenite = {{ version = "0.28.0", features = ["proxy", "rustls-tls-native-roots"] }}
futures = "0.3"
[patch.crates-io]
""" + "\n".join(forks) + "\n")
    target = Path(os.environ.get("PARITY_TARGET_DIR", stage / "target")).resolve()
    subprocess.run(["cargo", "build", "--offline", "--target-dir", target], cwd=stage, check=True)
    return target / "debug/websocket-oracle"


def main(blood, root=None):
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        if root:
            exercises(rust_consumer(stage, Path(root).resolve()), stage, rust=True)
        exe = build_consumer(stage, blood, "websocket_exchange.blood.in", "codex_websocket_client",
                             "codex_http_client", registry=("http",), libc=True)
        exercises(exe, stage)


if __name__ == "__main__":
    main(*sys.argv[1:])
