"""Compare codex-workload-identity config, SPIFFE validation, token exchange, and two-hop grant exchange against Rust."""

import base64
import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

from native_parity import verify

ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"
WAG = "urn:ietf:params:oauth:token-type:wag"
PLATFORM = "https://platform.example"
BROKER_ISS = "https://broker.example/tenant/"
PARTNER = "https://partner.example/oauth"


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def wag_jwt(claims: dict, header: dict | None = None) -> str:
    hdr = header or {"typ": "application/oauth-wag+jwt", "alg": "ES256"}
    return f"{b64u(json.dumps(hdr, separators=(',', ':')).encode())}.{b64u(json.dumps(claims, separators=(',', ':')).encode())}.c2ln"


def make_handler(routes: dict):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("content-length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            params = dict(parse_qsl(raw, keep_blank_values=True))
            entry = routes.get(self.path)
            if entry is None:
                self.send_response(404)
                self.end_headers()
                return
            status, body = entry(params) if callable(entry) else entry
            if isinstance(body, (dict, list)):
                payload = json.dumps(body).encode("utf-8")
            else:
                payload = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    return Handler


def start_mock_server():
    now = int(time.time())

    def grant_ok_first(_params):
        tok = wag_jwt({
            "iss": PLATFORM,
            "sub": "job",
            "aud": BROKER_ISS,
            "jti": "one",
            "iat": now,
            "exp": now + 30,
        })
        return 200, {
            "access_token": tok,
            "token_type": "n_a",
            "issued_token_type": WAG,
            "expires_in": 30,
            "expires_at": now + 30,
            "wif_product": "chatgpt",
            "chatgpt_account_id": "ws",
        }

    def grant_ok_second(_params):
        tok = wag_jwt({
            "iss": BROKER_ISS,
            "sub": "spiffe://enterprise.example/job",
            "aud": PARTNER,
            "jti": "two",
            "iat": now,
            "exp": now + 30,
            "platform_iss": PLATFORM,
        })
        return 200, {
            "access_token": tok,
            "token_type": "N_A",
            "issued_token_type": WAG,
            "expires_in": 30,
        }

    def grant_bad_second_jti(_params):
        tok = wag_jwt({
            "iss": BROKER_ISS,
            "sub": "spiffe://enterprise.example/job",
            "aud": PARTNER,
            "jti": "one",
            "iat": now,
            "exp": now + 30,
            "platform_iss": PLATFORM,
        })
        return 200, {
            "access_token": tok,
            "token_type": "N_A",
            "issued_token_type": WAG,
            "expires_in": 30,
        }

    def grant_bad_second_ttl(_params):
        tok = wag_jwt({
            "iss": BROKER_ISS,
            "sub": "spiffe://enterprise.example/job",
            "aud": PARTNER,
            "jti": "two",
            "iat": now,
            "exp": now + 31,
            "platform_iss": PLATFORM,
        })
        return 200, {
            "access_token": tok,
            "token_type": "N_A",
            "issued_token_type": WAG,
            "expires_in": 31,
        }

    def grant_scoped_first(_params):
        status, doc = grant_ok_first(_params)
        doc["scope"] = "builds.read"
        return status, doc

    routes = {
        "/chatgpt": (200, {
            "access_token": "tok-chatgpt-1",
            "issued_token_type": ACCESS_TOKEN_TYPE,
            "token_type": "Bearer",
            "expires_in": 600,
            "scope": "openid profile",
            "chatgpt_account_id": "workspace-one",
            "chatgpt_account_user_id": "membership-one",
            "user_id": "user-one",
            "chatgpt_plan_type": "enterprise",
        }),
        "/chatgpt_explicit": (200, {
            "access_token": "tok-chatgpt-2",
            "issued_token_type": ACCESS_TOKEN_TYPE,
            "token_type": "bearer",
            "expires_in": 300,
            "wif_product": "chatgpt",
            "scope": "openid",
            "chatgpt_account_id": "ws-2",
            "chatgpt_account_user_id": "u-2",
            "user_id": "uid-2",
        }),
        "/api": (200, {
            "access_token": "tok-api-1",
            "issued_token_type": ACCESS_TOKEN_TYPE,
            "token_type": "Bearer",
            "expires_in": 600,
            "wif_product": "api",
            "api_organization_id": "org-one",
            "api_project_id": "proj-one",
            "user_id": "sa-one",
        }),
        "/bad_product": (200, {
            "access_token": "tok-bad",
            "issued_token_type": ACCESS_TOKEN_TYPE,
            "token_type": "Bearer",
            "expires_in": 600,
            "wif_product": "unknown",
            "scope": "openid",
            "chatgpt_account_id": "ws",
            "chatgpt_account_user_id": "u",
            "user_id": "uid",
        }),
        "/bad_dup_keys": (
            200,
            '{"access_token":"a","access_token":"b","issued_token_type":"urn:ietf:params:oauth:token-type:access_token","token_type":"Bearer","expires_in":60,"scope":"s","chatgpt_account_id":"w","chatgpt_account_user_id":"m","user_id":"u"}',
        ),
        "/bad_array": (200, '["a",60,"b","Bearer"]'),
        "/bad_ttl_zero": (200, {
            "access_token": "tok-zero",
            "issued_token_type": ACCESS_TOKEN_TYPE,
            "token_type": "Bearer",
            "expires_in": 0,
            "scope": "openid",
            "chatgpt_account_id": "ws",
            "chatgpt_account_user_id": "u",
            "user_id": "uid",
        }),
        "/bad_ttl_over": (200, {
            "access_token": "tok-over",
            "issued_token_type": ACCESS_TOKEN_TYPE,
            "token_type": "Bearer",
            "expires_in": 3601,
            "scope": "openid",
            "chatgpt_account_id": "ws",
            "chatgpt_account_user_id": "u",
            "user_id": "uid",
        }),
        "/err_401": (401, '{"error":"unauthorized"}'),
        "/err_503": (503, '{"error":"unavailable"}'),
        "/grant_first": grant_ok_first,
        "/grant_first_scoped": grant_scoped_first,
        "/grant_second": grant_ok_second,
        "/grant_second_dup_jti": grant_bad_second_jti,
        "/grant_second_long_ttl": grant_bad_second_ttl,
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(routes))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def cases(base_url: str, tmp_dir: Path):
    # 1. WorkloadIdentityConfig::new
    for rule_id, path, ctx in [
        ("idpm_rule_one", "/tmp/tok.jwt", None),
        ("  rule_two  ", "/abs/path", "raw-ctx"),
        ("", "/tmp/tok.jwt", None),
        ("   ", "/tmp/tok.jwt", None),
        ("rule_one", "relative/tok.jwt", None),
    ]:
        yield "config", [rule_id, path, ctx]

    # 2. SpiffeWorkloadApi::new
    for endpoint, aud, sid in [
        ("unix:///tmp/agent.sock", "codex-test", None),
        ("unix:/tmp/agent.sock", "codex-test", "spiffe://example.org/workload"),
        ("unix:///tmp/agent%20socket", "codex-test", "SPIFFE://EXAMPLE.ORG/MyApp"),
        ("unix:///tmp/a/../b.sock", "aud", "spiffe://a-b.c_d/1-2.3_4"),
        ("tcp://127.0.0.1:8080", "aud", None),
        ("unix://host/tmp/a.sock", "aud", None),
        ("unix:///", "aud", None),
        ("unix:rel/sock", "aud", None),
        ("unix:///tmp/a?q=1", "aud", None),
        ("unix:///tmp/a#frag", "aud", None),
        ("unix:///tmp/a%00b", "aud", None),
        ("http://localhost/a", "aud", None),
        ("unix:///tmp/a.sock", "", None),
        ("unix:///tmp/a.sock", "   ", None),
        ("unix:///tmp/a.sock", "a\x00b", None),
        ("unix:///tmp/a.sock", "aud", "https://example.org/w"),
        ("unix:///tmp/a.sock", "aud", "spiffe://"),
        ("unix:///tmp/a.sock", "aud", "spiffe://example.org/trailing/"),
        ("unix:///tmp/a.sock", "aud", "spiffe://example.org//empty"),
        ("unix:///tmp/a.sock", "aud", "spiffe://example.org/./dot"),
        ("unix:///tmp/a.sock", "aud", "spiffe://example.org/../dotdot"),
        ("unix:///tmp/a.sock", "aud", "spiffe://bad!domain/w"),
        ("unix:///tmp/a.sock", "aud", "spiffe://example.org/bad$seg"),
        ("unix:///tmp/a.sock", "aud", "spiffe://" + "a" * 256 + "/w"),
    ]:
        yield "spiffe_api", [endpoint, aud, sid]

    # 3. Token URL validation
    for url in [
        "https://auth.example.com/oauth/token",
        "http://127.0.0.1:8080/oauth/token",
        "http://127.0.0.2/oauth/token",
        "http://localhost:9000/oauth/token",
        "http://LOCALHOST/oauth/token",
        "http://[::1]:8080/oauth/token",
        "http://auth.example.com/oauth/token",
        "https://user@auth.example.com/oauth/token",
        "https://user:pass@auth.example.com/oauth/token",
        "https://auth.example.com/oauth/token?a=1",
        "https://auth.example.com/oauth/token#frag",
        "ftp://auth.example.com/oauth/token",
    ]:
        yield "token_url", url

    # 4. Error Display & is_transient across all variants
    for kind, arg in [
        ("invalid_rule", 0),
        ("rel_path", 0),
        ("invalid_assertion", 0),
        ("too_large", 0),
        ("invalid_spiffe_endpoint", 0),
        ("invalid_spiffe_audience", 0),
        ("invalid_spiffe_id", 0),
        ("unsupported_spiffe", 0),
        ("spiffe_unavail", 0),
        ("ambiguous_spiffe", 0),
        ("file_not_found", 0),
        ("file_denied", 0),
        ("file_other", 0),
        ("http_cfg", 0),
        ("invalid_url", 0),
        ("exchange_unavail", 0),
        ("exchange_tls", 0),
        ("invalid_response", 0),
        *[("exchange_rejected", code) for code in [400, 401, 403, 408, 429, 500, 502, 503, 599]],
        *[("spiffe_rejected", code) for code in range(17)],
    ]:
        yield "error_props", [kind, arg]

    # 5. Live loopback token exchange + assertion file edge cases
    good_file = tmp_dir / "good.jwt"
    good_file.write_text("  assertion-value-1\n")
    empty_file = tmp_dir / "empty.jwt"
    empty_file.write_text("   \n\t ")
    nul_file = tmp_dir / "nul.jwt"
    nul_file.write_bytes(b"abc\x00def")
    big_file = tmp_dir / "big.jwt"
    big_file.write_bytes(b"x" * (16 * 1024 + 1))
    missing_file = tmp_dir / "does-not-exist.jwt"

    for path in [
        "/chatgpt",
        "/chatgpt_explicit",
        "/api",
        "/bad_product",
        "/bad_dup_keys",
        "/bad_array",
        "/bad_ttl_zero",
        "/bad_ttl_over",
        "/err_401",
        "/err_503",
    ]:
        yield "exchange", [base_url + path, str(good_file), "ctx-1" if path == "/chatgpt" else None]
    for fpath in [empty_file, nul_file, big_file, missing_file]:
        yield "exchange", [base_url + "/chatgpt", str(fpath), None]

    # 6. Live two-hop workload_grant
    yield "grant", [
        base_url + "/grant_first",
        str(good_file),
        "ws",
        base_url + "/grant_first",
        PLATFORM,
        BROKER_ISS,
        base_url + "/grant_second",
        PARTNER,
        True,
    ]
    # Unmanaged policy rejected
    yield "grant", [
        base_url + "/grant_first",
        str(good_file),
        "ws",
        base_url + "/grant_first",
        PLATFORM,
        BROKER_ISS,
        base_url + "/grant_second",
        PARTNER,
        False,
    ]
    # Wrong workspace, scoped first hop, duplicate JTI, overlong second TTL
    yield "grant", [
        base_url + "/grant_first",
        str(good_file),
        "other-ws",
        base_url + "/grant_first",
        PLATFORM,
        BROKER_ISS,
        base_url + "/grant_second",
        PARTNER,
        True,
    ]
    yield "grant", [
        base_url + "/grant_first_scoped",
        str(good_file),
        "ws",
        base_url + "/grant_first_scoped",
        PLATFORM,
        BROKER_ISS,
        base_url + "/grant_second",
        PARTNER,
        True,
    ]
    yield "grant", [
        base_url + "/grant_first",
        str(good_file),
        "ws",
        base_url + "/grant_first",
        PLATFORM,
        BROKER_ISS,
        base_url + "/grant_second_dup_jti",
        PARTNER,
        True,
    ]
    yield "grant", [
        base_url + "/grant_first",
        str(good_file),
        "ws",
        base_url + "/grant_first",
        PLATFORM,
        BROKER_ISS,
        base_url + "/grant_second_long_ttl",
        PARTNER,
        True,
    ]


if __name__ == "__main__":
    server, base_url = start_mock_server()
    try:
        with tempfile.TemporaryDirectory(prefix="wif-parity-") as tmp:
            verify(
                "workload_identity",
                "codex-workload-identity",
                cases(base_url, Path(tmp)),
                direct=("codex_http_client",),
                extra=("codex-http-client", "tokio", "tonic", "url"),
                registry=("http",),
            )
    finally:
        server.shutdown()
        server.server_close()
