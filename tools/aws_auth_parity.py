"""Compare codex-aws-auth SigV4 request signing and AWS profile discovery against Rust aws-sigv4/aws-config."""

import tempfile
from pathlib import Path

from native_parity import verify


def cases():
    yield "discover", None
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
                "https://bedrock.eu-west-1.amazonaws.com/foundation-models?byProvider=Anthropic&byOutputModality=TEXT",
                [["accept", "application/json"], ["x-custom", "  hello   world  "]],
                [],
                1767225600,
            ),
            (
                "POST",
                "https://bedrock-runtime.us-west-2.amazonaws.com/model/us.anthropic.claude-v1%3A0/converse",
                [["content-type", "application/json"]],
                list(b""),
                1735689600,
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
            extra=("tokio", "http", "aws-credential-types", "aws-sigv4"),
            environments=(
                {"AWS_CONFIG_FILE": str(cfg), "AWS_SHARED_CREDENTIALS_FILE": str(creds)},
                {"AWS_CONFIG_FILE": str(cfg), "AWS_SHARED_CREDENTIALS_FILE": str(creds), "AWS_PROFILE": "work"},
            ),
        )
