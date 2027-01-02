"""Compare codex-responses-api-proxy CLI, OIDC preflight, stdin key validation, and live loopback proxy against Rust."""

import http.client
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle

OIDC_BASE = [
    "responses-api-proxy",
    "--github-oidc",
    "--oidc-audience", "https://api.openai.com/v1",
    "--identity-provider-id", "ip-test",
    "--service-account-id", "sa-test",
    "--github-oidc-request-url", "https://example.github.test/oidc?opaque=1",
]


def cases():
    # CLI parsing
    for argv in [
        ["proxy"],
        ["proxy", "--port", "0"],
        ["proxy", "--port", "8080", "--http-shutdown"],
        ["proxy", "--server-info", "/tmp/info.json", "--dump-dir", "/tmp/dumps"],
        ["proxy", "--upstream-url", "http://127.0.0.1:9000/v1/responses"],
        ["proxy", "--port=9090", "--upstream-url=https://api.openai.com/v1/responses"],
        OIDC_BASE,
        # Invalid CLI combinations
        ["proxy", "--github-oidc"],
        ["proxy", "--oidc-audience", "aud"],
        ["proxy", "--identity-provider-id", "ip"],
        ["proxy", "--service-account-id", "sa"],
        ["proxy", "--github-oidc-request-url", "https://example.test/oidc"],
        ["proxy", "--port", "70000"],
        ["proxy", "--port", "abc"],
        ["proxy", "--unknown-flag"],
        ["proxy", "--port", "1", "--port", "2"],
    ]:
        yield "parse_args", argv

    # Missing each single OIDC flag
    for flag in [
        "--oidc-audience",
        "--identity-provider-id",
        "--service-account-id",
        "--github-oidc-request-url",
    ]:
        pos = OIDC_BASE.index(flag)
        missing = list(OIDC_BASE)
        del missing[pos : pos + 2]
        yield "parse_args", missing

    # OIDC preflight validation (fails before reading stdin or touching network)
    yield "preflight_oidc", [*OIDC_BASE, "--upstream-url", "https://example.test/v1/responses"]
    for idx, val in [
        (OIDC_BASE.index("--oidc-audience") + 1, "   "),
        (OIDC_BASE.index("--identity-provider-id") + 1, ""),
        (OIDC_BASE.index("--service-account-id") + 1, "\t"),
        (OIDC_BASE.index("--github-oidc-request-url") + 1, " "),
        (OIDC_BASE.index("--github-oidc-request-url") + 1, "http://example.test?secret=sensitive"),
        (OIDC_BASE.index("--github-oidc-request-url") + 1, "https://name:sensitive@example.test/"),
        (OIDC_BASE.index("--github-oidc-request-url") + 1, "https://example.test/#sensitive"),
        (OIDC_BASE.index("--github-oidc-request-url") + 1, "sensitive"),
    ]:
        mut = list(OIDC_BASE)
        mut[idx] = val
        yield "preflight_oidc", mut


def exercise_live_proxy(binary, upstream_port, work_dir):
    info_path = work_dir / "server_info.json"
    dump_dir = work_dir / "dumps"
    proc = subprocess.Popen(
        [
            str(binary),
            "--serve",
            "--port", "0",
            "--server-info", str(info_path),
            "--http-shutdown",
            "--upstream-url", f"http://127.0.0.1:{upstream_port}/v1/responses",
            "--dump-dir", str(dump_dir),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None
        proc.stdin.write(b"sk-synthetic_parity_key-123\r\n")
        proc.stdin.flush()
        proc.stdin.close()

        deadline = time.time() + 10.0
        while not info_path.exists() or info_path.stat().st_size == 0:
            if proc.poll() is not None:
                stderr = proc.stderr.read().decode("utf-8", "replace")
                raise RuntimeError(f"proxy exited early ({proc.returncode}): {stderr}")
            if time.time() > deadline:
                raise TimeoutError("timed out waiting for server_info.json")
            time.sleep(0.02)

        info = json.loads(info_path.read_text())
        port = info["port"]
        assert isinstance(port, int) and port > 0 and isinstance(info["pid"], int) and info["pid"] > 0

        results = []
        # 1. Valid POST /v1/responses
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/v1/responses",
            body=b'{"model":"gpt-5.4"}',
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer caller-fake-token",
                "Cookie": "session=secret-cookie",
                "X-Codex-Test": "parity-1",
            },
        )
        r1 = conn.getresponse()
        b1 = r1.read()
        results.append(("post_ok", r1.status, r1.getheader("x-upstream-echo"), b1.decode()))
        conn.close()

        # 2. Disallowed GET /v1/responses -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/v1/responses")
        r2 = conn.getresponse()
        b2 = r2.read()
        results.append(("get_403", r2.status, b2.decode()))
        conn.close()

        # 3. Disallowed POST with query string -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/v1/responses?extra=1", body=b"{}")
        r3 = conn.getresponse()
        b3 = r3.read()
        results.append(("query_403", r3.status, b3.decode()))
        conn.close()

        # 4. Shutdown endpoint -> 200
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/shutdown")
        r4 = conn.getresponse()
        b4 = r4.read()
        results.append(("shutdown", r4.status, b4.decode()))
        conn.close()

        proc.wait(timeout=5)

        req_dumps = sorted(dump_dir.glob("*-request.json"))
        resp_dumps = sorted(dump_dir.glob("*-response.json"))
        assert len(req_dumps) == 1 and len(resp_dumps) == 1
        req_json = json.loads(req_dumps[0].read_text())
        resp_json = json.loads(resp_dumps[0].read_text())
        req_hdrs = {h["name"].lower(): h["value"] for h in req_json["headers"]}
        resp_hdrs = {h["name"].lower(): h["value"] for h in resp_json["headers"]}
        dump_summary = {
            "req_method": req_json["method"],
            "req_url": req_json["url"],
            "req_auth": req_hdrs.get("authorization"),
            "req_cookie": req_hdrs.get("cookie"),
            "req_custom": req_hdrs.get("x-codex-test"),
            "req_body": req_json["body"],
            "resp_status": resp_json["status"],
            "resp_set_cookie": resp_hdrs.get("set-cookie"),
            "resp_echo": resp_hdrs.get("x-upstream-echo"),
            "resp_body": resp_json["body"],
        }
        return results, dump_summary
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def verify_stdin_rejections(oracle, blood):
    count = 0
    for bad_input in [b"", b"\r\n", b"sk-bad!key\n", b"sk.dot\n", b"sk+plus\n", b"a" * 1017]:
        r_res = subprocess.run(
            [str(oracle), "--serve", "--port", "0"],
            input=bad_input,
            capture_output=True,
            timeout=5,
        )
        b_res = subprocess.run(
            [str(blood), "--serve", "--port", "0"],
            input=bad_input,
            capture_output=True,
            timeout=5,
        )
        if (r_res.returncode != 0) != (b_res.returncode != 0) or r_res.returncode == 0:
            raise ValueError(
                f"stdin rejection mismatch for {bad_input[:20]!r}: rust={r_res.returncode} blood={b_res.returncode}"
            )
        count += 1
    return count


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="responses-api-proxy-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-responses-api-proxy"],
            Path(__file__).resolve().with_name("responses_api_proxy_oracle.rs"),
            oracle,
            extra=("serde_json", "clap"),
        )
        blood = build_consumer(
            stage / "client",
            compiler,
            "responses_api_proxy_consumer.blood.in",
            "codex_responses_api_proxy",
            registry=("http", "tls", "tls.io"),
        )
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:6]:
                print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"responses_api_proxy: {len(failures)} of {size} checks differ")

        # Live loopback mock upstream server (strictly 127.0.0.1)
        seen_upstream = []

        class MockUpstream(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                seen_upstream.append(
                    (
                        self.path,
                        self.headers.get("Authorization"),
                        self.headers.get("X-Codex-Test"),
                        body.decode(),
                    )
                )
                payload = b'{"id":"resp_parity_ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Set-Cookie", "upstream-secret=1")
                self.send_header("X-Upstream-Echo", "echo-42")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), MockUpstream)
        upstream_port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            r_live = exercise_live_proxy(oracle, upstream_port, stage / "rust_live")
            b_live = exercise_live_proxy(blood, upstream_port, stage / "blood_live")
        finally:
            server.shutdown()
            server.server_close()

        if r_live != b_live:
            raise ValueError(f"live proxy mismatch:\nRust:  {r_live}\nBlood: {b_live}")
        if len(seen_upstream) != 2 or seen_upstream[0] != seen_upstream[1]:
            raise ValueError(f"upstream capture mismatch: {seen_upstream}")

        stdin_checks = verify_stdin_rejections(oracle, blood)
        total = size + len(r_live[0]) + 1 + stdin_checks
        accepted = sum(counts.values()) + len(r_live[0]) + 1
        print(
            f"responses_api_proxy: {total} Rust comparisons, {accepted} accepted, "
            f"{total - accepted} rejected (batch={size}, live_http={len(r_live[0])}, dump=1, stdin_reject={stdin_checks})"
        )


if __name__ == "__main__":
    main()
