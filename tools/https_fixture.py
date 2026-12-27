"""Loopback-only HTTPS tunnel fixture. No DNS, forwarding or public listener."""

import shutil
import ssl
import subprocess
from pathlib import Path


def configure(root, server):
    root = Path(root)
    cert = root / "test.pem"
    key = root / "test.key"
    openssl = shutil.which("openssl")
    if not openssl:
        raise RuntimeError("openssl required for the loopback certificate")
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=api.openai.com",
            "-addext",
            "subjectAltName=DNS:api.openai.com,DNS:eu.api.openai.com",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        capture_output=True,
        timeout=15,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    key.unlink()
    server.context = context
    return {
        "HTTPS_PROXY": f"http://127.0.0.1:{server.server_port}",
        "NO_PROXY": "",
        "CODEX_CA_CERTIFICATE": str(cert),
        "PATH": str(root),
        "HOME": str(root),
    }


class Tunnel:
    def do_CONNECT(self):
        if self.path not in ("api.openai.com:443", "eu.api.openai.com:443"):
            self.send_error(403)
            return
        self.send_response_only(200, "Connection established")
        self.end_headers()
        self.close_connection = True
        self.connection.settimeout(10)
        try:
            with self.server.context.wrap_socket(
                self.connection, server_side=True
            ) as tls:
                type(self)(tls, self.client_address, self.server)
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            pass
