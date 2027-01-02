"""Compare codex-code-mode-protocol schema rendering, descriptions, pragmas, JSON wire, and proto3 codecs against Rust."""

import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import caps_for
from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact


def compile_oracle_with_prost(root, packages, src, oracle, extra):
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
            # Prefer normal-dep prost (with default features) over build-dep prost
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


def mcp_output_schema(structured):
    return {
        "type": "object",
        "properties": {
            "content": {"type": "array", "items": {"type": "object"}},
            "structuredContent": structured,
            "isError": {"type": "boolean"},
            "_meta": {"type": "object"},
        },
        "required": ["content"],
        "additionalProperties": False,
    }


def tool_def(name, desc="Tool desc", kind="function", ns=None, inp=None, out=None, sig=None):
    t = {
        "name": name,
        "tool_name": {"name": name.split("__")[-1] if ns else name, "namespace": ns} if ns else {"name": name},
        "description": desc,
        "kind": kind,
        "input_schema": inp,
        "output_schema": out,
    }
    if sig is not None:
        t["signature"] = sig
    return t


def cases():
    # 1. parse_exec_source (accepted + rejected)
    for src in [
        "text('hi')",
        "const x = 1;\ntext(x);",
        "// @exec: {\"yield_time_ms\": 10}\ntext('hi')",
        "   // @exec: {\"yield_time_ms\": 0, \"max_output_tokens\": 0}\nexit()",
        "// @exec: {\"yield_time_ms\": 9007199254740991, \"max_output_tokens\": 9007199254740991}\ntext(1)",
        "// @exec: {\"yield_time_ms\": null, \"max_output_tokens\": 500}\ntext(1)",
        "// @exec: {}\ntext('empty pragma ok')",
        "// not a pragma\ntext(1)",
        # Rejected cases
        "",
        "   \n\t  ",
        "// @exec: {\"yield_time_ms\": 10}",
        "// @exec: {\"yield_time_ms\": 10}\n   \n",
        "// @exec:   \ntext(1)",
        "// @exec: not json\ntext(1)",
        "// @exec: [1, 2]\ntext(1)",
        "// @exec: 42\ntext(1)",
        "// @exec: {\"unknown\": 1}\ntext(1)",
        "// @exec: {\"yield_time_ms\": -1}\ntext(1)",
        "// @exec: {\"yield_time_ms\": 1.5}\ntext(1)",
        "// @exec: {\"yield_time_ms\": \"10\"}\ntext(1)",
        "// @exec: {\"yield_time_ms\": 9007199254740992}\ntext(1)",
        "// @exec: {\"max_output_tokens\": 9007199254740992}\ntext(1)",
    ]:
        yield "parse_exec_source", src

    # 2. normalize_id + is_code_mode_nested_tool
    for name in [
        "exec",
        "wait",
        "exec_command",
        "mcp__ologs__get_profile",
        "hidden-dynamic-tool",
        "9lives",
        "",
        "$dollar_1",
        "a.b/c:d",
        "café",
    ]:
        yield "normalize_id", name

    # 3. render_json_schema_to_typescript
    for schema in [
        True,
        False,
        None,
        {"type": "string"},
        {"type": "number"},
        {"type": "integer"},
        {"type": "boolean"},
        {"type": "null"},
        {"type": ["string", "null"]},
        {"const": "exact"},
        {"const": {"b": 2, "a": 1}},
        {"enum": ["a", "b", 3, True, None]},
        {"type": "array", "items": {"type": "string"}},
        {"type": "array", "prefixItems": [{"type": "string"}, {"type": "number"}]},
        {"type": "array"},
        {"type": "object"},
        {"type": "object", "properties": {}, "additionalProperties": False},
        {"type": "object", "properties": {"a": {"type": "string"}, "b-c": {"type": "number"}}, "required": ["a"]},
        {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "Line 1\n  \n  Line 2"},
                "zip": {"type": "integer"},
            },
            "required": ["city"],
            "additionalProperties": {"type": "boolean"},
        },
        {
            "$ref": "#/$defs/Label",
            "enum": ["A"],
            "$defs": {"Label": {"type": "string"}},
        },
        {
            "$ref": "#/$defs/Foo%20Bar",
            "$defs": {"Foo Bar": {"type": "string"}},
        },
        {
            "type": "object",
            "properties": {"clauses": {"type": "array", "items": {"$ref": "#/$defs/Boolean~1Clause~0v1"}}},
            "$defs": {
                "Boolean/Clause~v1": {"type": "object", "properties": {"query": {"$ref": "#/$defs/Query"}}},
                "Query": {
                    "oneOf": [
                        {"type": "string"},
                        {"type": "object", "properties": {"clauses": {"type": "array", "items": {"$ref": "#/$defs/Boolean~1Clause~0v1"}}}},
                    ]
                },
            },
        },
        {
            "allOf": [
                {"$ref": "#/$defs/Choice"},
                {"type": "object", "properties": {"value": {"type": "string"}}},
            ],
            "$defs": {"Choice": {"oneOf": [{"type": "string"}, {"type": "number"}]}},
        },
        {
            "$defs": {"Choice": {"type": "string"}},
            "type": "object",
            "properties": {
                "nested": {
                    "$id": "urn:nested",
                    "$defs": {"Choice": {"type": "number"}},
                    "type": "object",
                    "properties": {"value": {"$ref": "#/$defs/Choice"}},
                }
            },
        },
        {"$ref": "#/$defs/Missing"},
    ]:
        yield "render_schema", schema

    # 4. render_code_mode_signature + augment_tool_definition + enabled_tool_metadata (Legacy & IntersectSiblings)
    for tc in [
        {
            "tool": tool_def("plain_fn", "Desc", "function", inp={"type": "object", "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 100}}, "required": ["n"]}),
            "composition": "legacy",
        },
        {
            "tool": tool_def("free_tool", "Freeform desc", "freeform"),
            "composition": "legacy",
        },
        {
            "tool": tool_def("exec", "Top-level exec", "freeform"),
            "composition": "legacy",
        },
        {
            "tool": tool_def(
                "mcp__s__search",
                "Search",
                "function",
                ns="mcp__s__",
                inp={"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"], "additionalProperties": False},
                out=mcp_output_schema({"type": "object", "properties": {"hits": {"type": "integer"}}, "required": ["hits"]}),
                sig="mcp__s__search(args: { q: string; }): Promise<CallToolResult<{ hits: number; }>>;",
            ),
            "composition": "legacy",
        },
        {
            "tool": tool_def(
                "intersect_tool",
                "Intersect test",
                "function",
                inp={
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {"type": "string"},
                        "emails": {"type": "array", "items": {"type": "string"}},
                    },
                    "anyOf": [
                        {"properties": {"emails": {"type": "array"}}, "required": ["emails"]},
                        {"properties": {"phone": {"type": "string"}}, "required": ["phone"]},
                    ],
                },
            ),
            "composition": "intersect_siblings",
        },
        {
            "tool": tool_def(
                "nullable_obj",
                "Nullable",
                "function",
                inp={
                    "properties": {"name": {"type": "string"}},
                    "anyOf": [{"type": "null"}, {"type": "object"}],
                },
            ),
            "composition": "intersect_siblings",
        },
        {
            "tool": tool_def(
                "closed_empty",
                "Closed",
                "function",
                inp={
                    "type": "object",
                    "additionalProperties": False,
                    "anyOf": [{"type": "string"}, {"type": "object"}],
                },
            ),
            "composition": "intersect_siblings",
        },
        {
            "tool": tool_def(
                "budget_capped",
                "Capped",
                "function",
                inp={"type": "object", "properties": {"long_property": {"type": "string"}}},
            ),
            "composition": "legacy",
            "input_schema_max_bytes": 10,
        },
    ]:
        yield "render_signature", tc

    # 5. render_sample, split_decl, wait_desc
    yield "render_sample", {
        "description": "Fetch item",
        "tool_name": "fetch-item",
        "input_name": "args",
        "input_type": "{ id: string; }",
        "output_type": "string",
    }
    yield "split_decl", {
        "description": "Do stuff\n\nexec tool declaration:\n```ts\ndeclare const tools: { foo(args: string): Promise<string>; };\n```",
        "signature": None,
        "instructions": "Namespace note.",
    }
    yield "split_decl", {
        "description": "Do stuff\n\nexec tool declaration:\n```ts\ndeclare const tools: { foo(args: string): Promise<string>; };\n```",
        "signature": "foo(args: string): Promise<string>;",
        "instructions": "Namespace note.",
    }
    yield "wait_desc", {}

    # 6. build_exec_tool_description_and_definitions matrix
    sample_tools = [
        tool_def("mcp__sample__alpha-tool", "First tool", "function", ns="mcp__sample__", inp={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}),
        tool_def("plain", "Plain tool", "freeform"),
        tool_def("mcp__sample__beta", "Second tool", "function", ns="mcp__sample__"),
    ]
    sample_ns = {"mcp__sample__": {"name": "mcp__sample", "description": "  Shared namespace guidance.  "}}
    for cfg in [
        {
            "enabled_tools": sample_tools,
            "namespace_descriptions": sample_ns,
            "default_exec_yield_time_ms": 10000,
            "code_mode_only": True,
            "image_detail_visibility": "visible",
            "deferred_tool_discovery": "catalog",
            "incremental_exec_enabled": True,
            "catalog_format": "legacy",
            "composition": "legacy",
        },
        {
            "enabled_tools": sample_tools,
            "namespace_descriptions": sample_ns,
            "default_exec_yield_time_ms": 5000,
            "code_mode_only": False,
            "image_detail_visibility": "hidden",
            "deferred_tool_discovery": "ranked_search",
            "incremental_exec_enabled": True,
            "catalog_format": "structured",
            "composition": "intersect_siblings",
        },
        {
            "enabled_tools": [],
            "namespace_descriptions": {},
            "default_exec_yield_time_ms": 4567,
            "code_mode_only": True,
            "image_detail_visibility": "visible",
            "deferred_tool_discovery": "catalog",
            "incremental_exec_enabled": True,
            "catalog_format": "structured",
            "composition": "legacy",
            "messages": {
                "exec": {"description": "Custom {{ default_exec_yield_time_ms }} ms.\n{{ image_helper }}\n{{ unknown }}"},
                "deferred_nested_tools_guidance": "Custom guidance.",
                "mcp_typescript_preamble": "type Custom = string;",
            },
        },
        {
            "enabled_tools": [],
            "namespace_descriptions": {},
            "default_exec_yield_time_ms": 10000,
            "code_mode_only": False,
            "image_detail_visibility": "hidden",
            "deferred_tool_discovery": "ranked_search",
            "incremental_exec_enabled": False,
            "catalog_format": "legacy",
            "composition": "legacy",
            "messages": {
                "exec": {"description": ""},
                "deferred_nested_tools_guidance": "",
                "mcp_typescript_preamble": "",
            },
        },
    ]:
        yield "build_exec_desc", cfg

    # 7. JSON wire roundtrips (accepted + rejected)
    for item in [
        {"type": "input_text", "text": "hello"},
        {"type": "input_image", "image_url": "data:image/png;base64,AA=="},
        {"type": "input_image", "image_url": "data:image/png;base64,AA==", "detail": "original"},
        {"type": "input_audio", "audio_url": "data:audio/wav;base64,BB=="},
        {"type": "unknown_type", "text": "bad"},
    ]:
        yield "rt_content_item", item

    yield "rt_execute_req", {
        "tool_call_id": "tc-1",
        "enabled_tools": [tool_def("a", "desc")],
        "namespace_instructions": {"ns": "rules"},
        "source": "text(1)",
        "yield_time_ms": 1000,
        "max_output_tokens": 500,
    }
    yield "rt_execute_req", {
        "tool_call_id": "tc-2",
        "enabled_tools": [],
        "source": "exit()",
        "yield_time_ms": None,
        "max_output_tokens": None,
    }
    yield "rt_wait_req", {"cell_id": "c1", "yield_time_ms": 5000}
    yield "rt_wait_req", {"cell_id": "c2", "yield_time_ms": 5000, "max_output_tokens": 250}
    yield "rt_terminate_req", {"cell_id": "c1"}
    yield "rt_terminate_req", {"cell_id": "c2", "max_output_tokens": 100}

    for resp in [
        {"Yielded": {"cell_id": "y1", "content_items": [{"type": "input_text", "text": "hi"}]}},
        {"Terminated": {"cell_id": "t1", "content_items": [], "code_mode_host_duration": {"secs": 0, "nanos": 0}}},
        {"Result": {"cell_id": "r1", "content_items": [], "error_text": None}},
        {"Result": {"cell_id": "r2", "content_items": [{"type": "input_text", "text": "err"}], "error_text": "failed", "result_buffered_for": {"secs": 2, "nanos": 500}, "code_mode_host_duration": {"secs": 1, "nanos": 123456789}}},
        {"Bogus": {}},
    ]:
        yield "rt_response", resp

    yield "rt_wait_outcome", {"LiveCell": {"Result": {"cell_id": "r1", "content_items": [], "error_text": None, "result_buffered_for": {"secs": 0, "nanos": 99}, "code_mode_host_duration": {"secs": 1, "nanos": 0}}}}
    yield "rt_wait_outcome", {"MissingCell": {"Result": {"cell_id": "m1", "content_items": [], "error_text": "missing"}}}
    yield "rt_exec_pending", {"Pending": {"cell_id": "p1", "content_items": [], "pending_tool_call_ids": ["call-1"]}}
    yield "rt_exec_pending", {"Completed": {"Terminated": {"cell_id": "t1", "content_items": []}}}
    yield "rt_wait_pending", {"LiveCell": {"Pending": {"cell_id": "p2", "content_items": [], "pending_tool_call_ids": []}}}
    yield "rt_nested_call", {
        "cell_id": "c1",
        "runtime_tool_call_id": "rtc-1",
        "tool_name": {"name": "search", "namespace": "mcp__a__"},
        "tool_kind": "function",
        "input": {"q": "rust"},
    }

    # 8. Proto3 wire byte-for-byte parity
    for msg in [
        {"kind": "metrics", "process_id": 4242, "start": 1700000000.5, "cpu": 12.25, "rss": 104857600},
        {"kind": "metrics", "process_id": 0, "start": 0.0, "cpu": 0.0, "rss": 0},
        {"kind": "open_session", "has_limits": True, "max_yield": 0, "max_heap": 67108864, "truncation": 2, "max_pending": 4096, "hb": 30},
        {"kind": "open_session", "has_limits": False, "truncation": None, "max_pending": 0, "hb": 0},
        {"kind": "session_opened", "sid": "sess-1", "truncation": 1, "cat_rev": True, "sig": True, "ns_inst": False},
        {"kind": "wait_response", "cell_id": "cell-9", "text": "done", "image_url": "data:image/png;base64,AA", "detail": 4, "dur_ns": 987654321, "error_text": ""},
        {"kind": "wait_response", "cell_id": "cell-0", "text": "", "image_url": "data:image/png;base64,BB", "detail": None, "dur_ns": 0, "error_text": None},
        {"kind": "execute_req", "sid": "s1", "eid": "e1", "tcid": "tc1", "src": "text('ok')", "tname": "alpha", "tns": "mcp__a__", "tdesc": "desc", "tkind": 1, "in_json": "{}", "tsig": "alpha(): Promise<unknown>;", "yield_ms": 0, "max_tok": 10000, "cat_rev": 7, "ns": {"mcp__a__": "rules"}},
        {"kind": "yield_obs", "sid": "s1", "eid": "e1", "wid": None},
        {"kind": "yield_obs", "sid": "s1", "eid": None, "wid": "w1"},
    ]:
        yield "grpc_encode", msg


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_code_mode_protocol").exists() and caps_for("codex_code_mode_protocol") != "[]":
        return build_consumer(
            stage,
            compiler,
            "code_mode_protocol_consumer.blood.in",
            "codex_code_mode_protocol",
            "codex_protocol",
        )
    # Fallback when running from a staging workspace before coordinator wiring
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_shell_cmp"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace('members: [', 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_code_mode_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '] }\n'
    )
    shutil.copyfile(Path(__file__).parent / "code_mode_protocol_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="code-mode-protocol-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle_with_prost(
            root,
            ["codex-code-mode-protocol", "codex-protocol"],
            Path(__file__).resolve().with_name("code_mode_protocol_oracle.rs"),
            oracle,
            extra=("serde", "serde_json", "prost"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:6]:
                print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"code_mode_protocol: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"code_mode_protocol: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
