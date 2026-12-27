"""Compare the linked and executable curl transports over one HTTPS fixture."""

import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from https_fixture import Tunnel, configure

binary = Path(sys.argv[1]).resolve()
seen = []


class Handler(Tunnel, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        seen.append(hashlib.sha256(body).digest())
        output = b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(output)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(output)


def trial(env, args, payload, turns):
    seen.clear()
    start = time.monotonic_ns()
    r = subprocess.run(
        [binary, *args],
        input=payload,
        env=env,
        timeout=15,
        capture_output=True,
        check=True,
    )
    elapsed = (time.monotonic_ns() - start) / 1e6
    assert r.stdout == b"ok\n" * turns and len(seen) == turns
    return elapsed, seen.copy()


report = {
    "machine": platform.machine(),
    "system": platform.system(),
    "samples": 9,
    "unit": "milliseconds",
    "workloads": {},
}
with (
    tempfile.TemporaryDirectory() as tmp,
    HTTPServer(("127.0.0.1", 0), Handler) as server,
):
    env = configure(tmp, server)
    env["OPENAI_API_KEY"] = "synthetic"
    curl = shutil.which("curl")
    if not curl:
        raise SystemExit("curl 8.3+ required")
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        for label, args, payload, turns in [
            ("exec", ["exec", "-"], b"hello", 1),
            ("exec_2MiB", ["exec", "-"], b"x" * (2 << 20), 1),
            ("chat_8_turns", ["chat"], b"hello\n" * 8 + b"/quit\n", 8),
        ]:
            rows = {"native": [], "curl": []}
            reference = None
            for i in range(report["samples"] + 1):
                for mode in list(rows) if i % 2 == 0 else list(reversed(rows)):
                    run_env = {**env, "CIB_HTTP_TRANSPORT": mode}
                    if mode == "curl":
                        run_env["PATH"] = os.path.dirname(curl)
                    ms, wire = trial(run_env, args, payload, turns)
                    if reference is None:
                        reference = wire
                    assert wire == reference, "wire mismatch"
                    if i:
                        rows[mode].append(ms)
            report["workloads"][label] = {
                name: round(statistics.median(samples), 2)
                for name, samples in rows.items()
            }
    finally:
        server.shutdown()
        worker.join()
print(json.dumps(report, indent=2))
