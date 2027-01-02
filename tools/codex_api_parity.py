"""Compare codex-api provider detection, headers, error bridge, live HTTP SSE streaming, models, usage, request builders, and realtime protocol against Rust."""

import base64
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse

from native_parity import verify
from package_consumer import stage_packages
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def sse_body(events: list[dict | str]) -> bytes:
    chunks = []
    for ev in events:
        payload = ev if isinstance(ev, str) else json.dumps(ev, separators=(",", ":"))
        chunks.append(f"data: {payload}\n\n")
    return "".join(chunks).encode("utf-8")


def build_scenarios() -> dict[str, tuple[int, list[tuple[str, str]], bytes]]:
    """Deterministic HTTP mock responses served strictly on 127.0.0.1."""
    return {
        # Full Responses SSE happy path with rate-limit headers, models-etag, refresh hint, and multiple event types
        "/s/resp_full/responses": (
            200,
            [
                ("content-type", "text/event-stream"),
                ("x-models-etag", "etag-v42"),
                ("x-codex-model-list-version", "2026-12-01"),
                ("x-codex-primary-used-percent", "42.5"),
                ("x-codex-primary-window-minutes", "300"),
                ("x-codex-primary-reset-at", "1767225600"),
                ("x-codex-secondary-used-percent", "15.0"),
                ("x-codex-secondary-window-minutes", "10080"),
                ("x-codex-credits-has-credits", "true"),
                ("x-codex-credits-unlimited", "0"),
                ("x-codex-credits-balance", "12.50"),
                ("x-codex-plan-type", "plus"),
                ("x-codex-spark-primary-used-percent", "80.0"),
                ("x-codex-spark-primary-window-minutes", "60"),
                ("x-codex-spark-limit-name", "Spark"),
            ],
            sse_body([
                {"type": "response.created", "response": {"id": "resp_1", "model": "gpt-5", "service_tier": "priority"}},
                {"type": "response.reasoning_summary_part.added", "summary_index": 0},
                {"type": "response.reasoning_summary_text.delta", "delta": "thinking", "summary_index": 0},
                {"type": "response.reasoning_text.delta", "delta": "step 1", "content_index": 0},
                {"type": "response.output_text.delta", "delta": "Hello, "},
                {"type": "response.output_text.delta", "delta": "world!"},
                {"type": "response.custom_tool_call_input.delta", "item_id": "item_1", "delta": "{\"a\":1}"},
                {
                    "type": "response.output_item.done",
                    "item": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Hello, world!"}]},
                },
                {
                    "type": "codex.rate_limits",
                    "plan_type": "team",
                    "rate_limits": {
                        "limit_id": "codex_spark",
                        "limit_name": "Spark",
                        "primary": {"used_percent": 33.5, "window_minutes": 300, "resets_at": 1767225600},
                    },
                    "credits": {"has_credits": True, "unlimited": False, "balance": "99.00"},
                },
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp_1",
                        "model": "gpt-5",
                        "usage": {
                            "input_tokens": 120,
                            "input_tokens_details": {"cached_tokens": 20},
                            "output_tokens": 45,
                            "output_tokens_details": {"reasoning_tokens": 10},
                            "total_tokens": 165,
                        },
                        "end_turn": True,
                    },
                },
            ]),
        ),
        # Responses SSE incomplete content_filter
        "/s/resp_filter/responses": (
            200,
            [("content-type", "text/event-stream")],
            sse_body([
                {"type": "response.created", "response": {"id": "resp_f"}},
                {"type": "response.incomplete", "response": {"id": "resp_f", "incomplete_details": {"reason": "content_filter"}}},
            ]),
        ),
        # Responses SSE incomplete max_output_tokens
        "/s/resp_max_tok/responses": (
            200,
            [("content-type", "text/event-stream")],
            sse_body([
                {"type": "response.created", "response": {"id": "resp_m"}},
                {"type": "response.incomplete", "response": {"id": "resp_m", "incomplete_details": {"reason": "max_output_tokens"}}},
            ]),
        ),
        # Responses SSE failed with rate_limit_exceeded + retry delay text
        "/s/resp_fail_rl/responses": (
            200,
            [("content-type", "text/event-stream")],
            sse_body([
                {"type": "response.created", "response": {"id": "resp_rl"}},
                {
                    "type": "response.failed",
                    "response": {
                        "id": "resp_rl",
                        "error": {
                            "type": "rate_limit_exceeded",
                            "code": "rate_limit_exceeded",
                            "message": "Rate limit reached. Please try again in 2.5s.",
                        },
                    },
                },
            ]),
        ),
        # Responses SSE failed with context_length_exceeded
        "/s/resp_fail_ctx/responses": (
            200,
            [("content-type", "text/event-stream")],
            sse_body([
                {
                    "type": "response.failed",
                    "response": {
                        "id": "resp_ctx",
                        "error": {"code": "context_length_exceeded", "message": "Context overflow"},
                    },
                },
            ]),
        ),
        # Responses SSE error event with invalid_prompt
        "/s/resp_err_prompt/responses": (
            200,
            [("content-type", "text/event-stream")],
            sse_body([
                {
                    "type": "error",
                    "error": {"type": "invalid_request_error", "code": "invalid_prompt", "message": "Disallowed"},
                },
            ]),
        ),
        # Responses HTTP 429 usage_limit_reached with rate limits + promo header
        "/s/resp_429/responses": (
            429,
            [
                ("content-type", "application/json"),
                ("x-codex-primary-used-percent", "100.0"),
                ("x-codex-primary-window-minutes", "300"),
                ("x-codex-promo-message", b64("Upgrade to Pro today!")),
            ],
            json.dumps({
                "error": {
                    "type": "usage_limit_reached",
                    "plan_type": "plus",
                    "resets_at": 1767225600,
                }
            }).encode("utf-8"),
        ),
        # Responses HTTP 404 model_not_found
        "/s/resp_404/responses": (
            404,
            [("content-type", "application/json")],
            json.dumps({"error": {"code": "model_not_found", "message": "no such model"}}).encode("utf-8"),
        ),
        # Chat Completions SSE with reasoning + text + tool call
        "/s/chat_ok/chat/completions": (
            200,
            [("content-type", "text/event-stream")],
            sse_body([
                {"choices": [{"delta": {"reasoning": "think "}}]},
                {"choices": [{"delta": {"content": "Answer!"}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "shell", "arguments": "{\"cmd\":"}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\"ls\"}"}}]}, "finish_reason": "tool_calls"}]},
                "[DONE]",
            ]),
        ),
        # Chat HTTP 400 context_length_exceeded
        "/s/chat_400/chat/completions": (
            400,
            [("content-type", "application/json")],
            json.dumps({"error": {"code": "context_length_exceeded", "message": "too long"}}).encode("utf-8"),
        ),
        # Usage endpoint: capped with exact ties-to-even rounding
        "/u/capped": (
            200,
            [("content-type", "application/json")],
            json.dumps({
                "reached": False,
                "usage_periods": [
                    {
                        "period": "month",
                        "period_start": 1767225600,
                        "period_end": 1769904000,
                        "current_usage_amount": {"amount": "12.50", "unit": "usd"},
                        "effective_usage_limit": {"amount": "100.00", "unit": "usd"},
                    }
                ],
            }).encode("utf-8"),
        ),
        # Usage endpoint: uncapped (effective_usage_limit null)
        "/u/uncapped": (
            200,
            [("content-type", "application/json")],
            json.dumps({
                "reached": False,
                "usage_periods": [
                    {
                        "period": "month",
                        "period_start": 1767225600,
                        "period_end": 1769904000,
                        "current_usage_amount": {"amount": "0.005", "unit": "usd"},
                        "effective_usage_limit": None,
                    }
                ],
            }).encode("utf-8"),
        ),
        # Usage endpoint: invalid JSON (rejected)
        "/u/bad": (
            200,
            [("content-type", "application/json")],
            b'{"reached": "not_a_bool"}',
        ),
        # Usage endpoint: HTTP 500 (rejected)
        "/u/err": (
            500,
            [("content-type", "text/plain")],
            b"boom",
        ),
        # Models endpoint: valid response + etag
        "/m/ok/models": (
            200,
            [("content-type", "application/json"), ("etag", "W/\"models-123\"")],
            json.dumps({
                "models": [
                    {
                        "slug": "gpt-5",
                        "display_name": "GPT-5",
                        "description": "Frontier model",
                        "default_reasoning_level": "medium",
                        "supported_reasoning_levels": [],
                        "shell_type": "shell_command",
                        "visibility": "list",
                        "supported_in_api": True,
                        "priority": 1,
                        "upgrade": None,
                        "base_instructions": "Help",
                        "supports_reasoning_summaries": True,
                        "support_verbosity": True,
                        "default_verbosity": "medium",
                        "apply_patch_tool_type": None,
                        "truncation_policy": {"mode": "bytes", "limit": 10000},
                        "supports_parallel_tool_calls": True,
                        "context_window": 200000,
                        "experimental_supported_tools": [],
                    }
                ]
            }).encode("utf-8"),
        ),
        # Models endpoint: invalid JSON (rejected)
        "/m/bad/models": (
            200,
            [("content-type", "application/json")],
            b"{broken",
        ),
    }


def start_mock_server():
    scenarios = build_scenarios()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _handle(self):
            # Drain request body if present so keep-alive / socket close is clean
            cl = int(self.headers.get("Content-Length", "0") or "0")
            if cl > 0:
                self.rfile.read(cl)
            path = urlparse(self.path).path
            if path not in scenarios:
                self.send_response(404)
                self.send_header("Content-Length", "9")
                self.end_headers()
                self.wfile.write(b"not found")
                return
            status, headers, body = scenarios[path]
            self.send_response(status)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._handle()

        def do_POST(self):
            self._handle()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def cases(base: str):
    # 1. Provider Azure detection (12 cases)
    for name, url in [
        ("azure", None),
        ("Azure", "https://example.com"),
        ("AZURE", "https://api.openai.com/v1"),
        ("openai", "https://my-res.openai.azure.com/openai/v1"),
        ("openai", "https://my-res.cognitiveservices.azure.com/openai"),
        ("openai", "https://my-res.services.ai.azure.com/models"),
        ("openai", "https://my-res.azure-api.net/openai"),
        ("openai", "https://ai.azure.com/api"),
        ("openai", "https://my-res.aoai.contoso.com/v1"),
        ("openai", "https://api.openai.com/v1"),
        ("openai", None),
        ("local", "http://127.0.0.1:8080/v1"),
    ]:
        yield "is_azure", [name, url]

    # 2. Session headers (5 cases)
    for sid, tid in [
        ("sess-1", "thr-2"),
        ("sess-only", None),
        (None, "thr-only"),
        (None, None),
        ("bad\r\nheader", "good-thr"),
    ]:
        yield "session_headers", [sid, tid]

    # 3. Realtime thread headers (7 cases)
    for sid, tid, src in [
        ("s1", "t1", None),
        ("s1", "t1", "user"),
        ("s1", "t1", "subagent"),
        ("s1", "t1", "guardian_review"),
        ("s1", "t1", "memory_consolidation"),
        ("s1", "t1", "custom_feature"),
        ("s1", "t1", "x" * 257),
    ]:
        yield "realtime_headers", [sid, tid, src]

    # 4. API Error Bridge (38 cases: accepted + rejected)
    bridge_cases = [
        {"kind": "context_window"},
        {"kind": "quota"},
        {"kind": "usage_not_included"},
        {"kind": "session_budget"},
        {"kind": "ws_too_large"},
        {"kind": "content_filter"},
        {"kind": "flex_unavailable"},
        {"kind": "server_overloaded"},
        {"kind": "spend_limit", "scope": "api_key"},
        {"kind": "spend_limit", "scope": "project"},
        {"kind": "spend_limit", "scope": "organization"},
        {"kind": "stream", "message": "eof mid frame"},
        {"kind": "retryable", "message": "transient glitch", "delay_ms": 1500},
        {"kind": "invalid_request", "message": "bad param"},
        {"kind": "invalid_audio", "audio_kind": "recording", "message": "bad recording"},
        {"kind": "invalid_audio", "audio_kind": "recording_too_long", "message": "too long"},
        {"kind": "invalid_audio", "audio_kind": "combined_too_large", "message": "too big"},
        {"kind": "invalid_audio", "audio_kind": "unknown_size_limit", "message": "limit"},
        {"kind": "bio_policy", "message": "blocked bio"},
        {"kind": "timeout"},
        {"kind": "network", "message": "connection reset"},
        {"kind": "build", "message": "invalid header"},
        {"kind": "http", "status": 400, "body": json.dumps({"error": {"code": "context_length_exceeded", "message": "too many tokens"}})},
        {"kind": "http", "status": 429, "body": json.dumps({"error": {"type": "insufficient_quota", "message": "out of credits"}})},
        {"kind": "http", "status": 429, "body": json.dumps({"error": {"type": "usage_not_included", "message": "not in plan"}})},
        {
            "kind": "http",
            "status": 429,
            "headers": [
                ["x-codex-primary-used-percent", "100.0"],
                ["x-codex-primary-window-minutes", "300"],
                ["x-codex-promo-message", b64("Upgrade now!")],
            ],
            "body": json.dumps({"error": {"type": "usage_limit_reached", "plan_type": "plus", "resets_at": 1767225600}}),
        },
        {"kind": "http", "status": 404, "body": json.dumps({"error": {"code": "model_not_found", "message": "no such model"}})},
        {"kind": "http", "status": 400, "body": json.dumps({"error": {"code": "unsupported_value", "message": "bad effort"}})},
        {"kind": "http", "status": 403, "body": json.dumps({"error": {"code": "request_authorization_denied", "message": "forbidden"}})},
        {"kind": "http", "status": 403, "body": json.dumps({"error": {"code": "daybreak_red_strong_session_required", "message": "reauth required"}})},
        {"kind": "http", "status": 403, "body": json.dumps({"error": {"code": "access_program_not_enabled", "message": "program off"}})},
        {"kind": "http", "status": 400, "body": json.dumps({"error": {"code": "invalid_prompt", "message": "prompt rejected"}})},
        {"kind": "http", "status": 400, "body": json.dumps({"error": {"code": "bio_policy", "message": "bio rejected"}})},
        {"kind": "http", "status": 400, "body": json.dumps({"error": {"code": "content_policy_violation", "message": "policy violation"}})},
        {"kind": "http", "status": 403, "headers": [["cf-ray", "abc123-NRT"]], "body": "<html><title>Just a moment...</title></html>"},
        {
            "kind": "http",
            "status": 400,
            "headers": [["x-error-json", b64(json.dumps({"error_code": "invalid_workspace_selected"}))]],
            "body": "workspace denied",
        },
        {"kind": "http", "status": 503, "headers": [["x-oai-request-id", "req_999"]], "body": "service unavailable"},
        {"kind": "http", "status": 99},  # rejected invalid status
        {"kind": "unknown_kind"},  # rejected unknown kind
    ]
    for spec in bridge_cases:
        yield "api_bridge", spec

    # 5. Live HTTP Responses SSE streaming against 127.0.0.1 (8 scenarios)
    for scen in [
        "resp_full",
        "resp_filter",
        "resp_max_tok",
        "resp_fail_rl",
        "resp_fail_ctx",
        "resp_err_prompt",
        "resp_429",
        "resp_404",
    ]:
        yield "http_responses_sse", f"{base}/s/{scen}"

    # 6. Live HTTP Chat SSE streaming against 127.0.0.1 (2 scenarios)
    yield "http_chat_sse", f"{base}/s/chat_ok"
    yield "http_chat_sse", f"{base}/s/chat_400"

    # 7. Live HTTP current-user usage decoding against 127.0.0.1 (4 scenarios: 2 accepted + 2 rejected)
    yield "http_usage", [base, f"{base}/u/capped"]
    yield "http_usage", [base, f"{base}/u/uncapped"]
    yield "http_usage", [base, f"{base}/u/bad"]
    yield "http_usage", [base, f"{base}/u/err"]

    # 8. Models URL builder + live HTTP models fetch (6 cases: 4 accepted + 2 rejected)
    yield "models_url", ["https://api.openai.com/v1", None, None, "0.99.0"]
    yield "models_url", ["https://api.openai.com/v1", {"api-version": "2025-04-01"}, None, "0.99.0"]
    yield "models_url", ["https://api.openai.com/v1", {"api-version": "2025-04-01"}, "https://catalog.example.com/list?region=us", "0.99.0"]
    yield "models_url", ["https://api.openai.com/v1", None, "not-an-absolute-url", "0.99.0"]  # rejected
    yield "http_models", [f"{base}/m/ok", "0.99.0"]
    yield "http_models", [f"{base}/m/bad", "0.99.0"]  # rejected

    # 9. Text param controls (5 cases)
    yield "text_param", [None, None, False]
    yield "text_param", ["low", None, False]
    yield "text_param", ["high", {"type": "object", "properties": {"a": {"type": "string"}}}, True]
    yield "text_param", [None, {"type": "object"}, False]
    yield "text_param", ["invalid_verbosity", None, False]  # rejected

    # 10. Reasoning JSON serialization (5 cases)
    yield "reasoning_json", ["medium", "auto", "auto"]
    yield "reasoning_json", ["high", "concise", "current_turn"]
    yield "reasoning_json", ["low", "detailed", "all_turns"]
    yield "reasoning_json", [None, None, None]
    yield "reasoning_json", ["low", None, "bad_context"]  # rejected

    # 11. WS client metadata (3 cases)
    yield "ws_client_metadata", [None, None, None]
    yield "ws_client_metadata", [{"k": "v"}, "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01", "congo=t61rcWkgMzE"]
    yield "ws_client_metadata", [None, "00-1111-2222-01", None]

    # 12. ChatRequestBuilder (2 cases: accepted + rejected invalid x_codex)
    yield "chat_request", {
        "model": "gpt-5",
        "instructions": "Be concise.",
        "session_id": "sess-chat-1",
        "reasoning_effort": "high",
        "enable_thinking": True,
        "input": [
            {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "System rule"}]},
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Hi"}]},
            {"type": "function_call", "name": "shell", "arguments": "{\"cmd\":\"ls\"}", "call_id": "c1"},
            {"type": "function_call_output", "call_id": "c1", "output": "ok"},
        ],
        "tools": [
            {
                "type": "function",
                "function": {"name": "shell", "parameters": {"type": "object"}},
                "x_codex": {"name": "shell", "namespace": None, "custom": False},
            }
        ],
    }
    yield "chat_request", {
        "model": "gpt-5",
        "instructions": "Broken tool meta",
        "input": [],
        "tools": [
            {
                "type": "function",
                "function": {"name": "bad"},
                "x_codex": 12345,  # rejected
            }
        ],
    }

    # 13. Image generation request + ImageResponse decoding (5 cases)
    yield "image_request", {
        "mode": "gen",
        "prompt": "A neon skyline",
        "model": "gpt-image-1",
        "n": 2,
        "size": "1024x1024",
        "quality": "high",
        "background": "transparent",
    }
    yield "image_request", {
        "mode": "gen",
        "prompt": "Spinning cube",
        "model": "gpt-image-1",
        "gif": True,
        "frame_count": 12,
        "frame_duration_ms": 150,
    }
    yield "image_request", {
        "mode": "gen",
        "prompt": "Bad quality",
        "quality": "ultra_invalid",  # rejected
    }
    yield "image_request", {
        "mode": "decode_resp",
        "raw": json.dumps({
            "created": 1767225600,
            "background": "transparent",
            "size": "1024x1024",
            "data": [{"b64_json": "AAAA", "generation_id": "gen_1"}],
        }),
    }
    yield "image_request", {
        "mode": "decode_resp",
        "raw": "{not json",  # rejected
    }

    # 14. Search MCP resource action + SearchRequest (6 cases)
    yield "search_action", "connector_openai_search_service/web/query"
    yield "search_action", "/connector_openai_search_service/page/open/"
    yield "search_action", "https://example.com/not-search"  # rejected
    yield "search_action", "connector_openai_search_service/web/"  # rejected
    yield "search_request", ["blood programming language", 7]
    yield "search_request", ["rust parity", None]

    # 15. Realtime session JSON (5 cases)
    yield "realtime_session_json", {
        "parser": "v1",
        "instructions": "Be helpful",
        "model": "gpt-realtime",
        "session_id": "rs-1",
    }
    yield "realtime_session_json", {
        "parser": "v2",
        "mode": "conversational",
        "modality": "audio",
        "instructions": "Talk naturally",
        "model": "gpt-realtime-v2",
    }
    yield "realtime_session_json", {
        "parser": "v2",
        "mode": "transcription",
        "modality": "text",
        "instructions": "Transcribe",
    }
    yield "realtime_session_json", {
        "parser": "frameless",
        "instructions": "Frameless prompt",
        "model": "gpt-frameless",
        "delegation_ack_filler": True,
    }
    yield "realtime_session_json", {
        "parser": "unknown_parser",  # rejected
    }

    # 16. Auth header telemetry (5 cases)
    yield "auth_telemetry", ["ok", None, None]
    yield "auth_telemetry", ["ok", "sk-test-token", "acct-1"]
    yield "auth_telemetry", ["ok", None, "acct-only"]
    yield "auth_telemetry", ["build_err", None, None]  # rejected
    yield "auth_telemetry", ["transient_err", None, None]  # rejected


EXTRA_RUST = (
    "serde",
    "serde_json",
    "http",
    "tokio",
    "futures",
    "codex-client",
    "codex-http-client",
    "codex-protocol",
)
DIRECT_BLOOD = ("codex_client", "codex_http_client", "codex_protocol", "codex_websocket_client")


def run_staged(root: str, compiler: str, rows: list[str], stage_codex_api: Path):
    """Run parity verification when crates/codex_api is still staged outside cib-publish-parity/crates/."""
    from libraries import caps_for

    with tempfile.TemporaryDirectory(prefix="codex_api-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-api"],
            Path(__file__).resolve().with_name("codex_api_oracle.rs"),
            oracle,
            extra=EXTRA_RUST,
        )
        client = stage / "client"
        client.mkdir()
        grants = stage_packages(client, *DIRECT_BLOOD)
        shutil.copytree(
            stage_codex_api,
            client / "crates" / "codex_api",
            ignore=shutil.ignore_patterns("*tests.blood"),
        )
        for filename in ("workspace.blood", "package.lock"):
            shutil.copyfile(filename, client / filename)
        api_caps = "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
        deps = [f'    Dep {{ name: "codex_api", caps: {api_caps} }}']
        for dep in DIRECT_BLOOD:
            deps.append(f'    Dep {{ name: "{dep}", caps: {caps_for(dep)} }}')
        deps.append(grants["http"])
        (client / "package.blood").write_text(
            'Package { name: "consumer", entry: "consumer.main", deps: [\n'
            + "\n".join(deps)
            + "\n] }\n"
        )
        shutil.copyfile(Path(__file__).parent / "codex_api_consumer.blood.in", client / "main.blood")
        subprocess.run([compiler, "build", "-o", "probe"], cwd=client, check=True)
        blood = client / "probe"

        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath, NO_PROXY="127.0.0.1,localhost")
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:8]:
                print(
                    f"{row[:220]}\nRust:  {expected[:420]}\nBlood: {result[:420]}",
                    file=sys.stderr,
                )
            raise ValueError(f"codex_api: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"codex_api: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    server, base = start_mock_server()
    try:
        all_cases = list(cases(base))
        rows = list(dict.fromkeys(op + " " + compact(data) for op, data in all_cases))
        if Path("crates/codex_api").exists():
            verify(
                "codex_api",
                "codex-api",
                all_cases,
                direct=DIRECT_BLOOD,
                extra=EXTRA_RUST,
                registry=("http",),
                environments=({"NO_PROXY": "127.0.0.1,localhost"},),
            )
        else:
            stage_dir = Path(
                os.environ.get(
                    "CODEX_API_STAGE_DIR",
                    "/nvme0n1-disk/tmp/stage_codex_api/crates/codex_api",
                )
            )
            run_staged(sys.argv[1], sys.argv[2], rows, stage_dir)
    finally:
        server.shutdown()
        server.server_close()
