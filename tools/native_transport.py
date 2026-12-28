"""Exercise the production in-process driver over isolated loopback TLS."""

import json
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from https_fixture import Tunnel, configure

binary = Path(sys.argv[1]).resolve()
seen = []
pause = threading.Event()
release = threading.Event()
allow = '{"requirements":null}'
deny = '{"requirements":{"application":{"network":{"enabled":true,"domains":{}}}}}'


class Handler(Tunnel, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_CONNECT(self):
        self.server.tunnels += 1
        super().do_CONNECT()

    def log_message(self, *_):
        pass

    def do_POST(self):
        if self.server.stall == "upload":
            pause.set()
            release.wait(5)
            return
        self.server.posts += 1
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append((payload, self.headers.get_all("Authorization")))
        if self.server.stall in ("chat", "rotate", "drop"):
            if self.server.stall == "rotate":
                self.server.cert.write_bytes(self.server.other)
            if self.server.stall == "drop" and len(seen) == 2:
                # A complete POST with no reply must not be replayed.
                self.close_connection = True
                return
            body = b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.server.stall == "headers":
            pause.set()
            release.wait(5)
            return
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def write(data):
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()

        if self.server.stall in ("body", "stream"):
            if payload["stream"]:
                write(
                    b'data: {"type":"response.output_text.delta","delta":"early"}\n\n'
                )
            pause.set()
            release.wait(5)
            return
        if payload["stream"]:
            data = 'data: {"type":"response.output_text.delta","delta":"hello 世界"}\n\n'.encode()
            split = data.index("世".encode()) + 1
            write(data[:split])
            write(data[split:])
            write(b'data: {"type":"response.completed"}\n\n')
        else:
            write(
                b'{"output":[{"type":"message","content":[{"type":"output_text","text":"'
            )
            for _ in range(20):
                write(b"x" * 65536)
            write(b'"}]}]}')
        self.wfile.write(b"0\r\nX-Test-Trailer: ignored\r\n\r\n")


with (
    tempfile.TemporaryDirectory() as tmp,
    ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
):
    root = Path(tmp)
    server.stall = ""
    server.tunnels = server.posts = 0
    env = configure(root, server)
    env["OPENAI_API_KEY"] = "private-fixture"
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        for stream in (False, True):
            args = [binary, "exec", *(["--stream"] if stream else []), "-"]
            result = subprocess.run(
                args, input=b"y" * 2097152, env=env, capture_output=True, timeout=15
            )
            assert result.returncode == 0, result.stderr
            assert result.stdout == (
                ("hello 世界".encode() if stream else b"x" * 1310720) + b"\n"
            )
            assert seen[-1][0]["input"][-1]["content"] == "y" * 2097152
            assert seen[-1][1] == ["Bearer private-fixture"]
        for overrides in [
            {"CODEX_CA_CERTIFICATE": ""},
            {"CIB_HTTP_TRANSPORT": "invalid"},
            {"CIB_PROXY_POLICY": "invalid"},
            {"CIB_PROXY_POLICY": "system", "CIB_HTTP_TRANSPORT": "curl"},
        ]:
            r = subprocess.run(
                [binary, "exec", "hello"],
                env={**env, **overrides},
                capture_output=True,
                timeout=10,
            )
            assert (
                r.returncode != 0
                and not r.stdout
                and b"private-fixture" not in r.stderr
            )
        assert len(seen) == 2
        server.cert = Path(env["CODEX_CA_CERTIFICATE"])
        trusted = server.cert.read_bytes()
        with tempfile.TemporaryDirectory() as other:
            from types import SimpleNamespace

            alt = configure(other, SimpleNamespace(server_port=0))
            server.other = Path(alt["CODEX_CA_CERTIFICATE"]).read_bytes()
        policy = root / "policy"
        policy.write_text(allow)
        for stage, overrides, connections, posts in [
            ("chat", {}, 1, 2),
            ("chat", {"CIB_HTTP_REUSE": "0"}, 2, 2),
            ("chat", {"CIB_CONFIG_REQUIREMENTS_FILE": str(policy)}, 2, 2),
            ("rotate", {}, 2, 1),
            ("drop", {}, 1, 2),
        ]:
            seen.clear()
            server.tunnels = server.posts = 0
            server.stall = stage
            server.cert.write_bytes(trusted)
            result = subprocess.run(
                [binary, "chat"],
                input=b"one\ntwo\n/quit\n",
                env={**env, **overrides},
                capture_output=True,
                timeout=10,
            )
            # A second CONNECT may precede libcurl's pre-request callback.
            if stage == "drop":
                assert server.tunnels in (1, 2)
            else:
                assert server.tunnels == connections, (stage, server.tunnels)
            assert server.posts == len(seen) == posts, (
                stage,
                server.tunnels,
                len(seen),
                result.stderr,
            )
            assert all(headers == ["Bearer private-fixture"] for _, headers in seen)
            assert result.stdout == (b"ok\nok\n" if stage == "chat" else b"ok\n")
            assert (b"request failed" in result.stderr) == (stage != "chat"), (
                result.stderr
            )
        server.cert.write_bytes(trusted)
        for stage in ("upload", "headers", "body", "stream"):
            server.stall = stage
            pause.clear()
            release.clear()
            policy = root / "policy"
            policy.write_text(allow)
            env["CIB_CONFIG_REQUIREMENTS_FILE"] = str(policy)
            source = root / "input"
            source.write_bytes(b"y" * (4194304 if stage == "upload" else 8))
            args = [binary, "exec", *(["--stream"] if stage == "stream" else []), "-"]
            with (
                source.open("rb") as stdin,
                subprocess.Popen(
                    args,
                    env=env,
                    stdin=stdin,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                ) as proc,
            ):
                try:
                    assert pause.wait(5), stage
                    if stage == "stream":
                        import select

                        assert select.select([proc.stdout], [], [], 2)[0], (
                            "delta buffered until EOF"
                        )
                    new = root / "new"
                    new.write_text(deny)
                    new.replace(policy)
                    out, err = proc.communicate(timeout=3)
                    assert (
                        proc.returncode == 1
                        and b"application network policy revoked" in err
                    ), (stage, err)
                    assert out == (b"early" if stage == "stream" else b""), (
                        stage,
                        out[:80],
                    )
                finally:
                    release.set()
                    if proc.poll() is None:
                        proc.kill()
    finally:
        release.set()
        server.shutdown()
        worker.join()
print(
    "In-process HTTPS passed upload, backpressure, SSE, trust rotation, reuse, dropped replies, invalid mode and four revocation checks"
)
