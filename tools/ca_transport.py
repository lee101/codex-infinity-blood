"""Run real curl over loopback TLS with isolated short-lived fixture roots."""

import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

binary = Path(sys.argv[1]).resolve()
curl = shutil.which("curl")
openssl = shutil.which("openssl")
if not curl or not openssl:
    raise SystemExit("curl and openssl are required")
requests = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        requests.append((self.path, self.headers.get("Authorization"), body["stream"]))
        output = (
            b'data: {"type":"response.output_text.delta","delta":"ok"}\n\ndata: {"type":"response.completed"}\n\n'
            if body["stream"]
            else b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
        )
        self.send_response(200)
        self.send_header("Content-Length", str(len(output)))
        self.end_headers()
        self.wfile.write(output)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    scratch = root / "scratch"
    scratch.mkdir()

    def issue(*args):
        subprocess.run(
            [openssl, *args],
            cwd=root,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=20,
        )

    for name in ["root", "wrong"]:
        issue(
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            f"/CN=CIB fixture {name}",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-addext",
            "keyUsage=critical,keyCertSign,cRLSign",
            "-keyout",
            f"{name}.key",
            "-out",
            f"{name}.pem",
        )
    issue(
        "req",
        "-new",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-subj",
        "/CN=localhost",
        "-keyout",
        "server.key",
        "-out",
        "server.csr",
    )
    (root / "extensions").write_text(
        "basicConstraints=CA:FALSE\nsubjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\n"
    )
    issue(
        "x509",
        "-req",
        "-in",
        "server.csr",
        "-CA",
        "root.pem",
        "-CAkey",
        "root.key",
        "-set_serial",
        "1",
        "-days",
        "1",
        "-extfile",
        "extensions",
        "-out",
        "server.pem",
    )
    issue(
        "x509",
        "-in",
        "root.pem",
        "-addtrust",
        "serverAuth",
        "-trustout",
        "-out",
        "trusted.pem",
    )
    (root / "mixed.pem").write_bytes(
        b"notes\n"
        + (root / "trusted.pem").read_bytes()
        + b"-----BEGIN X509 CRL-----\nAQID\n-----END X509 CRL-----\n"
        + (root / "wrong.pem").read_bytes()
    )
    (root / "bad.pem").write_bytes(
        b"-----BEGIN CERTIFICATE-----\nnot-a-certificate\n-----END CERTIFICATE-----\n"
    )
    (root / "link.pem").symlink_to("root.pem")
    (root / "too-large.pem").touch()
    os.truncate(root / "too-large.pem", 16777217)
    os.mkfifo(root / "fifo")
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(root / "server.pem", root / "server.key")
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        port = server.server_port
        marker = root / "invoked"
        launcher = root / "curl"
        launcher.write_text(f"""#!/usr/bin/env python3
import os,sys
from pathlib import Path
Path({str(marker)!r}).touch()
args=sys.argv[1:]
assert args[0]=='--disable' and args[-1]=='https://api.openai.com/v1/responses'
assert '--insecure' not in args and '-k' not in args and '--location' not in args
assert args[args.index('--proto')+1]=='=https'
if '--cacert' in args:
 ca=Path(args[args.index('--cacert')+1])
 assert ca.parent.parent==Path({str(scratch)!r})
 assert ca.parent.stat().st_mode & 0o077==0
 assert '--ca-native' in args and 'TRUSTED CERTIFICATE' not in ca.read_text()
 assert 'X509 CRL' not in ca.read_text()
host='127.0.0.1' if os.getenv('MISMATCH') else 'localhost'
args[-1]='https://'+host+':{port}/v1/responses'
args[1:1]=['--resolve','localhost:{port}:127.0.0.1']
os.execv({curl!r},[{curl!r},*args])
""")
        launcher.chmod(0o700)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            cases = [
                ("root.pem", None, True, True),
                ("trusted.pem", "wrong.pem", True, True),
                ("mixed.pem", "missing.pem", True, True),
                ("link.pem", None, True, True),
                ("", "root.pem", True, True),
                (None, "root.pem", True, True),
                ("wrong.pem", "root.pem", False, True),
                (None, None, False, True),
                ("bad.pem", "root.pem", False, False),
                ("missing.pem", "root.pem", False, False),
                ("too-large.pem", None, False, False),
                ("fifo", None, False, False),
                ("root.pem", None, False, True),
            ]
            for stream in [False, True]:
                for index, (primary, fallback, ok, spawned) in enumerate(cases):
                    env = {
                        "HOME": tmp,
                        "TMPDIR": str(scratch),
                        "NO_PROXY": "*",
                        "PATH": str(root) + os.pathsep + os.environ["PATH"],
                        "CIB_HTTP_TRANSPORT": "curl",
                        "OPENAI_API_KEY": "fixture-only",
                    }
                    for key, item in [
                        ("CODEX_CA_CERTIFICATE", primary),
                        ("SSL_CERT_FILE", fallback),
                    ]:
                        if item is not None:
                            env[key] = str(root / item) if item else ""
                    if index == len(cases) - 1:
                        env["MISMATCH"] = "1"
                    marker.unlink(missing_ok=True)
                    before = len(requests)
                    r = subprocess.run(
                        [binary, "exec", *(["--stream"] if stream else []), "hello"],
                        check=False,
                        env=env,
                        capture_output=True,
                        timeout=10,
                    )
                    if (
                        (r.returncode == 0) != ok
                        or r.stdout.strip() != (b"ok" if ok else b"")
                        or marker.exists() != spawned
                        or len(requests) != before + int(ok)
                    ):
                        raise ValueError(
                            (
                                index,
                                stream,
                                r.returncode,
                                marker.exists(),
                                len(requests) - before,
                                r.stdout,
                                r.stderr,
                            )
                        )
                    if (
                        b"fixture-only" in r.stderr
                        or str(root).encode() in r.stderr
                        or list(scratch.iterdir())
                    ):
                        raise ValueError(
                            (
                                "unexpected leak",
                                index,
                                stream,
                                r.stderr,
                                list(scratch.iterdir()),
                            )
                        )
                    if ok and requests[-1] != (
                        "/v1/responses",
                        "Bearer fixture-only",
                        stream,
                    ):
                        raise ValueError("unexpected request")
        finally:
            server.shutdown()
            worker.join()
    print(
        f"{len(cases) * 2} buffered and streaming TLS checks passed; {len(requests)} authenticated loopback requests"
    )
