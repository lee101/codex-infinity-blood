"""Run identical protocol operations against real Rust and Blood consumers."""

import itertools
import json
import os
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


def permission_cases():
    def rule(name, mode, sub=None, skip=False):
        if name == "glob":
            path = dict(type="glob_pattern", pattern=sub)
        elif name == "path":
            path = dict(type="path", path=sub)
        else:
            path = dict(type="special", value={"kind": name})
            if sub is not None:
                path["value"]["subpath"] = sub
        return dict(path=path, access=mode, **({"missing_path_behavior": "skip"} if skip else {}))

    root = rule("root", "read")
    write = rule("project_roots", "write")
    patterns = [
        "secret", "*/secret", "**/secret", "s?cret", "*/**/[a-z]*", "[!0-9]*",
        "*.log", "**/*.log", "{secret,*.log}", "{secret,{alpha,beta}}", "{,secret,}",
        "**/x/**", "[abc", "[z-a]", "{unclosed", "unopened}", "bad\\", "x/*.txt",
        "codex-project-roots://**/secret", "codex-project-roots://../outside",
        "~/**/secret", "~/report", "~\\report", "*.LOG", "log[0-9].txt",
    ]
    for win in [False, True]:
        base = "file:///C:" if win else "file://"
        cwd = base + "/work"
        targets = [base + s for s in (
            "/", "/.git", "/work", "/workshop", "/work/secret", "/work/x",
            "/work/.git/config", "/work/.aws/auth", "/work/x/secret", "/work/x/one.log",
            "/work/x/c.txt", "/work/demo.LOG", "/work/log3.txt", "/other/secret",
            "/tmp/file", "/home/report", "/cache", "/outside",
        )]
        targets.append("file:///else" if win else "file:///D:/else")
        literal = "C:\\work\\secret" if win else "/work/secret"
        paths = ["project_roots", "tmpdir", "slash_tmp", "minimal", "root"]
        variants = [rule(name, access) for name in paths for access in ("read", "write", "deny")]
        variants += [rule("path", mode, literal) for mode in ("read", "write", "deny")]
        project = [rule("project_roots", mode, path, skip) for mode, path, skip in itertools.product(
            ["read", "write", "deny"], ["secret", "x", ".git", ".aws", "../outside", "~/secret"], [True, False]
        )]
        globs = [rule("glob", "deny", pattern) for pattern in patterns]
        special = [rule("path", "write", p) for p in ["/", "/tmp", "C:\\", "C:\\work"]]
        cases = [[], [root], [root, write], [write, root, rule("root", "deny")]]
        cases += [[root, write, item] for item in variants + globs + project + special]
        rng = random.Random(94)
        pool = variants + globs + project + special
        for _ in range(135):
            cases.append(rng.sample(pool, rng.randrange(1, 7)))
        for i, entries in enumerate(cases):
            policy = {"kind": "restricted", "entries": entries, "glob_scan_max_depth": 3}
            case = dict(cwd=cwd, roots=[cwd, base + "/other"], home=base + "/home",
                        temp=[base + "/cache"], policy=policy, targets=targets)
            yield case
            if i % 4 == 0:
                yield dict(case, roots=[], temp=None, home=None)
        for kind in ("unrestricted", "external-sandbox"):
            yield dict(case, policy={"kind": kind})
    for path in [
        "C:\\", r"C:\x\**\*.log", r"\\server\share\folder\?", "*/log", "/foo/[a]", "x",
        "C:/x/*", "/x", r"\*", "", "sub/a/**", r"C:\log\*\**\a", r"\\server\share\*.txt",
    ]:
        for depth in [None, 0, 1, 8]:
            yield [path, depth]


def host_cases(base):
    def path(value, access="read", skip=False):
        return {"path": {"type": "path", "path": str(value)}, "access": access,
                **({"missing_path_behavior": "skip"} if skip else {})}

    def special(kind, access, **fields):
        return dict(path=dict(type="special", value={"kind": kind, **fields}), access=access)

    def policy(*rules):
        return dict(kind="restricted", entries=list(rules))

    def glob(pattern):
        return dict(path=dict(type="glob_pattern", pattern=pattern), access="deny")

    work = base / "work"
    private = base / "private"
    other = base / "other"
    for d in [work / "src", work / ".git", private / "keys", other / "src",
              base / "scratch", base / "home", base / "repo", base / "links"]:
        d.mkdir(parents=True)
    (work / "src/file").write_text("ok")
    (work / ".agents").symlink_to("../private/keys")
    (work / "alias").symlink_to("src")
    (private / "nested").symlink_to("../work/src")
    (other / ".git").write_text("gitdir: ../private/keys\n")
    (base / "repo/.codex").symlink_to("missing/path")
    (base / "links/loop1").symlink_to("loop2")
    (base / "links/loop2").symlink_to("loop1")
    (base / "links/first").symlink_to("second/../third")
    (base / "links/second").symlink_to("../work/src")
    (base / "links/third").symlink_to("../private")
    root = special("root", "read")
    project = special("project_roots", "write")
    env = special("tmpdir", "write")
    tmp = special("slash_tmp", "write")
    left = policy(root, path(work, "write"), path(work / "src/file", "deny"))
    presets = [
        policy(), policy(root), policy(root, project), left, policy(path(work)), policy(path(work, "write")),
        policy(root, path(base, "write")), policy(root, path(work, "write"), env, tmp),
        policy(root, path(work, "write"), path(work / ".git", skip=True)),
        policy(root, path(work, "write"), path(work / "src"), path(work / "src/file", "write")),
        policy(root, path(other, "write"), path(private, "write")),
        policy(root, path(work, "write"), path(private, "write")),
        policy(root, path(work / ".agents"), path(private, "write")),
        policy(root, path(work / "alias", "write"), path(work / "src/file", "deny")),
        policy(root, path(work / "nonexistent", "write")),
        policy(path(work, "deny"), path(work / "src", "write")),
        policy(root, path(private, "write"), special("inherited_metadata", "deny", source=str(work / ".agents"))),
        policy(root, path(private, "write"), special("inherited_metadata", "deny", source=str(other / ".git"))),
        policy(root, path(base / "repo", "write")), policy(root, env), policy(root, tmp), policy(root, env, tmp),
        policy(root, project, glob("**/keys"), glob("secret"), glob("**/keys")),
        policy(root, glob("~/**"), path(private, "deny")), policy(root, glob("[b-a]")),
        policy(special("minimal", "read"), path(work, "write")),
        policy(special("root", "deny"), path(work, "read")),
        {"kind": "unrestricted"}, {"kind": "external-sandbox"},
    ]
    names = [work, work / ".git/config", work / ".agents", work / "src", work / "src/file",
             work / "secret", other, private, private / "keys", base / "scratch", "src/file", ".codex"]
    for i, fs in enumerate(presets):
        for second in [left, presets[(i + 3) % len(presets)]]:
            yield "host_permissions", dict(cwd=str(work), paths=list(map(str, names)), policy=fs, other=second,
                                           network="enabled" if i % 2 else "restricted")
    for name in [
        "work", "work/alias", "work/alias/file", "work/.agents", "work/.agents/child",
        "missing/a", "work/../missing", "missing/../dir", "repo/.codex",
        "links/first", "links/first/child", "links/loop1", "links/loop2/key",
        "work/src/file/child", "work/src/file/.", "work/src/file/", "private/nested/..",
    ]:
        yield "denied_path", str(base) + "/" + name


def compare_host(rust, blood):
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        rows = list(dict.fromkeys(op + " " + compact(obj) for op, obj in host_cases(base)))
        env = dict(os.environ, HOME=str(base / "home"), TMPDIR=str(base / "scratch"))
        return compare_batch(rust, blood, rows, env)


def shell_output_cases():
    yield b""
    yield b"\x93\x94 test \x96 dash"
    yield b"\x8f\x90\x88 test"
    yield b"Output: caf\xe9"
    yield b"\xff\xfe\xfd"
    yield b"\xef\xbb\xbfok"
    yield b"\xef\xbb\xbf\xff"
    yield b"\x1b[35m\x93test\x94\x1b[0m"
    yield b"\x81\x30\x81\x30\x90\x30\x81\x30"
    samples = [
        ("\u043f\u0440\u0438\u043c\u0435\u0440 \u043a\u043e\u043c\u0430\u043d\u0434\u044b, \u041c\u043e\u0441\u043a\u0432\u0430", "cp1251 cp866 iso8859_5 koi8_u"),
        ("Espa\u00f1ol 1\u00aa caf\u00e9 \u00a9 2026", "latin1 cp1252 cp1254 cp1258"),
        ("Wiadomo\u015b\u0107 z Polski", "cp1250 iso8859_2"),
        ("Yeni ba\u011flant\u0131 a\u00e7\u0131ld\u0131.", "cp1254"),
        ("\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac \u03b4\u03bf\u03ba\u03b9\u03bc\u03ae", "cp1253 iso8859_7"),
        ("Lietuvi\u0173 kalba", "cp1257 iso8859_13"),
        ("\u0627\u0644\u0633\u0644\u0627\u0645 \u0639\u0644\u064a\u0643\u0645", "cp1256 iso8859_6"),
        ("\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd!", "cp1255 iso8859_8"),
        ("\u0e20\u0e32\u0e29\u0e32\u0e44\u0e17\u0e22 \u0e2a\u0e27\u0e31\u0e2a\u0e14\u0e35", "cp874"),
        ("\u65e5\u672c\u8a9e\u306e\u51fa\u529b\uff1a\u3053\u3093\u306b\u3061\u306f\u4e16\u754c", "shift_jis euc_jp"),
        ("\u4e2d\u6587\u8f93\u51fa\uff0c\u6b22\u8fce\u60a8\u3002", "gbk gb18030"),
        ("\u7e41\u9ad4\u4e2d\u6587\uff0c\u6b61\u8fce\uff01", "big5"),
        ("\ud55c\uad6d\uc5b4 \uc548\ub155\ud558\uc138\uc694", "euc_kr"),
    ]
    for text, codecs in samples:
        for codec in ("utf-8 utf-16-le utf-16-be " + codecs).split():
            prefix = {"utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}.get(codec, b"")
            raw = prefix + text.encode(codec)
            yield raw
            yield raw[:-1]
            yield b"[cmd] " + raw + b"\n"
    for pair in range(65536):
        yield pair.to_bytes(2, "big")
    for byte in range(128, 256):
        for sample in [bytes([byte]), bytes([byte, byte]), b"a" + bytes([byte]) + b"b"]:
            yield sample
    rng = random.Random(891)
    for _ in range(4800):
        size = rng.choice([2, 3, 5, 8, 15, 20, 40, 64])
        yield rng.randbytes(size)


def cases():
    for obj in permission_cases():
        yield ("permissions" if isinstance(obj, dict) else "windows_scan"), obj
    for raw in shell_output_cases():
        yield "shell_output", list(raw)
    seeds = {name: payload for name, (_, payload) in catalog().items()}
    for name, op in [
        ("ResponseInputItem", "project_response"), ("SessionSource", "source_name"),
        ("ModelInfo", "preset"), ("FinalOutput", "final_output"),
    ]:
        for obj in seeds[name]:
            yield op, obj
    for mode, limit, multiplier in itertools.product(
        ["bytes", "tokens"], [-(2**63), -1, 0, 1, 2, 9, 101, 4097, 2**53 + 1, 2**63 - 1],
        [-2.0, 0.0, 0.1, 0.5, 1.0, 2.5, 1e20],
    ):
        yield "truncation", [{"mode": mode, "limit": limit}, multiplier]
    for visibility in ["list", "hide", "none"]:
        for upgrade in [None, {"model": "replacement", "migration_markdown": "markdown"}]:
            yield "preset", {**seeds["ModelInfo"][0], "visibility": visibility, "upgrade": upgrade}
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


def format_environments():
    # The Rust formatter caches sys_locale's first choice for the entire process.
    locales = """
        C C.UTF-8 en en_US.UTF-8 de_AT fr_FR de_DE de_CH:fr_CA en-IN es es-AR
        fr-CA fr-CH fr-FR@euro it-CH ar ar_EG.UTF-8 ar-MA ar-LB-u-nu-latn
        es-419 es-US pt-PT pt-BR ta-SG it es-MX hi-IN hi-u-nu-deva ko-KR
        ar-SA-u-nu-latn ar-EG-u-nu-beng af az-Cyrl nl sv fi eu ee be mr ks sd fa
        zh-Hant-u-nu-hanidec fa-u-nu-latn te-u-nu-telu ur-IN nb nn-NO ja-JP
        ar-u-nu-arab ff-Adlm-GN hu-HU my nqo ne no pt-CV ps ru-Cyrl-UA pl-PL
        ur-IN-u-nu-latn sr-Latn sv-SE th-u-nu-thai sl ar-DZ-u-nu-arab he-IL
        km-u-nu-khmr zh-Hans-CN fil-PH tr-TR es-BO en-FR en-CH ks-u-nu-latn
        ps-u-nu-latn zh-Hans-CN-u-nu-hanidec xx-ZZ fr-u-nu-xxxx uk-UA bn-BD
    """.split()
    locales.extend("en-u-nu-" + name for name in (
        "adlm arab arabext beng cakm deva gujr guru hanidec hmnp java khmr knda laoo "
        "latn mlym mong mtei mymr nkoo olck orya tamldec telu thai tibt vaii"
    ).split())
    for i, locale in enumerate(locales):
        key = "LANGUAGE" if ":" in locale else ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")[i % 4]
        env = dict(os.environ, LANGUAGE="", LC_ALL="", LC_MESSAGES="", LANG="en-US")
        env[key] = locale
        yield f"{key}={locale}", env


def compare_batch(rust, blood, rows, env=None, label=""):
    payload = ("\n".join(rows) + "\n").encode()

    def run(path):
        lines = subprocess.check_output([path], input=payload, env=env, timeout=120).decode().split("\n")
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
            failures.append((row + label, want, got))
    if missing := {row.split(" ", 1)[0] for row in rows} - counts.keys():
        raise ValueError(f"no valid inputs for {sorted(missing)}")
    return failures, len(rows), counts


def differences(rust, blood):
    rows = list(dict.fromkeys(op + " " + compact(obj) for op, obj in cases()))
    failures, total, counts = compare_batch(rust, blood, rows)
    numbers = [
        f"format {n}" for n in [
            -(2**63), -12345678901, -9999, -1, 0, 1, 999, 1000, 10000, 100000,
            12345678, 1234567890, 2**63 - 1,
        ]
    ]
    for cached, reasoning in [(0, 0), (5000, 239), (1, -7)]:
        numbers.append("final_output " + compact({"token_usage": {
            "input_tokens": 1234567, "cached_input_tokens": cached, "output_tokens": 567890,
            "reasoning_output_tokens": reasoning, "total_tokens": 1802457,
        }}))
    for label, env in format_environments():
        failed, size, accepted = compare_batch(rust, blood, numbers, env, " " + label)
        failures.extend(failed)
        total += size
        counts.update(accepted)
    failed, size, accepted = compare_host(rust, blood)
    failures.extend(failed)
    counts.update(accepted)
    return failures, total + size, counts


def main(stage, root, compiler):
    rust = stage / "oracle"
    source = Path(__file__).resolve().with_name("protocol_behavior_oracle.rs")
    compile_oracle(root, ["codex-protocol"], source, rust, extra=("serde", "serde_json", "codex-utils-path-uri"))
    blood = build_consumer(stage / "consumer", compiler, "protocol_behavior_consumer.blood.in", "codex_protocol", "codex_utils_path_uri")
    failures, total, counts = differences(rust, blood)
    if failures:
        for row, want, got in failures[:8]:
            print(f"{row[:220]}\n  Rust: {want[:220]}\n  Blood: {got[:220]}", file=sys.stderr)
        raise ValueError(f"{len(failures)} of {total} protocol behavior cases differ")
    print(f"Matched {total} Rust behavior cases across {len(counts)} operations ({sum(counts.values())} accepted)")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="protocol-behavior-") as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
