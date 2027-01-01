"""Exercise the published transport against local HTTP/1.1, not a CLI shim."""

import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from libraries import HTTP_DIR


class Fixture(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 5

    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:
            # An early close may arrive while reading the next keep-alive head.
            pass

    def do_GET(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.seen.append((self.command, self.path, self.headers.get("Authorization"), data))
        headers = {}
        status, body = 200, b"ok"
        if self.path == "/submit":
            status, body = 303, b"redirect"
            headers["Location"] = self.server.destination + "/done"
        elif self.path == "/chunked":
            headers["Transfer-Encoding"] = "chunked"
            body = b"2\r\nhe\r\n3\r\nllo\r\n0\r\n\r\n"
        elif self.path == "/large":
            body = b"oversized"
        elif self.path == "/retry":
            status, body = 429, b"caf\xe9"
            headers.update({"Content-Type": "text/plain; charset=windows-1252", "Retry-After": "5"})
        elif self.path == "/no-replay":
            status, body = 307, b""
            headers["Location"] = "/must-not-send"
        elif self.path == "/slow":
            time.sleep(0.8)
        elif self.path == "/slow-diagnostic":
            status = 503
        elif self.path not in ("/done", "/slow-body"):
            status = 404
        try:
            self.send_response(status)
            self.send_header("X-Request-ID", self.path)
            if "Transfer-Encoding" not in headers:
                self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if self.path in ("/slow-body", "/slow-diagnostic"):
                time.sleep(0.6)
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # The deadline / length probes deliberately close the connection.
            pass

    do_POST = do_GET

    def log_message(self, *args):
        pass


def run(exe):
    with (ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as origin,
          ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as other):
        seen = origin.seen = other.seen = []
        origin.destination = f"http://127.0.0.1:{other.server_port}"
        threads = []
        for server in (origin, other):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)
        try:
            subprocess.run([exe, f"http://127.0.0.1:{origin.server_port}"], check=True, timeout=15)
        finally:
            for server, thread in zip((origin, other), threads):
                server.shutdown()
                thread.join()
        assert seen == [
            ("POST", "/submit", "Bearer fixture", b"hello"),
            ("GET", "/done", None, b""),
            ("GET", "/chunked", None, b""),
            ("GET", "/chunked", None, b""),
            ("GET", "/large", None, b""),
            ("GET", "/retry", None, b""),
            ("POST", "/no-replay", None, b'"private"'),
            ("GET", "/slow", None, b""),
            ("GET", "/slow-diagnostic", None, b""),
            ("GET", "/slow-body", None, b""),
        ], seen
        print("Blood HTTP transport: real redirects, bounded streaming, private bodies, 429s and deadlines passed")


def main():
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        shutil.copytree(HTTP_DIR, stage / HTTP_DIR, ignore=shutil.ignore_patterns("*_tests.blood"))
        for name in ("workspace.blood", "package.lock"):
            shutil.copyfile(name, stage / name)
        (stage / "package.blood").write_text("""Package {
    name: "consumer", entry: "consumer.main"
    deps: [
        Dep { name: "codex_http_client", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
}
""")
        shutil.copyfile(Path(__file__).with_suffix(".blood.in"), stage / "main.blood")
        subprocess.run([sys.argv[1], "build", "-o", "consumer"], cwd=stage, check=True)
        run(stage / "consumer")


if __name__ == "__main__":
    main()
