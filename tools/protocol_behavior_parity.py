"""Run identical protocol operations against real Rust and Blood consumers."""

import itertools
import json
import random
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from package_consumer import build_consumer
from protocol_wire_parity import REJECTED, catalog, compact, equivalent
from rust_oracle import compile_oracle


def budget_cases():
    access = {"openai/resource_access": [{"id": "report"}], "trace": "x" * 180}
    examples = [
        [],
        [{"name": "a", "args": None}],
        [{"name": "a", "args": [1, "b"], "sources": ["d", "d", "b"], "metadata": access}],
        [{"name": "b", "args": {"long": "a" * 300}, "metadata": {"key": "b" * 140}}],
        [{"name": "a", "args": {"_codex_executed_tool_call_truncated": 1}}],
        [{"name": "\U0001f680" * 60, "args": "x" * 220, "metadata": access}],
        [{"name": str(i), "args": i, "sources": ["a"]} for i in range(4)],
        [{"name": "large", "args": [], "sources": [str(i) for i in range(33)]}],
    ]
    for i, calls in enumerate(examples):
        a = {"cell": "x", "complete": True, "calls": calls}
        b = {"cell": "x", "turn": "a", "complete": True, "calls": examples[(i + 1) % len(examples)]}
        for limit in [0, 1, 2048, *range(70, 680, 7)]:
            yield {"limit": limit, "rows": [a, b]}
    rng = random.Random(1337)
    for _ in range(450):
        rows = [
            {
                "cell": rng.choice([None, "x", "y", "\u03bb\""]),
                "complete": rng.choice([True, False]),
                "turn": rng.choice([None, "t"]),
                "calls": sum(rng.choices(examples, k=rng.randrange(1, 4)), []),
            }
            for _ in range(rng.randrange(1, 5))
        ]
        yield {"limit": rng.randrange(0, 2500), "rows": rows}


def mcp_cases():
    text = {"type": "text", "text": "note"}
    mirror = {"type": "text", "text": '{ "a": 1.0 }'}
    blocks = [
        text, mirror, {**mirror, "annotations": {}},
        {**text, "_meta": {"codex/encryptedContent": True}},
        {"type": "audio", "data": "DATA:audio/wav;base64,AA=="},
        {"type": "image", "data": "AA==", "mime_type": "image/jpeg", "_meta": {"codex/imageDetail": "low"}},
        {"type": "image", "data": "abc", "mimeType": None, "mime_type": "image/png"},
        {"type": "resource_link", "uri": "doc:/public", "name": "doc"},
        {"type": "resource", "resource": {"uri": "doc:/a", "text": "A"}},
        {"type": "future", "data": "x"}, {"type": "text", "text": 3}, 42, None,
    ]
    for block, structured, failed in itertools.product(
        blocks, [None, {}, {"a": 1}, {"z": ["x"], "a": True}, [1, 2], "text",
                 {"z": [{"b": 1e-5, "a": -0.0}], "a": [1.25, 1.0, 1e16]}], [False, True]
    ):
        for content in ([], [block], [mirror, block]):
            yield {
                "content": content, "structuredContent": structured, "isError": failed,
                "_meta": {"mcp/www_authenticate": "challenge", "other": True},
            }


def item_cases(seeds):
    yield from seeds["TurnItem"]
    for tool, status, base in itertools.product(
        seeds["CollabAgentTool"], seeds["CollabAgentToolCallStatus"], seeds["CollabAgentToolCallItem"]
    ):
        yield {**base, "type": "CollabAgentToolCall", "tool": tool, "status": status}
    for name in ["CommandExecution", "DynamicToolCall", "McpToolCall"]:
        for status, base in itertools.product(seeds[name + "Status"], seeds[name + "Item"]):
            yield {**base, "type": name, "status": status}
    inputs = [
        {"type": "image", "file_id": "a", "detail": "low"},
        {"type": "audio", "file_id": "b"},
        {"type": "image", "image_url": "data:", "detail": "high"},
        {"type": "audio", "audio_url": "data:"},
        {"type": "text", "text": "\u03bb end", "text_elements": [{"byte_range": {"start": 0, "end": 2}}]},
        {"type": "text", "text": "other", "text_elements": [{"byte_range": {"start": 2, "end": 4}}]},
    ]
    for n in range(1, len(inputs)+1):
        yield {"type": "UserMessage", "id": "user", "content": inputs[:n] + seeds["UserInput"]}


def hook_cases():
    for tag, body in itertools.product(
        ["hook_prompt", "legacy"],
        ["", "body", " \n", "&amp;", "a <b/> c", "<b/>text", "a<!-- note -->b", "&unknown;",
         "&#0;", "&#x1f680;", "<![CDATA[<a>]]>", "line\r\nend", "a&#32;", "a&#xD800;"],
    ):
        yield "parse_hook", f"<{tag} hook_run_id='a&amp;b'>{body}</{tag}>"
    for text in ["", "<", "<x/>", "<hook_prompt hook_run_id=''>x</hook_prompt>", "not xml",
                 "<x hook_run_id='a'>x</y>", "<x hook_run_id='1' hook_run_id='2'>x</x>"]:
        yield "parse_hook", text
    for run_id, text in itertools.product(["id", "", " ", 'a"\n<&'], ["", " ", "end", "a\"'&<>", "\u03a9"]):
        yield "hook", [{"hookRunId": run_id, "text": text}, {"hookRunId": "two", "text": "more"}]


def cases():
    seeds = {name: payload for name, (_, payload) in catalog().items()}
    for label in [
        "TurnAborted", "SessionBudgetExceeded", "Stream", "WebsocketMessageTooLarge",
        "ContentFilter", "ResponseIncomplete", "RateLimitExceeded", "ContextWindowExceeded",
        "ThreadNotFound", "AgentLimitReached", "SessionConfiguredNotFirstEvent", "Timeout",
        "RequestTimeout", "Spawn", "Interrupted", "WorkspaceAccessDenied",
        "AccessProgramNotEnabled", "StrongSessionRequired", "UnexpectedStatus", "InvalidRequest",
        "InvalidAudioInput", "ModelNotFound", "InvalidPrompt", "InferenceHookDenied",
        "ContentPolicyViolation", "ToolCollision", "InvalidImageRequest", "ServerOverloaded",
        "PolicyCapacityUnavailable", "FlexUnavailable", "CyberPolicy", "BioPolicy",
        "MisalignmentPolicyViolation", "QuotaExceeded", "APISpendLimitExceeded", "GatewaySpendLimitExceeded",
        "UsageNotIncluded", "InternalServerError", "RetryLimit", "InternalAgentDied",
        "Sandbox", "LinuxSandboxExecutableNotProvided", "UnsupportedOperation", "RefreshTokenFailed",
        "GatewayLoginRequired", "Fatal", "UsageAccountingFailed", "EnvVar",
    ]:
        yield "error", label
    for row in itertools.product(
        [*seeds["KnownPlan"], "unknown"], [None, "promo"], [None, " Codex ", "GPT-Reserve", " other "],
        [None, *seeds["RateLimitReachedType"]],
    ):
        yield "limit", row
    for item in item_cases(seeds):
        yield "turn_item", item
        for name, kind in [("ItemStartedEvent", "item_started"), ("ItemCompletedEvent", "item_completed")]:
            yield "legacy", {**seeds[name][0], "type": kind, "item": item}
    yield from hook_cases()
    for path in ["", "a", "/root", "a///b", "../x", "foo/.", "foo/D:relative", "a/b", "dir\\child", "icons/\u03bb"]:
        yield "relative", path
    for obj in budget_cases():
        yield "budget", obj
    for obj in mcp_cases():
        yield "mcp", obj
    for op, name in [
        ("preview", "UserMessageEvent"), ("review", "ReviewOutputEvent"),
        ("agent", "InterAgentCommunication"), ("response", "ResponseItem"),
        ("catalog", "ModelInfo"), ("guardian", "GuardianModelPolicy"),
    ]:
        for seed in seeds[name]:
            yield op, seed
    for call in ["function_call_output", "custom_tool_call_output"]:
        yield "response", {
            "type": call, "call_id": "id",
            "output": [{"type": "input_audio", "file_id": "file"}, {"type": "input_audio", "audio_url": "inline"}],
        }
    for role in ["assistant", "user", "developer", "other"]:
        yield "response", {"type": "message", "role": role, "encrypted_content": "opaque", "content": []}
    for text in ["", " \n", "  hello  ", "before ## My request for Codex: x", "## My request for Codex:\n"]:
        for extra in [{}, {"local_images": ["a"]}, {"audio": ["b"]}, {"file_ids": ["i"], "image_order": ["file"]}]:
            yield "preview", {"message": text, **extra}
    for raw in [*seeds["KnownPlan"], "sci", "Go", "unknown", " Free ", "finserv", "EnT26", ""]:
        yield "plan", raw
    for raw in ["", " ", " APP-Server ", "VSCode", "app_server", "codex", "ATLAS", "ChatGPT", "Other", "exec"]:
        yield "session", raw
    for ns, name in itertools.product(
        [None, "", "functions", "mcp__test", "mcp__node_repl__", "cua_repl", "permissions", "team"],
        ["spawn_agent", "send_message", "stop_agent", "wait_agent", "apply_patch", "shell", "execve",
         "mcp__node_repl__run", "node_repl__go", "mcp__other__go", "request_permissions", "other"],
    ):
        yield "scope", {"namespace": ns, "name": name}
    modes = [None, "disabled", "adaptive", "synchronous", "future"]
    for a, b, initial in itertools.product(modes, modes, [None, True, False]):
        yield "guardian", {"computer_use": a, "shell": b, "initial_cua_call": initial}
    for window, pct, cap in itertools.product([None, -1, 0, 99, 128000], [5, 90, 100], [None, 50, 50000]):
        yield "catalog", {**seeds["ModelInfo"][0], "context_window": window, "max_context_window": 65536,
                          "effective_context_window_percent": pct, "auto_compact_token_limit": cap}
    for n, cached, window in itertools.product([-9, 0, 1, 12001, 12345, 50000], [-1, 0, 10, 500], [0, 12000, 12001, 13000, 50000]):
        yield "usage", [{"input_tokens": n, "cached_input_tokens": cached, "output_tokens": n,
                         "reasoning_output_tokens": 7, "total_tokens": n}, window]
    for raw in ["", " ", "\u03bb" * 4000, "x" * 4001, "\U0001f680" * 4001]:
        yield "objective", raw
    for raw in ["", "test", "a_0", "A", "1", "\u03bf", "a" * 64, "a" * 65]:
        for app in [False, True]:
            yield "context", [raw, app]
    for commands in [[], [[]], [["z", "a"], ["a"], ["!"], ["\n"]], [["a"]]*101, [["\u03bb"*5000]]]:
        yield "prefixes", commands
    for mode, policy, exclude, include in itertools.product(
        ["core", "none", "all"], [True, False], ["", "p*", "*TH", "?SER"], ["", "p*", "HOME", "*"]
    ):
        yield "environment", [mode, policy, exclude, include]
    patterns = ["", "*", "**", "a?c", "a*b*c", "a*?bc", "*\u03bb*", "?*?", "a**b",
                "*KEY*", "\u03a3", "[a]", "a\\*", "?", "??", "***?a*a*b"]
    names = ["", "a", "a*b", "abc", "aaababc", "AbBc", "\u03bb", "a\U0001f680c", "key", "API_KEY", "\u03c3", "\u03c2", "\n"]
    for pair in itertools.product(patterns, names):
        yield "wildcard", pair
    rng = random.Random(31415)
    for _ in range(1200):
        yield "wildcard", ["".join(rng.choices("abAB**?", k=rng.randrange(12))),
                           "".join(rng.choices("abAB", k=rng.randrange(12)))]
    for size in [None, 1.2, -1, 1, 2**63, 2**64 - 1, "bad"]:
        for mime in [{}, {"mime_type": "test"}, {"mimeType": "test", "mime_type": "test"}]:
            yield "resource", {"uri": "doc:/a", "name": "r", "size": size, **mime}
    for name in ["input_schema", "inputSchema"]:
        for schema in [None, "bad", {"a": 1}, []]:
            yield "tool", {"name": "t", name: schema}
    for a, b in itertools.product(seeds["CollaborationMode"], seeds["CollaborationModeMask"]):
        yield "mask", [a, b]
    for a, b in itertools.product(seeds["WebSearchToolConfig"], repeat=2):
        yield "search", [a, b]


def differences(rust, blood):
    rows = list(dict.fromkeys(op + " " + compact(obj) for op, obj in cases()))
    payload = ("\n".join(rows) + "\n").encode()

    def run(path):
        lines = subprocess.check_output([path], input=payload, timeout=120).decode().split("\n")
        if len(lines) != len(rows) + 1 or lines[-1]:
            raise ValueError(f"{path} returned the wrong number of rows")
        return lines[:-1]

    failures = []
    counts = Counter()
    for row, want, got in zip(rows, run(rust), run(blood), strict=True):
        op = row.split(" ", 1)[0]
        if want != REJECTED:
            counts[op] += 1
        if REJECTED in (want, got):
            matched = want == got
        else:
            matched = equivalent(json.loads(want), json.loads(got))
        if not matched:
            failures.append((row, want, got))
    if missing := {row.split(" ", 1)[0] for row in rows} - counts.keys():
        raise ValueError(f"no valid inputs for {sorted(missing)}")
    return failures, len(rows), counts


def main(stage, root, compiler):
    rust = stage / "oracle"
    source = Path(__file__).resolve().with_name("protocol_behavior_oracle.rs")
    compile_oracle(root, ["codex-protocol"], source, rust, extra=("serde", "serde_json"))
    blood = build_consumer(stage / "consumer", compiler, "protocol_behavior_consumer.blood.in", "codex_protocol")
    failures, total, counts = differences(rust, blood)
    if failures:
        for row, want, got in failures[:8]:
            print(f"{row[:220]}\n  Rust: {want[:220]}\n  Blood: {got[:220]}", file=sys.stderr)
        raise ValueError(f"{len(failures)} of {total} protocol behavior cases differ")
    print(f"Matched {total} Rust behavior cases across {len(counts)} operations ({sum(counts.values())} accepted)")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="protocol-behavior-") as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
