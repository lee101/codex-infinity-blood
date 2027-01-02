"""Compare codex-tcp-tunnel CLI parsing, origin/route validation, and credential gating against Rust."""

import os
import sys
import tempfile
from pathlib import Path

from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle

PUBLIC_GATEWAY = "https://codex-portals.api.openai.com"


def cases():
    # CLI parsing: valid OAuth, legacy, inline =, and error cases
    for argv in [
        ["tcp-tunnel", "--environment-id", "ccarenv_test"],
        ["tcp-tunnel", "--environment-id", "ccarenv_test", "--port", "2222"],
        ["tcp-tunnel", "--environment-id=env_1", "--port=22", "--transport=auto"],
        ["tcp-tunnel", "--environment-id", "env_2", "--transport", "connect"],
        ["tcp-tunnel", "--environment-id", "env_3", "--transport", "websocket"],
        ["tcp-tunnel", "--environment-id", "env_4", "--proxy-url", PUBLIC_GATEWAY],
        ["tcp-tunnel", "--environment-id", "env_5", "--proxy-url", PUBLIC_GATEWAY + "/"],
        ["tcp-tunnel", "--environment-id", "env_6", "--proxy-url", "https://example.test:8443"],
        ["tcp-tunnel", "--token-file", "/private/token", "--target", "10.0.0.1:22"],
        ["tcp-tunnel", "--token-file", "/private/token", "--target", "127.0.0.1:2222", "--transport", "connect"],
        ["tcp-tunnel", "--token-file", "/private/token", "--target", "[::1]:22"],
        # Invalid CLI combinations
        ["tcp-tunnel"],
        ["tcp-tunnel", "--target", "10.0.0.1:22"],
        ["tcp-tunnel", "--environment-id", "env", "--target", "10.0.0.1:22", "--token-file", "/t"],
        ["tcp-tunnel", "--port", "22", "--target", "10.0.0.1:22", "--token-file", "/t"],
        ["tcp-tunnel", "--port", "22"],
        ["tcp-tunnel", "--environment-id", "env", "--port", "0"],
        ["tcp-tunnel", "--environment-id", "env", "--port", "65536"],
        ["tcp-tunnel", "--environment-id", "env", "--port", "abc"],
        ["tcp-tunnel", "--environment-id", "env", "--transport", "quic"],
        ["tcp-tunnel", "--target", "not-an-addr", "--token-file", "/t"],
        ["tcp-tunnel", "--environment-id", "env", "--proxy-url", "not a url"],
        ["tcp-tunnel", "--environment-id", "env", "--unknown-flag", "1"],
        ["tcp-tunnel", "--environment-id", "a", "--environment-id", "b"],
    ]:
        yield "parse_args", argv

    # Route / origin / mode validation before any network I/O or credential lookup
    for argv in [
        ["tcp-tunnel", "--environment-id", "", "--proxy-url", PUBLIC_GATEWAY],
        ["tcp-tunnel", "--environment-id", "a" * 257, "--proxy-url", PUBLIC_GATEWAY],
        ["tcp-tunnel", "--environment-id", "bad\r\nvalue", "--proxy-url", PUBLIC_GATEWAY],
        ["tcp-tunnel", "--environment-id", "bad value", "--proxy-url", PUBLIC_GATEWAY],
        ["tcp-tunnel", "--environment-id", "bad/slash", "--proxy-url", PUBLIC_GATEWAY],
        ["tcp-tunnel", "--environment-id", "valid", "--proxy-url", "http://codex-portals.api.openai.com"],
        ["tcp-tunnel", "--environment-id", "valid", "--proxy-url", "https://codex-portals.api.openai.com.attacker.net"],
        ["tcp-tunnel", "--environment-id", "valid", "--proxy-url", "https://codex-portals.api.openai.com:4443"],
        ["tcp-tunnel", "--environment-id", "valid", "--proxy-url", "https://user@codex-portals.api.openai.com"],
        ["tcp-tunnel", "--environment-id", "valid", "--proxy-url", "https://codex-portals.api.openai.com/extra"],
        ["tcp-tunnel", "--environment-id", "valid", "--proxy-url", "https://codex-portals.api.openai.com?q=1"],
        ["tcp-tunnel", "--environment-id", "valid", "--proxy-url", "https://codex-portals.api.openai.com#frag"],
        ["tcp-tunnel", "--target", "[::1]:22", "--token-file", "/private/token"],
        ["tcp-tunnel", "--target", "10.0.0.1:0", "--token-file", "/private/token"],
        ["tcp-tunnel", "--target", "10.0.0.1:22", "--token-file", "/private/token", "--proxy-url", "https://evil.example"],
        ["tcp-tunnel", "--target", "10.0.0.1:22", "--token-file", "/private/token", "--transport", "websocket"],
    ]:
        yield "validate_route", argv

    # Missing token file error on run_ssh_proxy_from_file
    for argv in [
        ["tcp-tunnel", "--environment-id", "env_ok"],
        ["tcp-tunnel", "--environment-id", "env_ok", "--port", "2222"],
    ]:
        yield "token_file_missing", argv


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="tcp-tunnel-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-tcp-tunnel", "codex-utils-json-equality"],
            Path(__file__).resolve().with_name("tcp_tunnel_oracle.rs"),
            oracle,
            extra=("serde_json", "clap", "tokio", "anyhow"),
        )
        blood = build_consumer(
            stage / "client",
            compiler,
            "tcp_tunnel_consumer.blood.in",
            "codex_tcp_tunnel",
            registry=("http", "tls", "tls.io"),
        )
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:6]:
                print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"tcp_tunnel: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"tcp_tunnel: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
