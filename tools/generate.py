"""Only replace generated.blood after the entire manifest succeeds."""

import pathlib
import subprocess
import sys
import tempfile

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
    elapsed = pathlib.Path(stage) / "elapsed.blood"
    with elapsed.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-utils-elapsed",
                "codex_utils_elapsed",
            ],
            stdout=sink,
            check=True,
        )
    absolute_path = pathlib.Path(stage) / "absolute_path.blood"
    with absolute_path.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-utils-absolute-path",
                "codex_utils_absolute_path",
            ],
            stdout=sink,
            check=True,
        )
    text_utils = pathlib.Path(stage) / "string.blood"
    with text_utils.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-utils-string",
                "codex_utils_string",
            ],
            stdout=sink,
            check=True,
        )
    json_equality = pathlib.Path(stage) / "json_equality.blood"
    with json_equality.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-utils-json-equality",
                "codex_utils_json_equality",
            ],
            stdout=sink,
            check=True,
        )
    routes = pathlib.Path(stage) / "routes.blood"
    with routes.open("w") as sink:
        for source, name in [
            ("login/src/auth/api_key.rs", "api_key"),
            ("ollama/src/url.rs", "ollama"),
            ("http-client/src/chatgpt_hosts.rs", "hosts"),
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
    continuation = pathlib.Path(stage) / "continuation.blood"
    with continuation.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "slice",
                pathlib.Path(sys.argv[1]) / "core/src/auto_next_prompt.rs",
                "codex_infinity_blood.continuation",
                "truncate",
            ],
            stdout=sink,
            check=True,
        )
    marker = pathlib.Path(stage) / "buffer_text.blood"
    with marker.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-utils-head-tail-buffer",
                "codex_utils_head_tail_buffer",
            ],
            stdout=sink,
            check=True,
        )
    identity = pathlib.Path(stage) / "identity.blood"
    with identity.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "package", sys.argv[1], "codex-tool-call-id",
             "codex_tool_call_id"],
            stdout=sink,
            check=True,
        )
    rpc_source = pathlib.Path(sys.argv[1]) / "app-server-protocol/src/protocol"
    derives_ns = "codex_app_server_protocol_noop_macros"
    derives_src = pathlib.Path(sys.argv[1]) / "app-server-protocol-noop-macros/src/lib.rs"
    derives = pathlib.Path(stage) / "derives.blood"
    with derives.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "package", sys.argv[1], derives_ns.replace("_", "-"), derives_ns],
            stdout=sink, check=True,
        )
    rpc = pathlib.Path(stage) / "rpc.blood"
    with rpc.open("w") as sink:
        for command, source, name in [
            ("dispatch", "common.rs", "client_request_definitions"),
            ("wire-read", "v1.rs", "InitializeParams"),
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
    policy = pathlib.Path(stage) / "policy.blood"
    with policy.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-network-policy-types",
                "codex_network_policy_types",
            ],
            stdout=sink,
            check=True,
        )
    chunks = pathlib.Path(stage) / "stream_text.blood"
    with chunks.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "package", sys.argv[1], "codex-utils-stream-parser",
             "codex_utils_stream_parser"],
            stdout=sink,
            check=True,
        )
    limit.replace("response_limit.blood")
    retry.replace("retry_after.blood")
    ids.replace("request_ids.blood")
    headers.replace("provider_headers.blood")
    provider.replace("bindings/codex_utils_rustls_provider/lib.blood")
    policy.replace("crates/codex_network_policy_types/lib.blood")
    chunks.replace("crates/codex_utils_stream_parser/lib.blood")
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
    derives.replace(pathlib.Path("crates") / derives_ns / "lib.blood")
    rpc.replace("rpc.blood")
    identity.replace("crates/codex_tool_call_id/lib.blood")
    marker.replace("crates/codex_utils_head_tail_buffer/lib.blood")
    ideas.replace("ideas.blood")
    continuation.replace("continuation.blood")
    modes = pathlib.Path(stage) / "modes.blood"
    with modes.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "package",
                sys.argv[1],
                "codex-collaboration-mode-templates",
                "codex_collaboration_mode_templates",
            ],
            stdout=sink,
            check=True,
        )
    process = pathlib.Path(stage) / "process.blood"
    with process.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "package", sys.argv[1], "codex-utils-process",
             "codex_utils_process"],
            stdout=sink,
            check=True,
        )
    process.replace("crates/codex_utils_process/lib.blood")
    modes.replace("crates/codex_collaboration_mode_templates/lib.blood")
    compact.replace("compact.blood")
    prompts.replace("prompts.blood")
    protocol.replace("wire.blood")
    routes.replace("routes.blood")
    json_equality.replace("crates/codex_utils_json_equality/lib.blood")
    text_utils.replace("crates/codex_utils_string/lib.blood")
    absolute_path.replace("crates/codex_utils_absolute_path/lib.blood")
    elapsed.replace("crates/codex_utils_elapsed/lib.blood")
    tmp.replace(out)
