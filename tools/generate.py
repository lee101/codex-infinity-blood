"""Only replace generated.blood after the entire manifest succeeds."""

import pathlib
import subprocess
import sys
import tempfile

from libraries import stage_libraries

out = pathlib.Path("generated.blood")
with tempfile.TemporaryDirectory(dir=".") as stage:
    tmp = pathlib.Path(stage) / out.name
    module = "utils/string/src/truncate.rs"
    selection = pathlib.Path(stage) / "selected.tsv"
    rows = pathlib.Path("port.tsv").read_text().splitlines()
    selection.write_text("\n".join(r for r in rows if not r.startswith(module + "\t")))
    with tmp.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "port", sys.argv[1], selection, "codex_infinity_blood"],
            stdout=sink,
            check=True,
        )
    model_code = pathlib.Path(stage) / "model_instructions.blood"
    with model_code.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "model-instructions", sys.argv[1], "codex_infinity_blood.model_instructions"],
            stdout=sink, check=True,
        )
    libraries = stage_libraries(sys.argv[1], sys.argv[2], stage)
    routes = pathlib.Path(stage) / "routes.blood"
    with routes.open("w") as sink:
        for source, name in [
            ("login/src/auth/api_key.rs", "api_key"),
            ("ollama/src/url.rs", "ollama"),
            ("http-client/src/openai_headers.rs", "headers"),
            ("apply-patch/src/seek_sequence.rs", "patch"),
            ("utils/cli/src/legacy_fields.rs", "legacy"),
            ("utils/plugins/src/mcp_connector.rs", "connector"),
        ]:
            subprocess.run(
                [
                    sys.argv[2],
                    "module",
                    pathlib.Path(sys.argv[1]) / source,
                    "codex_infinity_blood." + name,
                ],
                stdout=sink,
                check=True,
            )
        subprocess.run(
            [
                sys.argv[2], "endpoints",
                pathlib.Path(sys.argv[1]) / "http-client/src",
                "codex_infinity_blood.hosts",
            ],
            stdout=sink,
            check=True,
        )
    protocol = pathlib.Path(stage) / "wire.blood"
    with protocol.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "projection",
                pathlib.Path(sys.argv[1]) / "protocol/src/models.rs",
                "codex_infinity_blood.call",
                "ResponseItem::FunctionCall",
                "name",
                "arguments",
                "call_id",
            ],
            stdout=sink,
            check=True,
        )
        for namespace, kind, fields in [
            ("event", "ResponsesStreamEvent", ["kind", "delta"]),
            (
                "usage",
                "ResponseCompletedUsage",
                ["input_tokens", "output_tokens", "total_tokens"],
            ),
            (
                "cache",
                "ResponseCompletedInputTokensDetails",
                ["cached_tokens", "cache_write_tokens"],
            ),
            ("reasoning", "ResponseCompletedOutputTokensDetails", ["reasoning_tokens"]),
        ]:
            subprocess.run(
                [
                    sys.argv[2],
                    "projection",
                    pathlib.Path(sys.argv[1]) / "codex-api/src/sse/responses.rs",
                    "codex_infinity_blood." + namespace,
                    kind,
                    *fields,
                ],
                stdout=sink,
                check=True,
            )
    base = pathlib.Path(sys.argv[1]) / "prompts"
    compact = pathlib.Path(stage) / "compact.blood"
    with compact.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "resources",
                base,
                base / "src/compact.rs",
                "codex_infinity_blood.compact",
            ],
            stdout=sink,
            check=True,
        )
    prompts = pathlib.Path(stage) / "prompts.blood"
    with prompts.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "module",
                base / "src/update_plan_instructions.rs",
                "codex_infinity_blood.prompts",
            ],
            stdout=sink,
            check=True,
        )
    ideas = pathlib.Path(stage) / "ideas.blood"
    with ideas.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "module",
                pathlib.Path(sys.argv[1]) / "tui/src/chatwidget/idea_prompts.rs",
                "codex_infinity_blood.ideas",
            ],
            stdout=sink,
            check=True,
        )
    patch_parser = pathlib.Path(stage) / "patch_parser.blood"
    with patch_parser.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "patch-parser",
                pathlib.Path(sys.argv[1]) / "apply-patch/src",
                "codex_infinity_blood.patch_parser",
            ],
            stdout=sink,
            check=True,
        )
    continuation = pathlib.Path(stage) / "continuation.blood"
    with continuation.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "slice",
                pathlib.Path(sys.argv[1]) / "core/src/auto_next_prompt.rs",
                "codex_infinity_blood.continuation",
                "truncate",
                "generator_input",
                "generator_instructions",
            ],
            stdout=sink,
            check=True,
        )
    rpc_source = pathlib.Path(sys.argv[1]) / "app-server-protocol/src/protocol"
    derives_ns = "codex_app_server_protocol_noop_macros"
    derives_src = pathlib.Path(sys.argv[1]) / "app-server-protocol-noop-macros/src/lib.rs"
    rpc = pathlib.Path(stage) / "rpc.blood"
    with rpc.open("w") as sink:
        for command, source, name in [
            ("dispatch", "common.rs", "client_request_definitions"),
            ("wire-read", "v1.rs", "InitializeParams"),
            ("wire-read", "v2/diagnostics.rs", "ServerDiagnosticsParams"),
            ("wire", "v2/diagnostics.rs", "ServerDiagnosticsResponse"),
            ("wire-read", "v2/account.rs", "GetAccountParams"),
            ("wire-read", "v1.rs", "GetAuthStatusParams"),
        ]:
            flags = ["--derives", derives_src, derives_ns] if command == "wire-read" else []
            subprocess.run(
                [sys.argv[2], command, rpc_source / source, "codex_infinity_blood.rpc", name, *flags],
                stdout=sink,
                check=True,
            )
    endings = pathlib.Path(stage) / "endings.blood"
    with endings.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "method",
                pathlib.Path(sys.argv[1]) / "apply-patch/src/text_file.rs",
                "codex_infinity_blood", "LineEnding", "as_str",
            ],
            stdout=sink,
            check=True,
        )
    ui = pathlib.Path(stage) / "ui_types.blood"
    with ui.open("w") as sink:
        for relative in [
            "models-manager/src/originator.rs",
            "tui/src/transcript_mode.rs",
            "tui/src/chatwidget/session_header.rs",
        ]:
            source = pathlib.Path(sys.argv[1]) / relative
            subprocess.run(
                [sys.argv[2], "module", source, "codex_infinity_blood." + source.stem],
                stdout=sink,
                check=True,
            )
    guard = pathlib.Path(stage) / "prompt_guard.blood"
    with guard.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "slice",
                pathlib.Path(sys.argv[1]) / "tui/src/dynamic_tools.rs",
                "codex_infinity_blood.guard", "validate_prompt",
            ],
            stdout=sink,
            check=True,
        )
    limit = pathlib.Path(stage) / "response_limit.blood"
    with limit.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "response-limit",
                pathlib.Path(sys.argv[1]) / "http-client/src/transport.rs",
                "codex_infinity_blood.response_limit",
                pathlib.Path(sys.argv[1]) / "http-client/src/response.rs",
                "codex_infinity_blood.network_policy",
                "--transport", "codex_infinity_blood.transport",
            ],
            stdout=sink,
            check=True,
        )
    cookies = pathlib.Path(stage) / "cookies.blood"
    with cookies.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "cookies", pathlib.Path(sys.argv[1]) / "http-client/src",
             "codex_infinity_blood.cookies"],
            stdout=sink, check=True,
        )
    proxy = pathlib.Path(stage) / "proxy.blood"
    with proxy.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "outbound-proxy", pathlib.Path(sys.argv[1]) / "http-client/src",
             "codex_infinity_blood.proxy"],
            stdout=sink, check=True,
        )
    tls = pathlib.Path(stage) / "tls_fallback.blood"
    with tls.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "tls-fallback",
                pathlib.Path(sys.argv[1]) / "http-client/src",
                "codex_infinity_blood.tls_fallback",
            ],
            stdout=sink,
            check=True,
        )
    draft = pathlib.Path(stage) / "request_draft.blood"
    with draft.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "request-draft",
                pathlib.Path(sys.argv[1]) / "http-client/src",
                "codex_infinity_blood.request_draft",
            ],
            stdout=sink,
            check=True,
        )
    request_body = pathlib.Path(stage) / "request_body.blood"
    with request_body.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "request-body",
                pathlib.Path(sys.argv[1]) / "http-client/src/request.rs",
                pathlib.Path(sys.argv[1]) / "core/src/client.rs",
                "codex_infinity_blood.request_body",
            ],
            stdout=sink,
            check=True,
        )
    ca = pathlib.Path(stage) / "custom_ca.blood"
    with ca.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "custom-ca",
                pathlib.Path(sys.argv[1]) / "http-client/src/custom_ca.rs",
                "codex_infinity_blood.custom_ca",
            ],
            stdout=sink,
            check=True,
        )
    errors = pathlib.Path(stage) / "http_errors.blood"
    with errors.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "http-errors",
                pathlib.Path(sys.argv[1]) / "http-client/src",
                "codex_infinity_blood.http_errors",
            ],
            stdout=sink,
            check=True,
        )
    retry = pathlib.Path(stage) / "retry_after.blood"
    with retry.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "retry-after",
                pathlib.Path(sys.argv[1]) / "http-client/src/retry_after.rs",
                "codex_infinity_blood.retry_after",
            ],
            stdout=sink,
            check=True,
        )
    ids = pathlib.Path(stage) / "request_ids.blood"
    with ids.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "request-ids",
                pathlib.Path(sys.argv[1]) / "http-client/src/header_map.rs",
                "codex_infinity_blood.request_ids",
            ],
            stdout=sink,
            check=True,
        )
    headers = pathlib.Path(stage) / "provider_headers.blood"
    with headers.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2], "headers",
                pathlib.Path(sys.argv[1]) / "model-provider-info/src/lib.rs",
                pathlib.Path(sys.argv[1]) / "http-client/src/openai_headers.rs",
                "codex_infinity_blood.provider_headers",
                "ModelProviderInfo", "create_openai_provider",
            ],
            stdout=sink,
            check=True,
        )
    openssl_provider = pathlib.Path(stage) / "openssl_provider.blood"
    with openssl_provider.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-utils-rustls-provider",
                "codex_packages.p_codex_utils_rustls_provider",
                "--openssl-abi",
            ],
            stdout=sink,
            check=True,
        )
    provider = pathlib.Path(stage) / "provider.blood"
    with provider.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-utils-rustls-provider",
                "codex_packages.p_codex_utils_rustls_provider",
                "--rustls-abi",
            ],
            stdout=sink,
            check=True,
        )
    redirect = pathlib.Path(stage) / "redirect.blood"
    with redirect.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "redirect",
             pathlib.Path(sys.argv[1]) / "http-client/src/route_aware_redirect.rs",
             "codex_infinity_blood.redirect"],
            stdout=sink, check=True,
        )
    network = pathlib.Path(stage) / "network_policy.blood"
    with network.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "network-policy", sys.argv[1], "codex_infinity_blood.network_policy"],
            stdout=sink, check=True,
        )
    network.replace("network_policy.blood")
    redirect.replace("redirect.blood")
    limit.replace("response_limit.blood")
    cookies.replace("cookies.blood")
    proxy.replace("proxy.blood")
    tls.replace("tls_fallback.blood")
    draft.replace("request_draft.blood")
    request_body.replace("request_body.blood")
    ca.replace("custom_ca.blood")
    errors.replace("http_errors.blood")
    retry.replace("retry_after.blood")
    ids.replace("request_ids.blood")
    headers.replace("provider_headers.blood")
    openssl_provider.replace("bindings/openssl_provider.blood")
    provider.replace("bindings/codex_utils_rustls_provider/lib.blood")
    guard.replace("prompt_guard.blood")
    ui.replace("ui_types.blood")
    endings.replace("endings.blood")
    commands = pathlib.Path(stage) / "commands.blood"
    with commands.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "commands", pathlib.Path(sys.argv[1]) / "cli/src/main.rs",
             "codex_infinity_blood.commands", "Subcommand"],
            stdout=sink,
            check=True,
        )
    commands.replace("commands.blood")
    rpc.replace("rpc.blood")
    ideas.replace("ideas.blood")
    patch_parser.replace("patch_parser.blood")
    continuation.replace("continuation.blood")
    compact.replace("compact.blood")
    model_code.replace("model_instructions.blood")
    prompts.replace("prompts.blood")
    protocol.replace("wire.blood")
    routes.replace("routes.blood")
    for source, destination in libraries:
        destination.parent.mkdir(exist_ok=True)
        source.replace(destination)
    tmp.replace(out)
