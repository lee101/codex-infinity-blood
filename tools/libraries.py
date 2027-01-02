"""Materialize separate Blood packages from a single Cargo dependency graph."""

import json
import re
import subprocess
from pathlib import Path


PTY_SYMBOLS = [
    "socketpair", "getsockopt", "send", "pipe2", "open", "close",
    "dup2", "fcntl", "close_range", "read", "write", "poll",
    "posix_openpt", "grantpt", "unlockpt", "ptsname_r", "ioctl", "setsid",
    "setpgid", "getpgid", "getpid", "getppid", "prctl", "signal",
    "kill", "waitpid", "pidfd_open", "pidfd_send_signal", "_Fork", "chdir",
    "execve", "_exit", "tcgetattr", "sigprocmask", "access", "getuid",
]


def stage_image_lock(stage):
    # Isolate the pinned codec; the CLI's HTTP dependencies need unrelated grants.
    lock = Path("package.lock").read_text()
    start = lock.rindex("LockedDep {", 0, lock.index('name: "image"'))
    entry = lock[start : lock.index("}", start) + 1]
    (stage / "package.lock").write_text("Lock { deps: [\n" + entry + "\n] }\n")


ROOTS = [
    "codex-code-mode",
    "codex-plugin-archive-verification",
    "codex-config",
    "codex-exec-server-protocol",
    "codex-voice-host",
    "codex-prompts",
    "codex-utils-cli",
    "codex-otel",
    "codex-secrets",
    "codex-worktree",
    "codex-skills",
    "codex-api",
    "codex-network-proxy",
    "codex-shell-command",
    "codex-code-mode-protocol",
    "codex-guardian-context",
    "codex-state",
    "codex-git-utils",
    "codex-responses-api-proxy",
    "codex-tcp-tunnel",
    "codex-workload-identity",
    "codex-agent-identity",
    "codex-execpolicy",
    "codex-v8-poc",
    "codex-aws-auth",
    "codex-utils-audio",
    "codex-history",
    "codex-file-system",
    "codex-features",
    "codex-model-provider-info",
    "codex-protocol",
    "codex-realtime-webrtc",
    "codex-plugin-host",
    "codex-utils-pty",
    "codex-file-search",
    "codex-file-watcher",
    "codex-client",
    "codex-websocket-client",
    "codex-windows-sandbox-test-support",
    "codex-http-client",
    "codex-git-attribution",
    "codex-agent-message-board-host",
    "codex-message-history",
    "codex-keyring-store",
    "codex-plugin",
    "codex-lmstudio",
    "codex-ollama",
    "codex-user-input",
    "codex-otel-trace-websocket",
    "codex-agent-graph-store",
    "codex-utils-git-discovery",
    "codex-user-verification",
    "codex-mermaid",
    "codex-utils-image",
    "codex-websocket-auth",
    "codex-response-debug-context",
    "codex-connectors-extension",
    "codex-multi-env-copy-file",
    "codex-utils-oss",
    "codex-memories-read",
    "codex-utils-sandbox-summary",
    "codex-utils-sleep-inhibitor",
    "codex-process-hardening",
    "codex-home",
    "codex-execpolicy-rules",
    "codex-http-headers-helper",
    "codex-experimental-api-macros",
    "codex-utils-cargo-bin",
    "codex-protocol-test-support",
    "codex-utils-plugins",
    "codex-uds",
    "codex-context-fragments",
    "codex-utils-output-truncation",
    "codex-utils-approval-presets",
    "codex-turn-milestones",
    "codex-thread-context-ids-test-support",
    "codex-diagnostics",
    "codex-ansi-escape",
    "codex-core-plugin-common",
    "codex-terminal-detection",
    "codex-async-utils",
    "codex-utils-cached-str",
    "codex-utils-cache",
    "codex-attachment-store",
    "codex-build-info",
    "codex-environment-id",
    "codex-backend-openapi-models",
    "codex-utils-elapsed",
    "codex-utils-path",
    "codex-direct-tool-timing",
    "codex-utils-string",
    "codex-utils-json-equality",
    "codex-utils-head-tail-buffer",
    "codex-tool-call-id",
    "codex-app-server-protocol-noop-macros",
    "codex-network-policy-types",
    "codex-utils-stream-parser",
    "codex-collaboration-mode-templates",
    "codex-utils-process",
    "codex-utils-path-uri",
    "codex-extension-items",
]
EXPECTED = {
    *ROOTS,
    "codex-thread-context-ids",
    "codex-utils-model-facing-id",
    "codex-utils-critical-path",
    "codex-install-context",
    "codex-utils-home-dir",
    "codex-utils-absolute-path",
    "codex-utils-redacted-string",
    "codex-utils-template",
}


def portable_source(namespace, source, http_sources):
    """Keep target choices in Blood, not the OS of the last contributor."""
    def replace(pattern, replacement):
        nonlocal source
        source, count = re.subn(pattern, lambda _: replacement, source)
        if count != 1:
            raise ValueError(f"Unexpected target selection in {namespace}: {pattern}")

    if namespace == HTTP_DIR.name:
        # Cargo emits one multi-namespace translation. Publish its exact
        # units separately so consumers can inspect them without a megafile.
        suffix = "".join(
            "\n" + http_sources[HTTP_DIR / f"{key}.blood"]
            for key in sorted(HTTP_MODULES - {HTTP_PROBE})
        )
        if not source.endswith(suffix):
            raise ValueError("HTTP library differs from the component translation")
        return source[:-len(suffix)]
    if namespace == "codex_response_debug_context":
        # The standalone probe embeds headers. The CLI must use the same type
        # as its HTTP client, and only if the two implementations match exactly.
        headers = http_sources[HTTP_DIR / "request_ids.blood"]
        prefix = headers.replace("namespace codex_http_client.request_ids", f"namespace {namespace}", 1) + "\n"
        if not source.startswith(prefix):
            raise ValueError("Standalone and HTTP client header bindings differ")
        body = source[len(prefix):].replace("CodexHeaderMap", "codex_http_client.request_ids.CodexHeaderMap")
        return f"namespace {namespace}\n\n{body}"
    if namespace == "codex_process_hardening":
        replace(r"(?m)^    pre_main_hardening_(?:linux|macos|windows)\(\)$", """    match std.os.target() {
        .Linux => pre_main_hardening_linux(),
        .MacOs => pre_main_hardening_macos(),
        .Windows => pre_main_hardening_windows(),
        .Wasm => {},
    }""")
    elif namespace == "codex_install_context":
        replace(r"from_exe\((?:true|false), std\.sys\.Process\.self_path", "from_exe(std.os.macos(), std.sys.Process.self_path")
        replace(r"detect\((?:true|false), exe, manager\(\), home\)", "detect(std.os.macos(), exe, manager(), home)")
    elif namespace == "codex_build_info":
        replace(r'pub fn build_target\(\) -> str \{ "[^"]+" \}', """pub fn build_target() -> str {
    let arm = std.os.host_cpu() is .Aarch64
    match std.os.target() {
        .Linux => if arm { "aarch64-unknown-linux-gnu" } else { "x86_64-unknown-linux-gnu" },
        .MacOs => if arm { "aarch64-apple-darwin" } else { "x86_64-apple-darwin" },
        .Windows => if arm { "aarch64-pc-windows-msvc" } else { "x86_64-pc-windows-msvc" },
        .Wasm => "wasm32-unknown-unknown",
    }
}""")
    return source


def libraries(root, compiler):
    graph = json.loads(subprocess.check_output([compiler, "libraries", root, *ROOTS]))
    if len(graph) != len(EXPECTED) or {u["package"] for u in graph} != EXPECTED:
        raise ValueError("Unexpected production library graph")
    seen = set()
    for unit in graph:
        ns = unit["namespace"]
        deps = unit["dependencies"]
        if (
            not re.fullmatch("[a-z][a-z0-9_]*", ns)
            or ns != unit["package"].replace("-", "_")
            or ns in seen
            or not unit["source"].startswith(f"namespace {ns}\n")
            or not set(deps) <= seen
            or deps != sorted(set(deps))
        ):
            raise ValueError(f"Invalid library or dependency order for {ns}")
        seen.add(ns)
        if ns == HTTP_DIR.name:
            if deps:
                raise ValueError("Unexpected HTTP workspace dependencies")
            yield HTTP_DIR, unit["source"], HTTP_MANIFEST, deps
            continue
        manifest = f'Package {{\n    name: "{ns}"\n    version: "0.1.0"\n'
        if ns == "codex_utils_pty":
            manifest += f'    ffi: Ffi {{ symbols: {json.dumps(PTY_SYMBOLS)} }}\n'
        package_deps = deps
        if ns == "codex_client":
            if deps != ["codex_http_client"]:
                raise ValueError("Unexpected client dependencies")
            # protocol_retry.blood is an additional CLI adapter, outside
            # the transport binding's own Cargo graph.
            package_deps = ["codex_protocol", "codex_response_debug_context", "codex_async_utils", *deps]
        if package_deps or ns == "codex_tcp_tunnel":
            manifest += "    deps: [\n"
            for dep in package_deps:
                native = ", allow_ffi: true" if dep == "codex_utils_pty" else ""
                manifest += f'        Dep {{ name: "{dep}", caps: {caps_for(dep)}{native} }}\n'
            if ns == "codex_utils_image":
                manifest += '        Dep { name: "image", source: .Blood }\n'
            if ns in {"codex_websocket_client", "codex_tcp_tunnel", "codex_responses_api_proxy", "codex_api", "codex_otel"}:
                manifest += "".join(line for line in HTTP_MANIFEST.splitlines(keepends=True) if "Dep {" in line)
            manifest += "    ]\n"
        if ns in ("codex_utils_critical_path", "codex_diagnostics", "codex_turn_milestones"):
            manifest += "    test_caps: [.Scheduler]\n"
        if ns == "codex_lmstudio":
            manifest += "    test_caps: [.Env, .Fs, .Process, .Stdio]\n"
        if ns == "codex_keyring_store":
            manifest += "    test_caps: [.Env]\n"
        if ns == "codex_shell_command":
            manifest += "    test_caps: [.Env, .Fs]\n"
        if ns == "codex_worktree":
            manifest += "    test_caps: [.Stdio]\n"
        if ns == "codex_response_debug_context":
            if deps:
                raise ValueError("Unexpected response context dependencies")
            caps = caps_for("codex_http_client")
            manifest += '    deps: [\n        Dep { name: "codex_http_client", caps: ' + caps + ' }\n    ]\n'
        manifest += f"    caps: {caps_for(ns)}\n}}\n"
        yield Path("crates", ns), unit["source"], manifest, deps


def caps_for(namespace):
    if namespace in {"codex_code_mode", "codex_plugin_archive_verification"}:
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace in {"codex_config", "codex_exec_server_protocol"}:
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio]"
    if namespace == "codex_voice_host":
        return "[.Clock, .Env, .Fs, .Process, .Scheduler, .Stdio]"
    if namespace == "codex_utils_cli":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio]"
    if namespace in {"codex_prompts", "codex_otel", "codex_secrets", "codex_worktree", "codex_skills"}:
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_api":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_network_proxy":
        return "[.Clock, .Env, .Fs, .Net, .Random, .Stdio]"
    if namespace == "codex_shell_command":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_code_mode_protocol":
        return "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_guardian_context":
        return "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_state":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_git_utils":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_responses_api_proxy":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio]"
    if namespace in {"codex_tcp_tunnel", "codex_agent_identity", "codex_workload_identity"}:
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_execpolicy":
        return "[.Env, .Fs, .Stdio]"
    if namespace == "codex_v8_poc":
        return "[]"
    if namespace == "codex_aws_auth":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_utils_audio":
        return "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_history":
        return "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_file_system":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_features":
        return "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_model_provider_info":
        return "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
    if namespace == "codex_realtime_webrtc":
        return "[.Clock, .Env, .Fs, .Process, .Scheduler, .Stdio]"
    if namespace == "codex_plugin_host":
        return "[.Clock, .Env, .Fs, .Net, .Process, .Scheduler, .Stdio]"
    if namespace == "codex_utils_pty":
        return "[.Clock, .Env, .Fs, .Process, .Scheduler]"
    if namespace == "codex_file_search":
        return "[.Clock, .Fs, .Process, .Scheduler, .Stdio]"
    if namespace == "codex_file_watcher":
        return "[.Clock, .Fs, .Scheduler]"
    if namespace == "codex_windows_sandbox_test_support":
        return "[.Fs]"
    if namespace in {"codex_http_client", "codex_response_debug_context", "codex_client", "codex_websocket_client", "codex_protocol"}:
        return "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"
    return "[]"


def experimental_inventory(root, compiler):
    protocol = Path(root) / "app-server-protocol/src/protocol/v2"
    sources = sorted(p for p in protocol.glob("*.rs") if not p.name.endswith("tests.rs"))
    return subprocess.check_output([
        compiler, "experimental-inventory", "codex_infinity_blood.rpc",
        "codex_experimental_api_macros", *sources,
    ], text=True)


def library_files(namespace, source, http_sources):
    """Reassemble native multi-file packages without changing their code."""
    source = portable_source(namespace, source, http_sources)
    header = f"namespace {namespace}\n"
    marker = "// blood unit: "
    if not source.startswith(header + marker):
        return {"lib.blood": source}
    units = {}
    for part in source[len(header):].split(marker)[1:]:
        name, sep, body = part.partition("\n")
        if (
            not sep or not re.fullmatch(r"[a-z][a-z0-9_]*\.blood", name)
            or name == "package.blood" or name.endswith("tests.blood")
            or name in units or not body.strip() or not body.endswith("\n")
        ):
            raise ValueError(f"Invalid compiler unit for {namespace}: {name!r}")
        units[name] = header + body
    if "lib.blood" not in units:
        raise ValueError(f"Missing library entry for {namespace}")
    return units


def stage_libraries(root, compiler, stage):
    queued = []
    http_sources = dict(http_library(root, compiler))
    for directory, source, manifest, _ in libraries(root, compiler):
        files = library_files(directory.name, source, http_sources)
        files["package.blood"] = manifest
        dest = Path(stage) / directory
        dest.mkdir(parents=True)
        for name, data in files.items():
            (dest / name).write_text(data)
            queued.append((dest / name, directory / name))
    for destination, data in http_sources.items():
        source = Path(stage) / destination
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(data)
        queued.append((source, destination))
    return queued


HTTP_DIR = Path("crates/codex_http_client")
HTTP_PROBE = "bin_custom_ca_probe"
HTTP_MODULES = {
    HTTP_PROBE, "tunnel",
    "client_builder", "client_tls", "cookies", "custom_ca", "factory", "headers", "hosts", "http_errors", "native_roots",
    "network_policy", "provider_headers", "proxy", "redirect", "request_body",
    "request_draft", "request_ids", "response", "response_limit", "retry_after", "route_pool",
    "tls_fallback", "transport",
}


def http_library(root, compiler):
    units = json.loads(subprocess.check_output(
        [compiler, "http-library", root, HTTP_DIR.name]
    ))
    if units.keys() != HTTP_MODULES:
        raise SystemExit(f"Unexpected HTTP modules: {units.keys() ^ HTTP_MODULES}")
    for name, code in units.items():
        if not code.startswith(f"namespace {HTTP_DIR.name}.{name}\n"):
            raise SystemExit(f"Unexpected HTTP namespace for {name}")
        yield HTTP_DIR / f"{name}.blood", code


HTTP_MANIFEST = """Package {
    name: "codex_http_client"
    version: "0.1.0"
    deps: [
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "tls", source: .Blood, caps: [.Fs] }
        Dep { name: "tls.io", source: .Blood, caps: [.Fs, .Net] }
    ]
    caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler]
}
"""
