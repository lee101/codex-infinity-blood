"""Compare codex-network-proxy policy, IP/CIDR/NAT64, domain patterns, config, constraints,
environment policy, credential broker validation, attribution framing, HTTP transaction limits,
remote config serialization, host_blocked decisions, and env/shell helpers against Rust."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def cases():
    # 1. normalize_host (12 cases)
    for host in [
        "Example.COM",
        "example.com.",
        "  API.OpenAI.COM...  ",
        "api.example.com:443",
        "[::1]:8080",
        "[2001:DB8::1]:443",
        "[fe80::1%25eth0]:80",
        "[fe80::1%eth0]",
        "fe80::1%eth0",
        "::1",
        "LOCALHOST.",
        "sub.domain.test:8443",
    ]:
        yield "normalize_host", host

    # 2. is_non_public_ip (26 cases: IPv4, IPv6, IPv4-mapped, NAT64 RFC 6052 & RFC 8215, invalid rejected)
    for raw in [
        "127.0.0.1",
        "127.255.255.254",
        "10.0.0.1",
        "172.16.0.1",
        "172.31.255.255",
        "172.32.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "100.127.255.254",
        "100.128.0.1",
        "0.0.0.0",
        "255.255.255.255",
        "192.0.2.1",
        "198.51.100.5",
        "203.0.113.9",
        "198.18.0.1",
        "224.0.0.1",
        "240.0.0.1",
        "1.1.1.1",
        "8.8.8.8",
        "93.184.216.34",
        "::1",
        "::",
        "fc00::1",
        "fd12:3456::1",
        "fe80::1",
        "ff02::1",
        "2001:db8::1",
        "2606:4700:4700::1111",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.5",
        "::ffff:8.8.8.8",
        "64:ff9b::10.0.0.1",
        "64:ff9b::1.1.1.1",
        "64:ff9b:1::1.1.1.1",
        "not-an-ip",
    ]:
        yield "is_non_public_ip", raw

    # 3. canonical_allow_pattern (accepted + rejected)
    for pat in [
        "Example.COM",
        "api.example.com.",
        "*.example.com",
        "*.EXAMPLE.COM.",
        "*",
        "1.1.1.1",
        "10.0.0.0/8",
        "[2001:DB8::1]",
        "2001:db8::/32",
        "localhost",
        # Rejected
        "",
        "   ",
        "https://example.com",
        "example.com/path",
        "**.example.com",
        "*.",
        "bad host",
        "[::1",
    ]:
        yield "canonical_allow_pattern", pat

    # 4. canonical_deny_pattern (accepted + rejected)
    for pat in [
        "evil.example.com",
        "*.EVIL.EXAMPLE.COM.",
        "10.0.0.0/8",
        "192.168.1.5",
        "localhost",
        # Rejected (global wildcard forbidden in deny)
        "*",
        "*. ",
        "",
        "https://evil.example",
        "**.evil.example",
    ]:
        yield "canonical_deny_pattern", pat

    # 5. canonical_review_pattern (accepted + rejected)
    for pat in [
        "review.example.com",
        "*.REVIEW.EXAMPLE.COM.",
        "198.51.100.0/24",
        "*",
        "",
        "https://review.example.com",
        "bad review",
    ]:
        yield "canonical_review_pattern", pat

    # 6. host_and_port_from_network_addr
    for value, default_port in [
        ("127.0.0.1:3128", 8080),
        ("127.0.0.1", 3128),
        ("http://127.0.0.1:8888", 3128),
        ("https://proxy.example.com:8443/path", 3128),
        ("http://proxy.example.com", 3128),
        ("[::1]:1080", 8080),
        ("[::1]", 1080),
        ("socks5h://127.0.0.1:8081", 1080),
        ("   127.0.0.1:9000   ", 3128),
        ("localhost:8080", 3128),
    ]:
        yield "host_and_port_from_network_addr", {"value": value, "default_port": default_port}

    # 7. managed_proxy_ports (accepted + rejected)
    for cfg in [
        {"enabled": False},
        {"enabled": True, "proxy_url": "http://127.0.0.1:3128", "enable_socks5": False},
        {
            "enabled": True,
            "proxy_url": "http://127.0.0.1:3128",
            "socks_url": "http://127.0.0.1:8081",
            "enable_socks5": True,
        },
        {
            "enabled": True,
            "proxy_url": "http://127.0.0.1:4000",
            "socks_url": "http://127.0.0.1:4000",
            "enable_socks5": True,
        },
        # Rejected: ephemeral port 0
        {"enabled": True, "proxy_url": "http://127.0.0.1:0", "enable_socks5": False},
        {
            "enabled": True,
            "proxy_url": "http://127.0.0.1:3128",
            "socks_url": "http://127.0.0.1:0",
            "enable_socks5": True,
        },
    ]:
        yield "managed_proxy_ports", cfg

    # 8. static_config_parse (relaxed & strict, accepted + rejected)
    static_docs = [
        (False, json.dumps({"network": {"enabled": True, "mode": "full"}})),
        (True, json.dumps({"network": {"enabled": True, "mode": "full"}, "constraints": {}})),
        (
            True,
            json.dumps({
                "network": {
                    "enabled": True,
                    "mode": "limited",
                    "domains": {"api.openai.com": "allow", "evil.test": "deny"},
                },
                "constraints": {"enabled": True, "mode": "limited"},
            }),
        ),
        (
            False,
            json.dumps({
                "network": {"enabled": True, "enable_socks5": True},
                "metadata": {"source": "unit-test"},
            }),
        ),
        # Rejected in strict: metadata disallowed
        (
            True,
            json.dumps({
                "network": {"enabled": True},
                "constraints": {},
                "metadata": {"source": "unit-test"},
            }),
        ),
        # Rejected in strict: missing constraints
        (True, json.dumps({"network": {"enabled": True}})),
        # Rejected: unknown top-level field
        (False, json.dumps({"network": {"enabled": True}, "unknown_top": 1})),
        # Rejected: unknown nested field
        (True, json.dumps({"network": {"enabled": True, "bogus": 1}, "constraints": {}})),
        # Rejected: trailing tokens
        (False, '{"network":{"enabled":true}} trailing'),
        # Rejected: invalid JSON
        (False, "{not-json"),
    ]
    for strict, raw in static_docs:
        yield "static_config_parse", {"strict": strict, "raw": raw}

    # 9. validate_policy_constraints (accepted + rejected across every constraint rule)
    for cfg, constraints in [
        # Accepted: valid subset
        (
            {"enabled": True, "mode": "limited", "domains": {"api.openai.com": "allow", "evil.test": "deny"}},
            {
                "enabled": True,
                "mode": "limited",
                "allowed_domains": ["*.openai.com"],
                "allowlist_expansion_enabled": False,
                "denied_domains": ["evil.test"],
            },
        ),
        # Accepted: allowlist expansion enabled allows adding new domains
        (
            {"enabled": True, "domains": {"api.openai.com": "allow", "extra.example.com": "allow"}},
            {"allowed_domains": ["api.openai.com"], "allowlist_expansion_enabled": True},
        ),
        # Accepted: allow_local_binding = false under constraint false
        (
            {"enabled": True, "allow_local_binding": False},
            {"allow_local_binding": False},
        ),
        # Accepted: unix socket subset
        (
            {"enabled": True, "unix_sockets": {"/run/allowed.sock": "allow"}},
            {"allow_unix_sockets": ["/run/allowed.sock", "/run/other.sock"]},
        ),
        # Rejected: enabled mismatch (constraint false, cfg true)
        ({"enabled": True}, {"enabled": False}),
        # Rejected: mode escalation (constraint limited, cfg full)
        ({"enabled": True, "mode": "full"}, {"mode": "limited"}),
        # Rejected: allow_upstream_proxy escalation
        ({"enabled": True, "allow_upstream_proxy": True}, {"allow_upstream_proxy": False}),
        # Rejected: dangerously_allow_non_loopback_proxy escalation
        (
            {"enabled": True, "dangerously_allow_non_loopback_proxy": True},
            {"dangerously_allow_non_loopback_proxy": False},
        ),
        # Rejected: dangerously_allow_all_unix_sockets escalation
        (
            {"enabled": True, "dangerously_allow_all_unix_sockets": True},
            {"dangerously_allow_all_unix_sockets": False},
        ),
        # Rejected: allow_local_binding escalation
        ({"enabled": True, "allow_local_binding": True}, {"allow_local_binding": False}),
        # Rejected: allowed_domains outside constraint with allowlist_expansion_enabled = false
        (
            {"enabled": True, "domains": {"outside.example.com": "allow"}},
            {"allowed_domains": ["api.openai.com"], "allowlist_expansion_enabled": False},
        ),
        # Rejected: allowed_domains outside constraint with allowlist_expansion_enabled = None
        (
            {"enabled": True, "domains": {"outside.example.com": "allow"}},
            {"allowed_domains": ["api.openai.com"]},
        ),
        # Rejected: missing required denied domain
        (
            {"enabled": True, "domains": {"api.openai.com": "allow"}},
            {"denied_domains": ["blocked.example.com"]},
        ),
        # Rejected: unix socket not in constraint allowlist
        (
            {"enabled": True, "unix_sockets": {"/run/forbidden.sock": "allow"}},
            {"allow_unix_sockets": ["/run/allowed.sock"]},
        ),
        # Rejected: global wildcard in denied_domains
        ({"enabled": True, "domains": {"*": "deny"}}, {}),
        # Rejected: mitm_hooks configured when mitm = false
        (
            {
                "enabled": True,
                "mitm": False,
                "mitm_hooks": [
                    {
                        "name": "h1",
                        "match": {"host": "api.example.com"},
                        "actions": {"inject_headers": [{"name": "X-Test", "value": "1"}]},
                    }
                ],
            },
            {},
        ),
        # Rejected: mitm_hooks injecting forbidden User-Agent header
        (
            {
                "enabled": True,
                "mitm": True,
                "mitm_hooks": [
                    {
                        "name": "h-ua",
                        "match": {"host": "api.example.com"},
                        "actions": {"inject_headers": [{"name": "User-Agent", "value": "bad"}]},
                    }
                ],
            },
            {},
        ),
    ]:
        yield "validate_policy_constraints", {"config": cfg, "constraints": constraints}

    # 10. environment_policy_roundtrip
    for base, policy, managed_only in [
        (
            {"enabled": True, "domains": {"api.openai.com": "allow"}},
            {
                "requiresProxy": True,
                "domains": {"github.com": "allow", "evil.test": "deny"},
                "unixSockets": None,
                "allowUpstreamProxy": True,
                "dangerouslyAllowAllUnixSockets": False,
                "allowLocalBinding": None,
                "managedAllowedDomainsOnly": False,
            },
            False,
        ),
        (
            {"enabled": True, "domains": {"api.openai.com": "allow", "bad.test": "deny"}},
            {
                "requiresProxy": True,
                "domains": {"bad.test": "allow", "ok.test": "allow"},
                "unixSockets": None,
                "allowUpstreamProxy": False,
                "dangerouslyAllowAllUnixSockets": False,
                "allowLocalBinding": False,
                "managedAllowedDomainsOnly": True,
            },
            True,
        ),
        (
            {"enabled": True, "unix_sockets": {"/tmp/a.sock": "allow"}},
            {
                "requiresProxy": True,
                "domains": None,
                "unixSockets": {"/tmp/a.sock": "allow", "/tmp/b.sock": "allow"},
                "allowUpstreamProxy": True,
                "dangerouslyAllowAllUnixSockets": False,
                "allowLocalBinding": True,
                "managedAllowedDomainsOnly": False,
            },
            False,
        ),
        (
            {"enabled": True, "domains": {"example.com": "allow"}, "allow_local_binding": True},
            {
                "requiresProxy": False,
                "domains": None,
                "unixSockets": None,
                "allowUpstreamProxy": False,
                "dangerouslyAllowAllUnixSockets": False,
                "allowLocalBinding": False,
                "managedAllowedDomainsOnly": False,
            },
            False,
        ),
    ]:
        yield "environment_policy_roundtrip", {
            "base": base,
            "policy": policy,
            "managed_allowed_domains_only": managed_only,
        }

    # 11. validate_credential_provider (accepted + rejected)
    valid_provider = {
        "env": ["MY_CUSTOM_TOKEN"],
        "patterns": ["^tok_[A-Za-z0-9]{12,}$"],
        "url_prefixes": ["https://api.example.com"],
        "auth": ["bearer"],
    }
    for pid, pcfg in [
        ("custom_api", valid_provider),
        (
            "header_api",
            {
                "env": ["CUSTOM_HEADER_KEY"],
                "patterns": ["^hk_[A-Za-z0-9]{12,}$"],
                "url_prefixes": ["https://api.example.com:8443/v1/"],
                "auth": ["header"],
                "header": "X-Api-Key",
            },
        ),
        (
            "loopback_http",
            {
                "env": ["LOCAL_DEV_TOKEN"],
                "patterns": ["^dev_[A-Za-z0-9]{12,}$"],
                "url_prefixes": ["http://127.0.0.1:8080"],
                "auth": ["bearer", "basic"],
            },
        ),
        # Rejected: empty id
        ("", valid_provider),
        # Rejected: empty env
        ("bad_env", {**valid_provider, "env": []}),
        # Rejected: empty patterns
        ("bad_pat", {**valid_provider, "patterns": []}),
        # Rejected: empty url_prefixes
        ("bad_dst", {**valid_provider, "url_prefixes": []}),
        # Rejected: invalid regex pattern
        ("bad_re", {**valid_provider, "patterns": ["[unclosed"]}),
        # Rejected: non-loopback plain http destination
        ("bad_http", {**valid_provider, "url_prefixes": ["http://api.example.com"]}),
        # Rejected: header auth without header
        ("bad_hdr", {**valid_provider, "auth": ["header"]}),
        # Rejected: bearer auth with header set
        ("bad_bearer_hdr", {**valid_provider, "auth": ["bearer"], "header": "X-Extra"}),
    ]:
        yield "validate_credential_provider", {"id": pid, "config": pcfg}

    # 12. write_attribution_frame (accepted + rejected)
    for tok in [
        "a",
        "exec-token-12345",
        "x" * 128,
        # Rejected
        "",
        "y" * 129,
    ]:
        yield "write_attribution_frame", tok

    # 13. http_transaction_valid (accepted + rejected)
    h_ok = "a" * 64
    h_upper = "A" * 64
    h_short = "a" * 63
    for tx in [
        {"method": "GET", "target_sha256": h_ok, "headers_sha256": h_ok, "body_sha256": h_ok, "body_bytes": 0},
        {"method": "POST", "target_sha256": h_ok, "headers_sha256": h_ok, "body_sha256": h_ok, "body_bytes": 16 * 1024 * 1024},
        {"method": "PATCH", "target_sha256": h_ok, "headers_sha256": h_ok, "body_sha256": h_ok, "body_bytes": 42},
        # Rejected: unsupported method
        {"method": "CONNECT", "target_sha256": h_ok, "headers_sha256": h_ok, "body_sha256": h_ok, "body_bytes": 0},
        # Rejected: exceeds 16 MiB
        {"method": "POST", "target_sha256": h_ok, "headers_sha256": h_ok, "body_sha256": h_ok, "body_bytes": 16 * 1024 * 1024 + 1},
        # Rejected: uppercase hex
        {"method": "GET", "target_sha256": h_upper, "headers_sha256": h_ok, "body_sha256": h_ok, "body_bytes": 0},
        # Rejected: wrong hash length
        {"method": "GET", "target_sha256": h_ok, "headers_sha256": h_short, "body_sha256": h_ok, "body_bytes": 0},
        # Rejected: unknown field
        {"method": "GET", "target_sha256": h_ok, "headers_sha256": h_ok, "body_sha256": h_ok, "body_bytes": 0, "extra": 1},
    ]:
        yield "http_transaction_valid", tx

    # 14. remote_config_from_effective (accepted + rejected)
    for cfg in [
        {"enabled": True, "mode": "full", "enable_socks5": True, "domains": {"api.openai.com": "allow"}},
        {"enabled": True, "mode": "limited", "mitm": False, "unix_sockets": {"/run/test.sock": "allow"}},
        # Rejected: mitm = true not supported in remote proxy config without allowed fields? Let's compare directly with Rust!
        {"enabled": True, "mitm": True},
        {
            "enabled": True,
            "mitm": True,
            "mitm_hooks": [
                {
                    "name": "h",
                    "match": {"host": "api.example.com"},
                    "actions": {"inject_headers": [{"name": "X-A", "value": "1"}]},
                }
            ],
        },
        {"enabled": True, "mitm": True, "mitm_ca": {"cert_path": "/tmp/ca.pem", "key_path": "/tmp/ca.key"}},
    ]:
        yield "remote_config_from_effective", cfg

    # 15. host_blocked (deterministic IP literals, localhost, denied/not-allowed, allow_local_binding=true)
    base_allow = {
        "enabled": True,
        "domains": {
            "*.example.com": "allow",
            "secret.example.com": "deny",
            "1.1.1.1": "allow",
            "10.0.0.1": "allow",
            "127.0.0.1": "allow",
            "192.168.0.0/16": "deny",
        },
        "allow_local_binding": False,
    }
    for cfg, constraints, host, port in [
        (base_allow, {}, "1.1.1.1", 443),
        (base_allow, {}, "8.8.8.8", 443),
        (base_allow, {}, "secret.example.com", 443),
        (base_allow, {}, "other.invalid", 443),
        (base_allow, {}, "127.0.0.1", 8080),
        (base_allow, {}, "10.0.0.1", 80),
        (base_allow, {}, "192.168.1.10", 80),
        (base_allow, {}, "localhost", 8080),
        (base_allow, {}, "foo.localhost", 8080),
        (base_allow, {}, "[::1]", 8080),
        (base_allow, {}, "169.254.169.254", 80),
        (base_allow, {}, "0x7f000001", 80),
        # With allow_local_binding = true, domain allowlist works without DNS lookup
        ({**base_allow, "allow_local_binding": True}, {}, "api.example.com", 443),
        ({**base_allow, "allow_local_binding": True}, {}, "secret.example.com", 443),
        ({**base_allow, "allow_local_binding": True}, {}, "127.0.0.1", 8080),
        ({**base_allow, "allow_local_binding": True}, {}, "192.168.1.5", 80),
        # Explicit localhost allowlist with allow_local_binding = false
        ({"enabled": True, "domains": {"localhost": "allow"}, "allow_local_binding": False}, {}, "localhost", 8080),
        # Wildcard allow with allow_local_binding = false still blocks local literals
        ({"enabled": True, "domains": {"*": "allow"}, "allow_local_binding": False}, {}, "127.0.0.1", 8080),
        ({"enabled": True, "domains": {"*": "allow"}, "allow_local_binding": False}, {}, "1.1.1.1", 443),
    ]:
        yield "host_blocked", {"config": cfg, "constraints": constraints, "host": host, "port": port}

    # 16. env_and_shell_helpers
    yield "env_and_shell_helpers", {
        "kind": "broker_keys",
        "env": {
            "GITHUB_TOKEN": "ghp_000000000000000000000000000000000000",
            "CUSTOM_VAR": "hello",
            "CODEX_NETWORK_PROXY_CREDENTIAL_BROKER_ACTIVE": "1",
        },
    }
    for key in [
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "OPENAI_API_KEY",
        "PATH",
        "HOME",
        "AWS_SECRET_ACCESS_KEY",
    ]:
        yield "env_and_shell_helpers", {"kind": "is_provider_key", "key": key}
    yield "env_and_shell_helpers", {
        "kind": "proxy_env",
        "env": {
            "HTTP_PROXY": "http://127.0.0.1:3128",
            "https_proxy": "http://127.0.0.1:3128",
            "NO_PROXY": "localhost,127.0.0.1",
            "CODEX_PROXY_ACTIVE": "1",
            "KEEP_ME": "yes",
        },
        "key": "HTTPS_PROXY",
        "value": "http://127.0.0.1:3128",
    }
    yield "env_and_shell_helpers", {
        "kind": "proxy_env",
        "env": {"KEEP_ME": "yes"},
        "key": "KEEP_ME",
        "value": "yes",
    }
    for argv, arg0, snap_name, snap_path, env in [
        (["/bin/zsh", "-lc", "echo hi"], None, "zsh", "/bin/zsh", {}),
        (["/bin/zsh", "-c", "echo hi"], None, "zsh", "/bin/zsh", {}),
        (["/bin/zsh", "-lc", "echo hi"], "login", "zsh", "/bin/zsh", {}),
        (["/bin/bash", "-c", "echo hi"], None, None, None, {}),
        (["/bin/bash", "-c", "echo hi"], None, None, None, {"BASH_ENV": "/tmp/rc"}),
        (["/bin/sh", "-c", "echo hi"], None, None, None, {}),
    ]:
        yield "env_and_shell_helpers", {
            "kind": "shell_startup",
            "argv": argv,
            "arg0": arg0,
            "snap_name": snap_name,
            "snap_path": snap_path,
            "env": env,
        }


def build_blood_consumer(stage, compiler):
    if Path("crates/codex_network_proxy").exists():
        return build_consumer(
            stage / "client",
            compiler,
            "network_proxy_consumer.blood.in",
            "codex_network_proxy",
            "codex_network_policy_types",
            "codex_utils_path_uri",
        )
    # Pre-integration standalone staging fallback (used before coordinator wires crates/codex_network_proxy).
    stage_src = Path(
        os.environ.get("CODEX_NETWORK_PROXY_STAGE_DIR", "/nvme0n1-disk/tmp/stage_network_proxy")
    )
    client = stage / "client"
    crates = client / "crates"
    crates.mkdir(parents=True)
    for dep in (
        "codex_network_policy_types",
        "codex_utils_absolute_path",
        "codex_utils_home_dir",
        "codex_utils_path_uri",
        "codex_utils_model_facing_id",
        "codex_network_proxy",
    ):
        src = stage_src / dep if (stage_src / dep).exists() else Path("crates", dep)
        shutil.copytree(src, crates / dep, ignore=shutil.ignore_patterns("*tests.blood"))
    (client / "workspace.blood").write_text(
        'Workspace {\n    members: [".", "crates/*"]\n    toolchain: "0.0.24"\n}\n'
    )
    (client / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_network_proxy", caps: [.Clock, .Env, .Fs, .Net, .Random, .Stdio] }\n'
        '    Dep { name: "codex_network_policy_types", caps: [] }\n'
        '    Dep { name: "codex_utils_path_uri", caps: [] }\n'
        "] }\n"
    )
    shutil.copyfile(Path(__file__).with_name("network_proxy_consumer.blood.in"), client / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=client, check=True)
    return client / "probe"


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="network-proxy-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-network-proxy"],
            Path(__file__).resolve().with_name("network_proxy_oracle.rs"),
            oracle,
            extra=("serde_json", "tokio"),
        )
        blood = build_blood_consumer(stage, compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:12]:
                print(f"{row[:240]}\nRust:  {expected[:360]}\nBlood: {result[:360]}", file=sys.stderr)
            raise ValueError(f"network_proxy: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(
            f"network_proxy: {size} Rust comparisons across {len(counts)} operations, "
            f"{accepted} accepted, {size - accepted} rejected"
        )


if __name__ == "__main__":
    main()
