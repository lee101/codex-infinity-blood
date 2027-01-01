"""Provider data, overrides and credential routes, with no network access."""

import itertools

from native_parity import verify


def cases():
    for url in (None, "https://example.org/v1", "https://chatgpt.com/backend-api/codex///"):
        yield "builtins", url
    for mode, residency in itertools.product(
        [None, "apikey", "chatgpt", "chatgptAuthTokens", "headers", "agentIdentity",
         "personalAccessToken", "bedrockApiKey", "bedrockAccessKeys"], [None, "us"],
    ):
        yield "transport", [mode, residency]

    names = ["", "DeepSeek", "Amazon Bedrock", "Amazon Bedrock Runtime", "OpenAI", "Google Cloud Vertex AI"]
    for name, fields in itertools.product(names, [
        {}, {"wire_api": "chat"}, {"wire_api": "other"}, {"base_url": "https://host/backend-api/codex///"},
        {"base_url": "https://host/v1"}, {"usage_url": "https://example.org"},
        {"credential_file": "relative"}, {"env_key": "LOCAL_TEST_VALUE"}, {"env_key": "NOT_SET"},
        {"requires_openai_auth": True, "env_key": "NOT_SET", "env_key_instructions": "Help."},
        {"http_headers": {"Bad Key": "test", "X-OpenAI-Actor-Authorization": "fixture", "X-Empty": ""}},
        {"http_headers": {"X-Demo": "first"}, "env_http_headers": {"x-demo": "LOCAL_TEST_VALUE"}},
        {"include_internal_metadata": True, "capabilities": {"trusted_guardian_catalog": True,
         "tool_search_fallback": True, "cyber_access_programs": False, "remote_compaction": "v2"}},
        {"experimental_bearer_token": "fixture", "auth": {"command": "auth"}},
        {"auth": {"command": " "}}, {"auth": {"command": "run", "timeout_ms": 0}},
    ]):
        yield "inspect", dict(name=name, **fields)
    for n in [0, 1, 400, 401, 2**32, 2**64 - 1, -1]:
        yield "inspect", dict(request_max_retries=n, stream_max_retries=n,
                              stream_idle_timeout_ms=n, websocket_connect_timeout_ms=n)
    for key in ["aws", "gateway_oauth"]:
        for command, timeout in itertools.product(["", "aws", "subdir/aws", "../aws", "/path/aws", ".", "a b"], [0, 1, 5000]):
            export = {"command": command, "args": ["--sample"], "timeout_ms": timeout}
            yield "inspect", {key: {"credential_export": export}, "base_url": "https://gateway.example"}
            if key == "aws":
                yield "inspect", {"aws": {"auth_refresh": export}}
    for flags in itertools.product([False, True], repeat=5):
        entries = [("env_key", "NONE"), ("auth", {"command": "run"}), ("requires_openai_auth", True),
                   ("experimental_bearer_token", "fixture"), ("supports_websockets", True)]
        yield "inspect", {"aws": {}, **{k: v for (k, v), use in zip(entries, flags, strict=True) if use}}

    base = "https://host.example"
    login = dict(authorization_url=base + "/authorize", token_url=base + "/token", client_id="demo")
    for extra in [{}, {"device_authorization_url": base}, {"credentials_store": "file"}, {"scopes": ["a", "b"]}]:
        yield "session", {**login, **extra}
    headers = ["Authorization", "Proxy-Authorization", "Cookie", "X-Gateway", "X-Codex-A", "x-openai-B",
               "chatgpt-account-id", "Sec-WebSocket-Key", "host", "Connection", "Bad Key", "A"]
    deliveries = [{"kind": "cookie", "name": name} for name in ["id", "", "bad key"]]
    deliveries += [dict(kind="header", name=h, scheme=s) for h in headers for s in ["Bearer", "Test", "Bad token"]]
    for delivery in deliveries:
        for token in ["", "demo", "one\ntwo"]:
            yield "delivery", [delivery, token]
        for provider in [{}, {"requires_openai_auth": True}, {"http_headers": {"X-Gateway": "fixture"}},
                         {"env_key": "NONE"}, {"aws": {}}, {"usage_url": "https://other.example/test"}]:
            yield "inspect", dict(provider, base_url=base, gateway_oauth=dict(login, delivery=delivery))
    for target in [base, base + ":443/v1", "https://host.example:444", "http://host.example", "https://other.example"]:
        for field in ["usage_url", "model_catalog_url", "base_url"]:
            yield "inspect", {"base_url": base, field: target, "gateway_oauth": login}
    for name in headers:
        yield "inspect", dict(base_url=base, requires_openai_auth=True,
                              gateway_oauth=dict(login, openai_delivery=dict(kind="header", name=name)))
    second = dict(login, delivery=dict(kind="header", name="X-Second"))
    for extra in [{}, {"client_id": ""}, {"credentials_store": "file"}, {"redirect_port": 0}, {"redirect_port": 9090},
                  {"device_authorization_url": "http://unsafe.example"}, {"device_authorization_url": base},
                  {"delivery": {"kind": "header", "name": "Authorization"}}, {"additional": "unknown"}]:
        yield "inspect", dict(base_url=base, gateway_oauth=dict(gateway_sso=login, two=dict(second, **extra)))
    for cfg in [{}, {"": login}, {"second": second}, {"credential_export": {"command": "run"}, **login}]:
        yield "inspect", dict(base_url=base, usage_url=base + "/usage", gateway_oauth=cfg)

    for key in ["gcp", "amazon-bedrock", "amazon-bedrock-runtime", "custom", "deepseek", "openai"]:
        for override in [{}, {"http_headers": {"X-Test": "v"}}, {"base_url": base}, {"project_id": "abc"},
                         {"name": "other"}, {"aws": {"region": "r"}}, {"credential_file": "relative"},
                         {"credential_file": "/tmp/abc"}, {"env_key": "MISSING"}, {"supports_websockets": True}]:
            yield "merge", {key: override}
    for url in ["https://chatgpt.com/catalog", "HTTPS://CHATGPT.COM/", "https://api.chatgpt.com:443/a",
                "https://chat.openai.com", "https://chatgpt-staging.com", "https://notchatgpt.com",
                "http://chatgpt.com", "https://user@chatgpt.com", "https://chatgpt.com@example.org", "", "text"]:
        yield "merge", {"openai": {"model_catalog_url": url}}


if __name__ == "__main__":
    verify(
        "provider_info", "codex-model-provider-info", cases(),
        direct=("codex_protocol",), extra=("codex_protocol",),
        environments=({}, {"CODEX_OSS_PORT": "+3456", "LOCAL_TEST_VALUE": "example", "OPENAI_PROJECT": "fixture"},
                      {"CODEX_OSS_BASE_URL": "https://example.org/oss", "LOCAL_TEST_VALUE": "  "}),
    )
