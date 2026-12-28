"""Test the native CLI with synthetic platform settings and loopback-only sockets."""

import json
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from https_fixture import Tunnel, configure


class Handler(Tunnel, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_CONNECT(self):
        self.server.tunnels += 1
        super().do_CONNECT()

    def do_POST(self):
        json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.posts += 1
        body = b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    cmd = [
        "cc",
        "-Wall",
        "-Wextra",
        "-Werror",
        "tests/system_proxy.c",
        "-o",
        stage / "check",
    ]
    if sys.platform == "darwin":
        for framework in ("CFNetwork", "CoreFoundation", "SystemConfiguration"):
            cmd.extend(["-framework", framework])
    subprocess.run(cmd, check=True)
    subprocess.run([stage / "check"], timeout=10, check=True)
    for src in [
        *Path(".").glob("*.blood"),
        Path("package.lock"),
        Path("patch_fs.c"),
        Path("process_probe.c"),
    ]:
        shutil.copyfile(src, stage / src.name)
    shutil.copytree("crates", stage / "crates")
    (stage / "tests").mkdir()
    shutil.copyfile("tests/system_proxy.c", stage / "tests/system_proxy.c")
    shutil.copyfile("system_proxy.c", stage / "system_proxy.c")
    shutil.copyfile("tests/proxy_fixture.c", stage / "proxy_fixture.c")
    manifest = stage / "package.blood"
    manifest.write_text(
        manifest.read_text().replace('"system_proxy.c"', '"proxy_fixture.c"')
    )
    driver = Path("http_driver.c").read_text()
    assert driver.count("    SET(URL,dest);") == 1
    (stage / "http_driver.c").write_text(
        driver.replace(
            "    SET(URL,dest);",
            """    extern curl_socket_t local_only(void *, curlsocktype, struct curl_sockaddr *);
    SET(OPENSOCKETFUNCTION,local_only);
    SET(URL,dest);""",
        )
    )
    subprocess.run([sys.argv[1], "build", "-o", "fixture"], cwd=stage, check=True)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        env = configure(stage, server)
        env.update(
            CIB_PROXY_POLICY="system",
            OPENAI_API_KEY="fixture",
            FIXTURE_PORT=str(server.server_port),
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            cases = [{"FIXTURE_UNAVAILABLE": "1"}]
            if sys.platform == "darwin":
                cases.append({"HTTPS_PROXY": "http://127.0.0.1:1", "NO_PROXY": "*"})
            for overrides in cases:
                server.posts = server.tunnels = 0
                result = subprocess.run(
                    [stage / "fixture", "chat"],
                    input=b"one\ntwo\n/quit\n",
                    env={**env, **overrides},
                    capture_output=True,
                    timeout=15,
                )
                if (
                    result.returncode,
                    result.stdout,
                    result.stderr.count(b"fixture-lookup"),
                    server.tunnels,
                    server.posts,
                ) != (0, b"ok\nok\n", 1, 1, 2):
                    raise SystemExit((result, server.tunnels, server.posts))
        finally:
            server.shutdown()
    print("Platform resolution, environment fallback, route reuse and cache hit passed")
