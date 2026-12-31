"""Compare public LM Studio calls with Rust using isolated CLI and loopback fixtures."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def oracle(stage, root):
    project = stage / "rust"
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(
        Path(__file__).with_name("lmstudio_oracle.rs"), project / "src/main.rs"
    )
    (project / "Cargo.toml").write_text(f"""[package]
name="lmstudio-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-lmstudio={{path={json.dumps(str(root / "lmstudio"))}}}
codex-http-client={{path={json.dumps(str(root / "http-client"))}}}
tokio={{version="1",features=["rt","time","macros"]}}
serde_json="1"
[profile.dev]
debug=0
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=600,
    )
    return target / "debug/lmstudio-oracle"


def consumer(stage, blood):
    project = stage / "consumer"
    crate = Path("crates/codex_lmstudio")
    shutil.copytree(
        crate, project / crate, ignore=shutil.ignore_patterns("*tests.blood")
    )
    (project / "workspace.blood").write_text(
        'Workspace { members: [".","crates/*"], toolchain: "0.0.24" }\n'
    )
    shutil.copyfile(
        Path(__file__).with_name("lmstudio_consumer.blood.in"), project / "main.blood"
    )
    (project / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", '
        'deps: [Dep { name: "codex_lmstudio", caps: [] }], '
        "caps: [.Process,.Fs,.Env,.Stdio] }\n"
    )
    subprocess.run(
        [blood, "build", "-o", "probe"], cwd=project, check=True, timeout=180
    )
    return project / "probe"


@dataclass(frozen=True)
class Case:
    name: str
    mode: str = "ensure"
    model: str | None = None
    check: int = 200
    listing: int = 200
    body: str = '{"data":[]}'
    post: int = 200
    cli: str = "absent"


CASES = [
    Case("present", body='{"data":[{"id":"openai/gpt-oss-20b"}]}'),
    Case("slow-headers", "fetch", body='{"data":[{"id":"slow"}]}'),
    Case("empty-name", model="", body='{"data":[{"id":""}]}'),
    Case("case-sensitive", model="Chosen", body='{"data":[{"id":"chosen"}]}', cli="path"),
    Case("missing", cli="path"),
    Case("fallback", model='space "quote" 猫; echo', cli="home"),
    Case("failed-get", cli="fail"),
    Case("no-cli"),
    Case("bad-json", body="not JSON"),
    Case("bad-list", body='{"data":{}}'),
    Case("list-failed", listing=503),
    Case("load-failed", body='{"data":[{"id":"openai/gpt-oss-20b"}]}', post=503),
    Case("refused", check=0),
    Case("unavailable", check=503),
    Case(
        "fetch-ids",
        "fetch",
        body='{"data":[null,{},{"id":4},{"id":"a"},{"id":"a"},{"id":"猫"}]}',
    ),
    Case("fetch-no-data", "fetch", body="{}"),
    Case("fetch-status", "fetch", listing=503),
    Case("load-ok", "load", "chosen", post=204),
    Case("load-status", "load", "chosen", post=503),
    Case("get", "download", "chosen", cli="path"),
]


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def do_GET(self):
        seen = self.server.seen
        case = self.server.case
        status = case.listing if seen else case.check
        if case.name == "slow-headers" and not seen:
            # The five-second budget applies to connecting, not response headers.
            time.sleep(5.25)
        seen.append(("GET", self.path))
        self.respond(status, case.body.encode())

    def do_POST(self):
        directory = self.server.directory
        size = int(self.headers["Content-Length"])
        data = json.loads(self.rfile.read(size))
        self.server.seen.append(
            ("POST", self.path, self.headers.get_content_type(), data)
        )
        self.respond(self.server.case.post, b"")
        (directory / "post.seen").touch()

    def respond(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def run(binary, directory, server, closed_port, case):
    directory.mkdir()
    path = directory / "bin"
    path.mkdir()
    home = directory / ".lmstudio/bin"
    home.mkdir(parents=True)
    # PATH must win over a simultaneously available home fallback.
    for source, dest in [("path", path), ("home", home)]:
        if case.cli == "absent" or (case.cli == "home" and source == "path"):
            continue
        cli = dest / "lms"
        status = 7 if case.cli == "fail" else 0
        cli.write_text(
            f'#!/bin/sh\nprintf "%s\\0" {source} "$@" > argv\nexit {status}\n'
        )
        cli.chmod(0o700)
    server.case, server.directory, server.seen = case, directory, []
    port = server.server_port if case.check else closed_port
    args = [binary, case.mode, f"http://127.0.0.1:{port}/v1///"]
    if case.model is not None:
        args.append(case.model)
    result = subprocess.run(
        args,
        env={"HOME": str(directory), "PATH": str(path), "LANG": "C"},
        cwd=directory,
        text=True,
        capture_output=True,
        check=False,
        timeout=12,
    )
    if result.returncode:
        raise AssertionError((case.name, binary, result.returncode, result.stderr))
    output = result.stdout.rstrip("\n")
    if case.mode == "fetch" and output.startswith("["):
        output = json.loads(output)
    argv = directory / "argv"
    return output, server.seen, argv.read_bytes() if argv.exists() else None


def main(stage, root, blood):
    rust = oracle(stage, root)
    probe = consumer(stage, blood)
    with HTTPServer(("127.0.0.1", 0), Handler) as server, socket.socket() as closed:
        # Reserve a non-listening port so the refused case cannot hit another service.
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for case in CASES:
                want = run(rust, stage / f"rust-{case.name}", server, port, case)
                got = run(probe, stage / f"blood-{case.name}", server, port, case)
                if got != want:
                    raise AssertionError((case.name, want, got))
        finally:
            server.shutdown()
            thread.join()
    print(
        f"Matched {len(CASES)} Rust LM Studio cases (results, HTTP exchanges and lms argv)"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
