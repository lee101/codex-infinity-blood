"""Compare codex-aws-auth SigV4 signing, profile discovery/validation, config loading and rejection cases against Rust."""

import tempfile
from pathlib import Path

from native_parity import verify


def cases():
    yield "discover", None

    # Profile validation: accepted and rejected cases
    yield "validate_profile", ["work", "us-east-1"]
    yield "validate_profile", ["alpha", "eu-west-1"]
    yield "validate_profile", ["nonexistent", "us-east-1"]
    yield "validate_profile", ["staging", "us-east-1"]

    # Context config loading: accepted and rejected cases
    yield "load_config", ["default", None, "us-east-1", "bedrock"]
    yield "load_config", ["default", "work", None, "bedrock"]
    yield "load_config", ["profile", "work", None, "bedrock"]
    yield "load_config", ["keys", None, "ap-northeast-1", "s3"]
    yield "load_config", ["default", None, "us-east-1", "   "]
    yield "load_config", ["profile", None, "us-east-1", "bedrock"]
    yield "load_config", ["keys", None, "us-east-1", ""]

    # SigV4 signing edge cases (headers, query sorting, ports, encodings, session tokens)
    for tok in [None, "FwoGZXIvYXdzEBAaDExampleSessionToken"]:
        for method, url, headers, body, ts in [
            (
                "POST",
                "https://bedrock-runtime.us-east-1.amazonaws.com/model/anthropic.claude-3/invoke",
                [["content-type", "application/json"]],
                list(b'{"prompt":"hello"}'),
                1700000000,
            ),
            (
                "GET",
                "https://bedrock.eu-west-1.amazonaws.com/foundation-models?byProvider=Anthropic&byOutputModality=TEXT&a=2&a=1&flag",
                [
                    ["Accept", "application/json"],
                    ["x-custom", "  hello   world  "],
                    ["x-multi", "first"],
                    ["X-Multi", "second"],
                    ["user-agent", "codex-test/1.0"],
                    ["x-amzn-trace-id", "Root=1-abc"],
                ],
                [],
                1767225600,
            ),
            (
                "POST",
                "https://bedrock-runtime.us-west-2.amazonaws.com:8443/model/us.anthropic.claude-v1%3A0/converse?z=9&m=5&b=2&a=1&k=7&c=3&d=4",
                [["content-type", "application/json"]],
                list(b""),
                1735689600,
            ),
            (
                "PUT",
                "https://s3.us-east-1.amazonaws.com:443/",
                [["x-amz-content-sha256", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"]],
                [],
                1700000001,
            ),
        ]:
            yield "sign", [
                "AKIAIOSFODNN7EXAMPLE",
                "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
                tok,
                "us-east-1",
                "bedrock",
                method,
                url,
                headers,
                body,
                ts,
            ]

    # Negative / rejected SigV4 cases
    for region, service, method, url, headers in [
        ("us-east-1", "", "POST", "https://bedrock-runtime.us-east-1.amazonaws.com/v1", []),
        ("us-east-1", "   ", "POST", "https://bedrock-runtime.us-east-1.amazonaws.com/v1", []),
        ("", "bedrock", "POST", "https://bedrock-runtime.us-east-1.amazonaws.com/v1", []),
        ("us-east-1", "bedrock", "BAD METHOD", "https://bedrock-runtime.us-east-1.amazonaws.com/v1", []),
        ("us-east-1", "bedrock", "POST", "not a valid url", []),
        ("us-east-1", "bedrock", "POST", "https://bedrock-runtime.us-east-1.amazonaws.com/v1", [["bad header", "val"]]),
        ("us-east-1", "bedrock", "POST", "https://bedrock-runtime.us-east-1.amazonaws.com/v1", [["x-bad", "line1\nline2"]]),
    ]:
        yield "sign", [
            "AKIAIOSFODNN7EXAMPLE",
            "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            None,
            region,
            service,
            method,
            url,
            headers,
            [],
            1700000000,
        ]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="aws-profiles-") as tmp:
        root = Path(tmp)
        cfg = root / "config"
        creds = root / "credentials"
        cfg.write_text("[default]\nregion = us-west-2\n[profile work]\nregion = us-east-1\n[profile staging]\n")
        creds.write_text("[alpha]\naws_access_key_id = AK1\naws_secret_access_key = SK1\n[work]\naws_access_key_id = AK2\naws_secret_access_key = SK2\n")
        verify(
            "aws_auth",
            "codex-aws-auth",
            cases(),
            direct=("codex_http_client",),
            extra=("tokio", "http", "url", "codex-http-client", "aws-credential-types", "aws-sigv4"),
            environments=(
                {
                    "AWS_CONFIG_FILE": str(cfg),
                    "AWS_SHARED_CREDENTIALS_FILE": str(creds),
                    "AWS_EC2_METADATA_DISABLED": "true",
                },
                {
                    "AWS_CONFIG_FILE": str(cfg),
                    "AWS_SHARED_CREDENTIALS_FILE": str(creds),
                    "AWS_PROFILE": "work",
                    "AWS_EC2_METADATA_DISABLED": "true",
                },
            ),
        )
