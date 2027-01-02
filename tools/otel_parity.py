"""Compare codex-otel config, metrics, tags, W3C trace context, callback parents, auth storage, session telemetry, buckets, and provider scopes against Rust."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from native_parity import verify
from package_consumer import stage_packages
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def cases():
    # 1. bounded_originator_tag_value (14 cases)
    for orig in [
        "codex_desktop",
        "codex-app-server",
        "codex_mcp_server",
        "codex_cli_rs",
        "codex-tui",
        "codex_vscode",
        "none",
        "codex_exec",
        "codex-cli",
        "codex_sdk_ts",
        "codex-app-server-sdk",
        "Codex Desktop",
        "custom-unknown-app",
        "!!!",
    ]:
        yield "bounded_originator", orig

    # 2. bounded_product_sku (6 cases)
    for sku in [None, "", "codex", "codex-pro", "other", "enterprise"]:
        yield "bounded_sku", sku

    # 3. sanitize_metric_tag_value (5 cases)
    for val in ["codex_cli_rs", "GPT 5.1/preview", "a:b c", "!!!", ""]:
        yield "sanitize_tag", val

    # 4. TelemetryAuthMode::from(AuthMode) (8 cases)
    for mode in [
        "api_key",
        "chatgpt",
        "chatgpt_auth_tokens",
        "headers",
        "agent_identity",
        "personal_access_token",
        "bedrock_api_key",
        "bedrock_access_keys",
    ]:
        yield "auth_mode", mode

    # 5. ToolDecisionSource Display + JSON (3 cases)
    for src in ["automated_reviewer", "config", "user"]:
        yield "decision_source", src

    # 6. SessionMetricTagValues::into_tags (10 cases: accepted + rejected)
    yield "session_tags", ["api_key", "cli", "codex_cli", "desktop_app", "gpt-5.1", "1.2.3"]
    yield "session_tags", ["Chatgpt", "cli", "codex_cli_rs", "svc", "gpt-5", "0.164.0-alpha.1+internal"]
    yield "session_tags", [None, "exec", "codex_exec", None, "gpt-5.1", "1.2.3"]
    yield "session_tags", ["api_key", "vscode", "codex_vscode", "my/svc", "gpt-5:preview", "1.0.0"]
    yield "session_tags", ["", "cli", "codex_cli", None, "gpt-5", "1.0.0"]  # rejected: empty auth_mode
    yield "session_tags", [None, "", "codex_cli", None, "gpt-5", "1.0.0"]  # rejected: empty session_source
    yield "session_tags", [None, "cli", "bad originator", None, "gpt-5", "1.0.0"]  # rejected: space
    yield "session_tags", [None, "cli", "codex_cli", "bad!svc", "gpt-5", "1.0.0"]  # rejected: invalid char
    yield "session_tags", [None, "cli", "codex_cli", None, "", "1.0.0"]  # rejected: empty model
    yield "session_tags", [None, "cli", "codex_cli", None, "gpt-5", "1.0 0"]  # rejected: space in version

    # 7. validate_span_attributes & validate_resource_attributes (6 cases)
    yield "validate_span_attrs", []
    yield "validate_span_attrs", [["env", "prod"], ["team", "core"]]
    yield "validate_span_attrs", [["", "bad"]]  # rejected
    yield "validate_resource_attrs", []
    yield "validate_resource_attrs", [["deployment.team", "infra"]]
    yield "validate_resource_attrs", [["", "bad"]]  # rejected

    # 8. validate_tracestate_member & validate_tracestate_entries (18 cases)
    yield "validate_tracestate_member", ["vendor", [["a", "1"], ["b", "2"]]]
    yield "validate_tracestate_member", ["tenant@vendor", [["env", "prod"], ["note", "hello world"]]]
    yield "validate_tracestate_member", ["codex", [["k", "v"]]]
    yield "validate_tracestate_member", ["vendor", []]  # rejected: empty member value
    yield "validate_tracestate_member", ["vendor", [["", "1"]]]  # rejected: empty field key
    yield "validate_tracestate_member", ["vendor", [["a:b", "1"]]]  # rejected: colon in field key
    yield "validate_tracestate_member", ["vendor", [["a;b", "1"]]]  # rejected: semicolon in field key
    yield "validate_tracestate_member", ["vendor", [["a,b", "1"]]]  # rejected: comma in field key
    yield "validate_tracestate_member", ["vendor", [["a=b", "1"]]]  # rejected: equals in field key
    yield "validate_tracestate_member", ["vendor", [["a", "x;y"]]]  # rejected: semicolon in value
    yield "validate_tracestate_member", ["vendor", [["a", "x,y"]]]  # rejected: comma in value
    yield "validate_tracestate_member", ["vendor", [["a", "x=y"]]]  # rejected: equals in value
    yield "validate_tracestate_member", ["vendor", [["a", "trail "]]]  # rejected: trailing space
    yield "validate_tracestate_member", ["BAD_UPPER", [["a", "1"]]]  # rejected: uppercase member key
    yield "validate_tracestate_entries", []
    yield "validate_tracestate_entries", [["alpha", [["x", "1"]]], ["beta", [["y", "2"]]]]
    yield "validate_tracestate_entries", [["alpha", [["x", "1"]]], ["BAD", [["y", "2"]]]]  # rejected
    yield "validate_tracestate_entries", [["alpha", [["x", "bad;val"]]]]  # rejected

    # 9. W3C trace context roundtrip (14 cases)
    yield "w3c_roundtrip", ["00-00000000000000000000000000000001-0000000000000002-01", None]
    yield "w3c_roundtrip", ["00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-00", None]
    yield "w3c_roundtrip", ["00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01", "rojo=00f067aa0ba902b7,congo=t61rcWkgMzE"]
    yield "w3c_roundtrip", ["00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01", "BAD=!!!"]
    yield "w3c_roundtrip", ["01-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01-extra", None]
    yield "w3c_roundtrip", [None, "vendor=value"]  # rejected: missing traceparent
    yield "w3c_roundtrip", ["not-a-traceparent", None]  # rejected
    yield "w3c_roundtrip", ["00-00000000000000000000000000000000-0000000000000002-01", None]  # rejected: zero trace_id
    yield "w3c_roundtrip", ["00-00000000000000000000000000000001-0000000000000000-01", None]  # rejected: zero span_id
    yield "w3c_roundtrip", ["ff-00000000000000000000000000000001-0000000000000002-01", None]  # rejected: version ff
    yield "w3c_roundtrip", ["00-00000000000000000000000000000001-0000000000000002-01-", None]  # rejected: trailing dash v00
    yield "w3c_roundtrip", ["00-00000000000000000000000000000001-0000000000000002-01-extra", None]  # rejected: extra v00
    yield "w3c_roundtrip", ["00-zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz-0000000000000002-01", None]  # rejected: non-hex
    yield "w3c_roundtrip", ["00-00000000000000000000000000000001-0000000000000002-zz", None]  # rejected: bad flags

    # 10. SpanLink::verified_callback_parent (10 cases)
    base_tp = "00-00000000000000000000000000000001-0000000000000002-01"
    yield "callback_parent", [base_tp, None, base_tp]
    yield "callback_parent", [base_tp, "vendor=k:v", "00-00000000000000000000000000000001-abcdef0123456789-00"]
    yield "callback_parent", [base_tp, None, "00-00000000000000000000000000000001-2-01"]  # rejected: short span_id
    yield "callback_parent", [base_tp, None, "00-1-0000000000000002-01"]  # rejected: short trace_id
    yield "callback_parent", [base_tp, None, "00-00000000000000000000000000000001-+000000000000002-01"]  # rejected
    yield "callback_parent", [base_tp, None, "00-00000000000000000000000000000001-0000000000000002-01-"]  # rejected
    yield "callback_parent", [base_tp, None, "00-00000000000000000000000000000009-0000000000000002-01"]  # rejected: mismatched trace_id
    yield "callback_parent", [base_tp, None, "00-00000000000000000000000000000001-ABCDEF0123456789-01"]  # rejected: uppercase hex
    yield "callback_parent", [base_tp, None, "ff-00000000000000000000000000000001-0000000000000002-01"]  # rejected: version ff
    yield "callback_parent", [base_tp, None, "00-00000000000000000000000000000001-0000000000000000-01"]  # rejected: zero span_id

    # 11. auth_storage originator & secure_error_kind (11 cases)
    for cname in ["Codex Desktop", "codex_vscode", "codex_cli_rs", "private-client", "none"]:
        yield "auth_originator", cname
    for kind in ["permission_denied", "not_connected", "would_block", "unsupported", "timed_out", "other"]:
        yield "secure_error_kind", kind

    # 12. MetricsClient operations & Statsig filtering (16 cases)
    yield "metrics_op", ["counter", "codex.turns", 3, [["k", "v"]], False, False, None]
    yield "metrics_op", ["counter", "codex.api_request", 1, [], False, True, None]  # statsig filtered -> []
    yield "metrics_op", ["counter", "codex.exec_command.calls", 1, [], False, True, None]  # allowed on statsig
    yield "metrics_op", ["counter_consent", "codex.turns", 1, [], False, True, False]  # blocked by consent -> []
    yield "metrics_op", ["counter_consent", "codex.turns", 1, [], False, True, True]  # allowed by consent
    yield "metrics_op", ["counter_consent", "codex.turns", 1, [], False, False, False]  # non-statsig ignores consent
    yield "metrics_op", ["histogram", "codex.latency", 50, [["env", "test"]], False, False, None]
    yield "metrics_op", ["gauge", "codex.workers", 4, [], False, False, None]
    yield "metrics_op", ["duration_ms", "codex.tool.call.duration_ms", 25, [], False, False, None]
    yield "metrics_op", ["snapshot", "codex.turns", 0, [], True, False, None]
    yield "metrics_op", ["snapshot", "codex.turns", 0, [], False, False, None]  # rejected: no runtime reader
    yield "metrics_op", ["counter", "", 1, [], False, False, None]  # rejected: empty metric name
    yield "metrics_op", ["counter", "bad metric", 1, [], False, False, None]  # rejected: invalid char
    yield "metrics_op", ["counter", "codex.turns", -1, [], False, False, None]  # rejected: negative inc
    yield "metrics_op", ["counter", "codex.turns", 1, [["bad:key", "v"]], False, False, None]  # rejected: bad tag key
    yield "metrics_op", ["counter", "codex.turns", 1, [["k", "bad val"]], False, False, None]  # rejected: bad tag val

    # 13. BufferedMetrics validation (8 cases)
    yield "buffered_validate", ["codex.op", "codex.dur", [["k", "v"]]]
    yield "buffered_validate", [None, "codex.only_dur", []]
    yield "buffered_validate", ["1bad", "codex.dur", []]  # rejected: leading digit
    yield "buffered_validate", ["codex.op", "1bad", []]  # rejected: leading digit on dur
    yield "buffered_validate", ["a" * 256, "codex.dur", []]  # rejected: >255 chars
    yield "buffered_validate", ["codex.op", "codex.dur", [[f"k{i}", "v"] for i in range(17)]]  # rejected: >16 tags
    yield "buffered_validate", ["codex.op", "codex.dur", [["k", "v" * 1020]]]  # rejected: >1024 bytes
    yield "buffered_validate", ["codex.op", "codex.dur", [["bad:key", "v"]]]  # rejected: invalid tag key

    # 14. SessionTelemetry end-to-end runtime metrics & exported names (6 cases)
    for scenario in [
        "api_and_tools",
        "ws_timing",
        "turn_cost_valid",
        "turn_cost_invalid",
        "subagent_lifecycle",
        "sse_failed",
    ]:
        yield "session_runtime", scenario

    # 15. OtelProvider scope enforcement & BlockingHttpService (6 cases)
    for mode in [
        "all_none",
        "traces_reject_metrics",
        "metrics_reject_traces",
        "traces_reject_grpc",
        "metrics_reject_grpc",
        "blocking_statsig_debug",
    ]:
        yield "provider_scope", mode

    # 16. Histogram bucket tables (4 cases)
    for bkind in ["additional_context", "tool_registrations", "thread_tools", "thread_skills_count"]:
        yield "buckets_info", bkind


EXTRA_RUST = (
    "serde",
    "serde_json",
    "codex-http-client",
    "codex-protocol",
    "opentelemetry",
    "opentelemetry_sdk",
    "tracing",
    "tracing-opentelemetry",
    "tracing-subscriber",
)
DIRECT_BLOOD = ("codex_http_client", "codex_protocol")


def run_staged(root: str, compiler: str, rows: list[str], stage_codex_otel: Path):
    """Run parity verification when crates/codex_otel is still staged outside cib-publish-parity/crates/."""
    from libraries import caps_for

    with tempfile.TemporaryDirectory(prefix="codex_otel-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-otel"],
            Path(__file__).resolve().with_name("otel_oracle.rs"),
            oracle,
            extra=EXTRA_RUST,
        )
        client = stage / "client"
        client.mkdir()
        otel_direct = (
            "codex_api",
            "codex_http_client",
            "codex_http_headers_helper",
            "codex_model_provider_info",
            "codex_protocol",
            "codex_utils_absolute_path",
            "codex_utils_process",
            "codex_utils_stream_parser",
            "codex_utils_string",
        )
        grants = stage_packages(client, *otel_direct)
        shutil.copytree(
            stage_codex_otel,
            client / "crates" / "codex_otel",
            ignore=shutil.ignore_patterns("*tests.blood"),
        )
        for filename in ("workspace.blood", "package.lock"):
            shutil.copyfile(filename, client / filename)
        otel_caps = "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
        deps = [f'    Dep {{ name: "codex_otel", caps: {otel_caps} }}']
        for dep in DIRECT_BLOOD:
            deps.append(f'    Dep {{ name: "{dep}", caps: {caps_for(dep)} }}')
        (client / "package.blood").write_text(
            'Package { name: "consumer", entry: "consumer.main", deps: [\n'
            + "\n".join(deps)
            + "\n] }\n"
        )
        shutil.copyfile(Path(__file__).parent / "otel_consumer.blood.in", client / "main.blood")
        subprocess.run([compiler, "build", "-o", "probe"], cwd=client, check=True)
        blood = client / "probe"

        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath, NO_PROXY="127.0.0.1,localhost")
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:12]:
                print(
                    f"{row[:220]}\nRust:  {expected[:420]}\nBlood: {result[:420]}",
                    file=sys.stderr,
                )
            raise ValueError(f"codex_otel: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"codex_otel: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    all_cases = list(cases())
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in all_cases))
    if Path("crates/codex_otel").exists():
        verify(
            "codex_otel",
            "codex-otel",
            all_cases,
            direct=DIRECT_BLOOD,
            extra=EXTRA_RUST,
            environments=({"NO_PROXY": "127.0.0.1,localhost"},),
        )
    else:
        stage_dir = Path(
            os.environ.get(
                "CODEX_OTEL_STAGE_DIR",
                "/nvme0n1-disk/tmp/stage_otel/crates/codex_otel",
            )
        )
        run_staged(sys.argv[1], sys.argv[2], rows, stage_dir)
