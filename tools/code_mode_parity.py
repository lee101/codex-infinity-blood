"""Compare codex-code-mode disabled provider, endpoint validation, process metrics, admission retries, catalog reuse, and execution/wait flows against Rust."""

import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import caps_for
from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact


def compile_code_mode_oracle(root, packages, src, oracle, extra):
    artifacts = subprocess.check_output(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--message-format=json",
            *itertools.chain.from_iterable(("-p", name) for name in packages),
        ],
        cwd=root,
    )
    libs = {}
    paths = set()
    for line in artifacts.splitlines():
        event = json.loads(line)
        if event["reason"] != "compiler-artifact":
            continue
        files = [Path(name) for name in event["filenames"]]
        paths.update(path.parent for path in files if path.suffix in {".rlib", ".rmeta", ".so"})
        if any(path.suffix == ".rlib" for path in files):
            name = event["target"]["name"]
            if name == "prost" and "default" not in event.get("features", []):
                continue
            libs[name] = [path for path in files if path.suffix in {".rlib", ".rmeta"}]

    cmd = ["rustc", "--edition=2024", src, "-o", oracle]
    for path in sorted(paths):
        cmd += ["-L", f"dependency={path}"]
    for package in (*packages, *extra):
        name = package.replace("-", "_")
        for file in libs[name]:
            cmd += ["--extern", f"{name}={file}"]
    subprocess.run(cmd, cwd=root, check=True)


def sample_tool(name, ns=None, desc="Desc", sig=None):
    t = {
        "name": f"{ns}__{name}" if ns else name,
        "tool_name": {"name": name, "namespace": ns} if ns else {"name": name},
        "description": desc,
        "kind": "function",
        "input_schema": {"type": "object"},
        "output_schema": None,
    }
    if sig is not None:
        t["signature"] = sig
    return t


def cases():
    # 1. DisabledCodeModeSessionProvider
    yield "disabled", {}

    # 2. Endpoint validation (rejected URLs)
    for ep in [
        "ftp://127.0.0.1:50051",
        "http://user:pass@127.0.0.1:50051",
        "http://127.0.0.1:50051/prefix",
        "http://127.0.0.1:50051?foo=bar",
        "http://127.0.0.1:50051#frag",
    ]:
        yield "validate_endpoint", ep

    # 3. Process metrics validation & status mapping
    for mc in [
        {"mode": "snapshot", "process_id": 4242, "start": 1700000000.5, "cpu": 12.25, "rss": 104857600},
        {"mode": "snapshot", "process_id": 1, "start": 0.001, "cpu": 0.0, "rss": 0},
        {"mode": "snapshot", "process_id": 0, "start": 1.0, "cpu": 0.0, "rss": 0},
        {"mode": "snapshot", "process_id": 1, "start": 0.0, "cpu": 0.0, "rss": 0},
        {"mode": "snapshot", "process_id": 1, "start": -1.0, "cpu": 0.0, "rss": 0},
        {"mode": "snapshot", "process_id": 1, "start": 1.0, "cpu": -0.5, "rss": 0},
        {"mode": "status", "status_code": 12},  # Unimplemented -> Unsupported
        {"mode": "status", "status_code": 14},  # Unavailable -> Err
        {"mode": "status", "status_code": 13},  # Internal -> Err
    ]:
        yield "process_metrics", mc

    # 4. OpenSession negotiation, retries, route limits, and validation
    for oc in [
        {"requested_mode": "client", "session_id": "sess-1", "host_truncation": None},
        {"requested_mode": "client", "session_id": "sess-1", "host_truncation": 1},
        {"requested_mode": "server", "session_id": "sess-1", "host_truncation": 2, "route": "route-abc"},
        {"requested_mode": "server", "session_id": "sess-1", "host_truncation": 1},
        {"requested_mode": "client", "session_id": "sess-1", "host_truncation": 2},  # rejected: host upgraded client -> server
        {"requested_mode": "client", "session_id": "sess-1", "host_truncation": 99},  # unknown enum
        {"requested_mode": "client", "session_id": "", "host_truncation": 1},  # empty session id
        {"requested_mode": "client", "session_id": "x" * 257, "host_truncation": 1},  # oversized session id
        {"requested_mode": "client", "session_id": "sess-1", "host_truncation": 1, "route": "r" * 257},  # oversized route -> InvalidArgument
        {"requested_mode": "server", "session_id": "sess-1", "host_truncation": 2, "fail_times": 2, "fail_code": 14},  # Unavailable retried -> succeeds on 3rd attempt
        {"requested_mode": "server", "session_id": "sess-1", "host_truncation": 2, "fail_times": 1, "fail_code": 8},  # ResourceExhausted retried -> succeeds on 2nd attempt
        {"requested_mode": "server", "session_id": "sess-1", "host_truncation": 2, "fail_times": 5, "fail_code": 14},  # exhausts 4 retries -> 5 attempts
        {"requested_mode": "server", "session_id": "sess-1", "host_truncation": 2, "fail_times": 1, "fail_code": 7},  # PermissionDenied not retried -> 1 attempt
    ]:
        yield "open_session", oc

    # 5. Full Execute + Catalog negotiation + Wait + Metadata flows
    for ef in [
        # Catalog revision reuse on second identical call + server output budget + buffered duration metadata
        {
            "output_truncation": "server",
            "supports_catalog_revision": True,
            "supports_tool_catalog_signature": True,
            "supports_namespace_instructions": True,
            "tools": [sample_tool("files", "work", "Read files", "work__files(args: {}): Promise<unknown>;")],
            "namespace_instructions": {"work": "Shared guidance."},
            "cell_id": "cell-1",
            "outcome_cell_id": "cell-1",
            "duration_ns": 1234567,
            "buffered_ns_header": "42",
            "image_detail": 4,
            "max_output_tokens": 500,
            "run_twice": True,
        },
        # Reused cell ID triggers session failure + transparent reconnect returning RUNTIME_REPLACED_ERROR on wait
        {
            "output_truncation": "server",
            "supports_catalog_revision": True,
            "supports_tool_catalog_signature": True,
            "supports_namespace_instructions": True,
            "tools": [sample_tool("files", "work", "Read files", "work__files(args: {}): Promise<unknown>;")],
            "namespace_instructions": {"work": "Shared guidance."},
            "cell_id": "cell-dup",
            "outcome_cell_id": "cell-dup",
            "duration_ns": 1000,
            "run_twice": True,
            "reuse_cell_id": True,
        },
        # Legacy host without supports_namespace_instructions: instructions inlined into tool description
        {
            "output_truncation": "client",
            "supports_catalog_revision": False,
            "supports_tool_catalog_signature": True,
            "supports_namespace_instructions": False,
            "tools": [sample_tool("files", "work", "Read files", "work__files(args: {}): Promise<unknown>;")],
            "namespace_instructions": {"work": "Shared guidance."},
            "cell_id": "cell-2",
            "outcome_cell_id": "cell-2",
            "duration_ns": 0,
            "buffered_ns_header": None,
            "max_output_tokens": 500,  # Client mode strips wait budget!
        },
        # Host without supports_tool_catalog_signature rejects structured tool signatures
        {
            "output_truncation": "client",
            "supports_catalog_revision": False,
            "supports_tool_catalog_signature": False,
            "supports_namespace_instructions": True,
            "tools": [sample_tool("files", "work", "Read files", "work__files(args: {}): Promise<unknown>;")],
            "namespace_instructions": {},
            "cell_id": "cell-3",
            "outcome_cell_id": "cell-3",
            "duration_ns": 0,
        },
        # Mismatched outcome cell_id rejected
        {
            "output_truncation": "server",
            "supports_catalog_revision": False,
            "supports_tool_catalog_signature": False,
            "supports_namespace_instructions": True,
            "tools": [sample_tool("plain")],
            "namespace_instructions": {},
            "cell_id": "cell-a",
            "outcome_cell_id": "cell-b",
            "duration_ns": 0,
        },
        # Invalid image detail (Unspecified = 0) rejected
        {
            "output_truncation": "server",
            "supports_catalog_revision": False,
            "supports_tool_catalog_signature": False,
            "supports_namespace_instructions": True,
            "tools": [sample_tool("plain")],
            "namespace_instructions": {},
            "cell_id": "cell-img",
            "outcome_cell_id": "cell-img",
            "duration_ns": 0,
            "image_detail": 0,
        },
        # MissingCell wait outcome + u64::MAX nanosecond precision
        {
            "output_truncation": "server",
            "supports_catalog_revision": False,
            "supports_tool_catalog_signature": False,
            "supports_namespace_instructions": True,
            "tools": [sample_tool("plain")],
            "namespace_instructions": {},
            "cell_id": "cell-max",
            "outcome_cell_id": "cell-max",
            "duration_ns": 18446744073709551615,
            "buffered_ns_header": "99",
            "wait_missing": True,
        },
    ]:
        yield "exec_flow", ef


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_code_mode").exists() and caps_for("codex_code_mode") != "[]":
        return build_consumer(
            stage,
            compiler,
            "code_mode_consumer.blood.in",
            "codex_code_mode",
            "codex_code_mode_protocol",
            "codex_protocol",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_cm_pav"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace("members: [", 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package {\n'
        '    name: "consumer"\n'
        '    entry: "consumer.main"\n'
        '    deps: [\n'
        '        Dep { name: "codex_code_mode", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '        Dep { name: "codex_code_mode_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '        Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    ]\n'
        '    caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio]\n'
        '}\n'
    )
    shutil.copyfile(
        Path(__file__).parent / "code_mode_consumer.blood.in",
        stage / "main.blood",
    )
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="code-mode-parity-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_code_mode_oracle(
            root,
            ["codex-code-mode", "codex-code-mode-protocol", "codex-protocol"],
            Path(__file__).resolve().with_name("code_mode_oracle.rs"),
            oracle,
            extra=("futures", "http-body", "http-body-util", "prost", "serde", "serde_json", "tokio", "tonic", "tower"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:8]:
                print(f"{row[:200]}\nRust:  {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"code_mode: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"code_mode: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
