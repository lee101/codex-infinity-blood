"""Send only synthetic credentials through real curl to an ephemeral loopback server."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from https_fixture import Tunnel, configure

native = sys.argv[2:] == ["--native"]
binary = Path(sys.argv[1]).resolve()
curl = shutil.which("curl")
if not native and not curl:
    raise SystemExit("curl 8.3+ required")
received = []
errors = [
    ("abc_123-4", "abc_123-4"),
    ("", "backup"),
    ("fixture-credential", ""),
    ("bad value", ""),
    ("a" * 129, ""),
]


statuses = (429, 401, 403, 500, 503)
advice = [
    ("12", b"(Retry-After: 12s)"),
    ("Thu, 01 Jan 1970 00:00:00 GMT", b"(Retry-After: 0s)"),
    ("fixture-credential", None),
    ("18446744073709551615", None),
    ("-1", None),
]


class Handler(Tunnel, BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        received.append(
            (
                self.path,
                self.headers,
                self.rfile.read(int(self.headers["Content-Length"])),
            )
        )
        request = json.loads(received[-1][2])
        if request["model"].startswith("redirect-"):
            self.send_response(int(request["model"].split("-")[1]))
            self.send_header("Location", "/fixture-new-location")
            self.send_header("Set-Cookie", "fixture-private")
            self.end_headers()
            self.wfile.write(
                b'data: {"type":"response.output_text.delta","delta":"fixture-body"}\n\ndata: {"type":"response.completed"}\n\n'
                if request["stream"]
                else b'{"output":[{"type":"message","content":[{"type":"output_text","text":"fixture-body"}]}]}'
            )
            return
        if request["model"] in ("declared-over", "chunked-over"):
            self.send_response(200)
            if request["model"] == "declared-over":
                self.send_header("Content-Length", str(2**24 + 1))
                self.end_headers()
                return
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            first = (
                b'data: {"type":"response.output_text.delta","delta":"ok"}\n\ndata: {"type":"response.completed"}\n\n'
                if request["stream"]
                else b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
            )
            try:
                for i in range(256):
                    chunk = (first if i == 0 else b"").ljust(65536, b" ")
                    self.wfile.write(b"10000\r\n" + chunk + b"\r\n")
                self.wfile.write(b"1\r\n \r\n0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # curl may close before the last chunk terminator.
            return
        if len(received) > 3:
            case = (len(received) - 4) % len(errors)
            self.send_response(statuses[case])
            self.send_header("Set-Cookie", "fixture-cookie")
            self.send_header("Retry-After", advice[case][0])
            self.send_header("Retry-After", "999")
            self.send_header("X-Request-ID", errors[case][0])
            self.send_header("X-Request-ID", "fixture-duplicate")
            self.send_header("X-OAI-Request-ID", "backup")
            self.end_headers()
            self.wfile.write(
                b'data: {"type":"response.output_text.delta","delta":"fixture-body"}\n\ndata: {"type":"response.completed"}\n\n'
            )
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(
            b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
        )


with (
    tempfile.TemporaryDirectory() as tmp,
    HTTPServer(("127.0.0.1", 0), Handler) as server,
):
    launcher = Path(tmp) / "curl"
    launcher.write_text(f"""#!/usr/bin/env python3
import os,sys
args=sys.argv[1:]
expected='https://eu.api.openai.com/v1/responses' if os.getenv('CIB_OPENAI_REGION')=='eu' else 'https://api.openai.com/v1/responses'
if args[-1]!=expected or args[0]!='--disable' or '--location' in args:
    sys.exit(2)
args[-1]='http://127.0.0.1:{server.server_port}/v1/responses'
args[args.index('--proto')+1]='=http'
os.execv({curl!r},[{curl!r},*args])
""")
    launcher.chmod(0o700)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        env = {
            "CIB_HTTP_TRANSPORT": "curl",
            "OPENAI_API_KEY": "fixture-credential",
            "OPENAI_ORGANIZATION": "fixture-org",
            "OPENAI_PROJECT": "fixture-{{OPENAI_API_KEY}}",
            "PATH": tmp + os.pathsep + os.environ["PATH"],
            "HOME": tmp,
            "NO_PROXY": "*",
        }
        if native:
            launcher.unlink()
            env.pop("CIB_HTTP_TRANSPORT")
            env.update(configure(tmp, server))
        for value in [env["OPENAI_PROJECT"], "bad\r\nx-injected: value", " \t"]:
            result = subprocess.run(
                [binary, "exec", "hello"],
                env={
                    **env,
                    "OPENAI_PROJECT": value,
                    "CIB_OPENAI_REGION": "eu" if value == env["OPENAI_PROJECT"] else "",
                },
                capture_output=True,
                check=True,
                timeout=15,
            )
            if result.stdout.strip() != b"ok" or b"fixture-" in result.stderr:
                raise SystemExit("unexpected native request output")
        for flags in ([], ["--stream"]):
            for status, (_, expected), (_, wait) in zip(
                statuses, errors, advice, strict=True
            ):
                result = subprocess.run(
                    [binary, "exec", *flags, "hello"],
                    check=False,
                    env={**env, "OPENAI_PROJECT": ""},
                    capture_output=True,
                    timeout=15,
                )
                if (
                    result.returncode != 1
                    or result.stdout
                    or b"fixture-" in result.stderr
                    or f"(HTTP {status})".encode() not in result.stderr
                    or (b"request ID " in result.stderr) != bool(expected)
                    or expected.encode() not in result.stderr
                    or (b"Retry-After" in result.stderr) != bool(wait)
                    or (wait and wait not in result.stderr)
                    or b"999s" in result.stderr
                ):
                    raise SystemExit(
                        f"unexpected synthetic HTTP error output {result!r}"
                    )
        for flags in ([], ["--stream"]):
            for model in ("declared-over", "chunked-over"):
                result = subprocess.run(
                    [binary, "exec", *flags, "-m", model, "hello"],
                    check=False,
                    env={**env, "OPENAI_PROJECT": ""},
                    capture_output=True,
                    timeout=15,
                )
                if (
                    result.returncode != 1
                    or b"16 MiB" not in result.stderr
                    or b"fixture-" in result.stderr
                    or (not flags and result.stdout)
                ):
                    raise SystemExit(f"unexpected {model} {flags} result {result!r}")
        for status in (301, 302, 303, 307, 308):
            for flags in ([], ["--raw-response"], ["--stream"]):
                result = subprocess.run(
                    [binary, "exec", *flags, "-m", f"redirect-{status}", "hello"],
                    env={**env, "OPENAI_PROJECT": ""},
                    capture_output=True,
                    timeout=15,
                )
                if (
                    result.returncode != 1
                    or result.stdout
                    or result.stderr != b"cib: HTTP redirect refused\n"
                ):
                    raise SystemExit(f"unexpected redirect {status} {flags} {result!r}")
    finally:
        server.shutdown()
        worker.join()
if len(received) != 3 + 2 * len(errors) + 4 + 15:
    raise SystemExit("missing local requests")
for i, (path, headers, payload) in enumerate(received):
    if (
        path != "/v1/responses"
        or json.loads(payload)["input"][-1]["content"] != "hello"
        or json.loads(payload)["stream"]
        != (
            3 + len(errors) <= i < 3 + 2 * len(errors)
            or 5 + 2 * len(errors) <= i < 7 + 2 * len(errors)
            or (i >= 7 + 2 * len(errors) and (i - 7 - 2 * len(errors)) % 3 == 2)
        )
        or b"fixture-" in payload
    ):
        raise SystemExit("unexpected request target or body")
    if headers.get_all("authorization") != ["Bearer " + env["OPENAI_API_KEY"]]:
        raise SystemExit("incorrect authorization header")
    if headers.get_all("openai-organization") != [env["OPENAI_ORGANIZATION"]]:
        raise SystemExit("incorrect organization")
    if (
        headers.get_all("openai-project")
        != ([env["OPENAI_PROJECT"]] if i == 0 else None)
        or "x-injected" in headers
    ):
        raise SystemExit("unexpected selector expansion")
print(
    f"{len(received)} loopback {'libcurl' if native else 'curl'} requests matched expected headers and body"
)
