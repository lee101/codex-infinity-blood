"""Compare public Ollama calls with Rust using isolated CLI and loopback fixtures."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def oracle(stage, root):
    project = stage / "rust"
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(
        Path(__file__).with_name("ollama_oracle.rs"), project / "src/main.rs"
    )
    (project / "Cargo.toml").write_text(f"""[package]
name="ollama-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-ollama={{path={json.dumps(str(root / "ollama"))}}}
codex-http-client={{path={json.dumps(str(root / "http-client"))}}}
tokio={{version="1",features=["rt","time","macros"]}}
serde_json="1"
futures="0.3"
[profile.dev]
debug=0
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=600,
    )
    return target / "debug/ollama-oracle"


def consumer(stage, blood):
    project = stage / "consumer"
    crate = Path("crates/codex_ollama")
    shutil.copytree(
        crate, project / crate, ignore=shutil.ignore_patterns("*tests.blood")
    )
    (project / "workspace.blood").write_text(
        'Workspace { members: [".","crates/*"], toolchain: "0.0.24" }\n'
    )
    shutil.copyfile(
        Path(__file__).with_name("ollama_consumer.blood.in"), project / "main.blood"
    )
    (project / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", '
        'deps: [Dep { name: "codex_ollama", caps: [] }], '
        "caps: [.Process,.Clock,.Env,.Stdio] }\n"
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
    path: str = "/v1///"
    check: int = 200
    listing: int = 200
    body: str = '{"models":[]}'
    post: int = 200
    pull: str = '{"status":"success"}\n'


CASES = [
    Case("refused", check=0),
    Case("unavailable", check=503),
    Case("installed", body='{"models":[{"name":"gpt-oss:20b"}]}'),
    Case("native", path="/", body='{"models":[{"name":"gpt-oss:20b"}]}'),
    Case("repeated", path="/prefix/v1/v1/"),
    Case("missing"),
    Case(
        "reporter",
        pull=(
            '{"status":"Pulling Manifest"}\n{"status":"猫"}\n'
            '{"digest":"a","total":1073741824,"completed":0}\n'
            '{"digest":"b","total":536870912}\n'
            '{"digest":"a","total":2147483648}\n'
            '{"status":"ok"}\n{"status":"success"}\n'
        ),
    ),
    Case("empty-name", model="", body='{"models":[{"name":""}]}'),
    Case("case-sensitive", model="Chosen", body='{"models":[{"name":"chosen"}]}'),
    Case("escaped", model='space "quote" 猫; echo'),
    Case("bad-list", body="invalid"),
    Case("bad-shape", body='{"models":{}}'),
    Case("list-failed", listing=503),
    Case("pull-failed", post=503),
    Case("pull-error", pull='{"error":"not found"}\n'),
    Case("pull-eof", pull='{"status":"success"}'),
    Case("pull-unexpected-eof", pull='{"status":"loading"}\n'),
    Case("raw-success", "pull"),
    Case(
        "raw-both", "pull", pull='{"status":"success","completed":1,"error":"oops"}\n'
    ),
    Case("raw-error", "pull", pull='{"error":"broken"}\n{"status":"success"}\n'),
    Case("raw-post-failed", "pull", post=400),
    Case("raw-eof", "pull", pull='{"status":"missing-newline"}'),
    Case(
        "raw-surrogates",
        "pull",
        pull=(
            '{"status":"\\uD83D"}\n{"error":"\\ude03"}\n'
            '{"status":"\\uD83D\\uDE03"}\n{"status":"\\\\uD83D"}\n'
            '{"status":"success"}\n'
        ),
    ),
    Case(
        "raw-numbers",
        "pull",
        pull=(
            '{"total":-0,"completed":1.0}\n{"total":1.0e5}\n'
            '{"total":1e0}\n{"total":1.0}\n{"total":0,"completed":1}\n'
            '{"total":18446744073709551616,"status":"large"}\n'
            '{"total":1e800,"status":"invalid"}\n'
        ),
    ),
    Case(
        "raw-progress",
        "pull",
        pull=(
            '\r\nnot JSON\nnull\n{"status":"猫","digest":"abc","completed":1,"total":3}\r\n'
            '{"completed":-1,"total":12.5}\n{"total":18446744073709551615}\n'
            '{"digest":1,"completed":0}\n{"status":"success"}\n{"error":"ignore"}\n'
        ),
    ),
    Case(
        "fetch",
        "fetch",
        body='{"models":[null,{},{"name":4},{"name":"a"},{"name":"a"},{"name":"猫"}]}',
    ),
    Case("fetch-empty", "fetch", body="{}"),
    Case("fetch-invalid", "fetch", body="invalid"),
    Case("fetch-surrogate", "fetch", body='{"models":[{"name":"\\uD800"}]}'),
    Case("fetch-non-success", "fetch", listing=503),
    Case("version-none", "version", body="{}"),
    Case("version-invalid", "version", body="invalid"),
    Case("version-non-success", "version", listing=404),
    Case("supported-non-success", "supported", listing=500),
]
for mode in ("version", "supported"):
    for i, version in enumerate(
        (
            None,
            4,
            "0.0.0",
            "0.0.0+build",
            "0.0.0-dev",
            "0.13.3",
            "0.13.4-rc.2",
            "0.13.4",
            "0.13.4+dev",
            "0.13.5-pre+local",
            "1.0.0",
            " vv0.12.1 ",
            "V0.12.1",
            "0.01.0",
            "0.13",
            "0.13.2-01",
            "0.13.2+x..y",
            "0.13.2+001",
            "18446744073709551615.0.0",
            "18446744073709551616.0.0",
            "0.0.0-猫",
        )
    ):
        CASES.append(Case(f"{mode}-{i}", mode, body=json.dumps({"version": version})))


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def do_GET(self):
        seen = self.server.seen
        case = self.server.case
        status = case.listing if seen else case.check
        seen.append(("GET", self.path))
        self.respond(status, case.body.encode())

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append(
            ("POST", self.path, self.headers.get_content_type(), data)
        )
        self.respond(self.server.case.post, self.server.case.pull.encode())

    def respond(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def run(binary, server, closed_port, case):
    server.case, server.seen = case, []
    port = server.server_port if case.check else closed_port
    args = [binary, case.mode, f"http://127.0.0.1:{port}{case.path}"]
    if case.model is not None:
        args.append(case.model)
    result = subprocess.run(
        args,
        env={"LANG": "C"},
        capture_output=True,
        check=False,
        timeout=12,
    )
    if result.returncode:
        raise AssertionError((case.name, binary, result.returncode, result.stderr))
    output = result.stdout.decode().rstrip("\n")
    if case.mode in ("fetch", "pull") and output.startswith("["):
        output = json.loads(output)
    return output, server.seen, result.stderr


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
                want = run(rust, server, port, case)
                got = run(probe, server, port, case)
                if got != want:
                    raise AssertionError((case.name, want, got))
        finally:
            server.shutdown()
            thread.join()
    print(
        f"Matched {len(CASES)} Rust Ollama cases (results, pull events, stderr and HTTP exchanges)"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
