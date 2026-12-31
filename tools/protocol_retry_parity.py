"""Compare protocol retry decisions with real Rust CodexErr and map_api_error."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import tomllib
from client_parity import stage_consumer


def oracle(stage, root):
    project = stage / "rust"
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(
        Path(__file__).with_name("protocol_retry_oracle.rs"), project / "src/main.rs"
    )
    manifest = """[package]
name="protocol-retry-probe"
version="0.1.0"
edition="2024"
[dependencies]
http="1"
serde_json="1"
"""
    for name in ("protocol", "http-client", "codex-api"):
        package = "codex-api" if name == "codex-api" else f"codex-{name}"
        manifest += f"{package}={{path={json.dumps(str(root / name))}}}\n"
    manifest += "[profile.dev]\ndebug=0\n"
    # codex-api requires the workspace's proxy-enabled WebSocket forks.
    patches = tomllib.loads((root / "Cargo.toml").read_text())["patch"]
    for source, deps in patches.items():
        manifest += f"[patch.{json.dumps(source)}]\n"
        for name, dep in deps.items():
            if name in ("tokio-tungstenite", "tungstenite"):
                manifest += f'{name}={{git="{dep["git"]}",rev="{dep["rev"]}"}}\n'
    (project / "Cargo.toml").write_text(manifest)
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    subprocess.run(
        ["cargo", "build", "--quiet", "--offline", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=600,
    )
    return target / "debug/protocol-retry-probe"


def cases():
    # Parse the whole Value before classifying codes, including unused fields.
    for mode, status, code in (
        ("unexpected", 401, "runtime_instance_paused"),
        ("http", 401, "runtime_instance_paused"),
        ("http", 403, "inference_hook_denied"),
        ("http", 404, "model_not_found"),
        ("http", 429, "flex_unavailable"),
        ("http", 503, "policy_capacity_unavailable"),
    ):
        for suffix in ("\ud800", "\udfff", "\ud800x\udfff", "😀", r"\ud800"):
            body = json.dumps({"error": {"code": code}, "extra": suffix})
            yield mode, status, body, None
    header = base64.b64encode(b'{"error":{"code":"runtime_instance_revoked"}}')
    yield "http", 401, r'{"extra":"\ud800"}', header.decode()
    for suffix in ("\ud800", "\udfff", "😀", r"\ud800"):
        payload = json.dumps({"error": {"code": "runtime_instance_revoked"}, "extra": suffix})
        yield "http", 401, "{}", base64.b64encode(payload.encode()).decode()
    for kind in (
        "websocket",
        "capacity",
        "overload",
        "filter",
        "quota",
        "tool",
        "limit",
        "timeout",
        "unexpected",
    ):
        yield kind, 429, "", None
    for status in (400, 401, 403, 404, 408, 429, 500, 503):
        yield "http", status, "not-json", None
    for status, codes in {
        403: [
            "inference_hook_denied",
            "misalignment_policy_violation",
            "model_not_found",
            "daybreak_red_strong_session_required",
            "invalid_workspace_selected",
            "access_program_not_enabled",
        ],
        404: ["model_not_found", "ordinary"],
        429: [
            "credit_balance_exhausted",
            "organization_usage_limit_exceeded",
            "insufficient_quota",
            "flex_unavailable",
            "api_key_spend_limit_exceeded",
            "project_spend_limit_exceeded",
            "organization_spend_limit_exceeded",
            "route_rate_limit_exceeded",
        ],
        503: ["server_is_overloaded", "slow_down", "policy_capacity_unavailable"],
    }.items():
        for code in codes:
            yield "http", status, json.dumps({"error": {"code": code}}), None
    for metadata in (
        {},
        {"plan_type": 5},
        {"resets_at": "bad"},
        {"resets_at": 1234},
        {"code": "spend_limit_reached"},
    ):
        yield (
            "http",
            429,
            json.dumps({"error": {"type": "usage_limit_reached", **metadata}}),
            None,
        )
    for kind in ("usage_not_included", "insufficient_quota"):
        yield "http", 429, json.dumps({"error": {"type": kind}}), None
    for code in (
        "runtime_assertion_invalid",
        "runtime_instance_paused",
        "runtime_instance_revoked",
        "invalid_agent_instance_assertion",
        "runtime_verification_unavailable",
        "token_expired",
    ):
        body = json.dumps({"error": {"code": code}})
        encoded = base64.b64encode(body.encode()).decode()
        for status in (401, 403, 503):
            yield "http", status, body, None
            yield "http", status, "{}", encoded
    yield "http", 403, '{"detail":{"code":"codex_workspace_access_denied"}}', None
    yield "http", 401, '{"error":{"code":"runtime_instance_paused"}}', "broken!"
    yield "http", 401, '{"error":{"code":false}}', "broken!"
    yield (
        "http",
        403,
        '{"error":{"code":"token_expired","code":"runtime_instance_revoked"}}',
        None,
    )
    yield (
        "http",
        401,
        '{"error":{"code":"runtime_instance_revoked","code":"token_expired"}}',
        None,
    )
    yield (
        "http",
        403,
        '{"detail":{"code":"ordinary"},"error":{"code":"runtime_instance_revoked"}}',
        None,
    )
    yield "http", 429, '{"error":{"type":"usage_limit_reached","resets_at":1.5}}', None
    yield "http", 429, '{"error":{"type":"usage_limit_reached","resets_at":null}}', None


def main(stage, root, blood):
    rust = oracle(stage, root)
    package = stage_consumer(stage, executable=True)
    shutil.copyfile(
        Path(__file__).with_name("protocol_retry_consumer.blood.in"),
        package / "main.blood",
    )
    subprocess.run(
        [blood, "build", "-o", "probe"], cwd=package, check=True, timeout=180
    )
    rows = [
        {"kind": k, "status": s, "body": b, "header": h, "advice": d, "attempt": n}
        for k, s, b, h in cases()
        for d in (None, 0, 60)
        for n in (1, 3)
    ]

    def run(binary):
        out = subprocess.check_output(
            [binary], input=json.dumps(rows), text=True, timeout=30
        )
        return [json.loads(line) for line in out.splitlines()]

    for row, expected, actual in zip(
        rows, run(rust), run(package / "probe"), strict=True
    ):
        if expected != actual:
            raise AssertionError((row, expected, actual))
    print(
        f"Matched {len(rows)} protocol retry decisions (delay class, fallback, advice presence)"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
