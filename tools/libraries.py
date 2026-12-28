"""Materialize separate Blood packages from a single Cargo dependency graph."""

import json
import re
import subprocess
from pathlib import Path

ROOTS = [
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
    "codex-utils-model-facing-id",
    "codex-utils-critical-path",
    "codex-install-context",
    "codex-utils-home-dir",
    "codex-utils-absolute-path",
}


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
        manifest = f'Package {{\n    name: "{ns}"\n    version: "0.1.0"\n'
        if deps:
            manifest += "    deps: [\n"
            for dep in deps:
                manifest += f'        Dep {{ name: "{dep}", caps: [] }}\n'
            manifest += "    ]\n"
        if ns in ("codex_utils_critical_path", "codex_diagnostics"):
            manifest += "    test_caps: [.Scheduler]\n"
        manifest += "    caps: []\n}\n"
        yield Path("crates", ns), unit["source"], manifest, deps


def stage_libraries(root, compiler, stage):
    queued = []
    for directory, source, manifest, _ in libraries(root, compiler):
        dest = Path(stage) / directory
        dest.mkdir(parents=True)
        for name, data in [("lib.blood", source), ("package.blood", manifest)]:
            (dest / name).write_text(data)
            queued.append((dest / name, directory / name))
    return queued
