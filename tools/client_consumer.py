"""Connect the Blood provider, transport and retry loop over a local socket."""

import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from client_parity import stage_consumer


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get_all("X-Attempt")))
        if len(self.server.seen) == 1:
            self.send_response(429)
            self.send_header("Retry-After", "0")
            body = b"limited"
        else:
            self.send_response(200)
            body = b"accepted"
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main(blood):
    with tempfile.TemporaryDirectory() as tmp:
        stage = stage_consumer(Path(tmp), executable=True)
        fixtures = Path(__file__).parent
        for name in ("route_exchange", "client_exchange"):
            (stage / f"{name}.blood").write_bytes(
                (fixtures / f"{name}.blood.in").read_bytes()
            )
        subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.seen = []
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                subprocess.run(
                    [stage / "probe", f"http://127.0.0.1:{server.server_port}/v1/"],
                    cwd=stage,
                    check=True,
                    timeout=15,
                )
            finally:
                server.shutdown()
                thread.join()
            assert server.seen == [("/v1/test", ["0"]), ("/v1/test", ["1"])], (
                server.seen
            )
            print("Loopback: provider -> HTTP 429 -> fresh GET -> HTTP 200")


if __name__ == "__main__":
    main(sys.argv[1])
