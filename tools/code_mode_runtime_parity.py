"""Compare codex-code-mode-runtime (InProcessCodeModeSession, JS runtime, output helpers,
MCP fallback stripping, catalog revisions, tool preloads, yield/wait/shutdown,
bounded server output truncation, media quotas, V8 init, and UI sandbox) against Rust."""

import base64
import itertools
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact


STAGE_CRATES = Path("/nvme0n1-disk/tmp/stage_cloud_cmr/crates")
REPO_CRATES = Path(__file__).resolve().parent.parent / "crates"


def make_wav_data_url(sample_rate: int, num_samples: int) -> str:
    data_len = num_samples * 2
    riff_len = 36 + data_len
    hdr = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_len,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        data_len,
    )
    pcm = b"\x00" * data_len
    return "data:audio/wav;base64," + base64.b64encode(hdr + pcm).decode("ascii")


def compile_cmr_oracle(root: str, src: Path, oracle: Path) -> None:
    packages = ["codex-code-mode-runtime", "codex-protocol"]
    build_env = os.environ.copy()
    prebuilt_v8 = Path("/nvme0n1-disk/tmp/codex-package/rusty-v8-152.2.0-x86_64-unknown-linux-gnu")
    if prebuilt_v8.is_dir():
        build_env.setdefault(
            "RUSTY_V8_ARCHIVE",
            str(prebuilt_v8 / "librusty_v8_ptrcomp_sandbox_release_x86_64-unknown-linux-gnu.a.gz"),
        )
        build_env.setdefault(
            "RUSTY_V8_SRC_BINDING_PATH",
            str(prebuilt_v8 / "src_binding_ptrcomp_sandbox_release_x86_64-unknown-linux-gnu.rs"),
        )
    artifacts = subprocess.check_output(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--lib",
            "--message-format=json",
            *itertools.chain.from_iterable(("-p", name) for name in packages),
        ],
        cwd=root,
        env=build_env,
    )
    libs = {}
    paths = set()
    native_paths = set()
    for line in artifacts.splitlines():
        event = json.loads(line)
        if event["reason"] == "build-script-executed":
            for lp in event.get("linked_paths", []):
                if lp.startswith("native="):
                    native_paths.add(lp[len("native="):])
                else:
                    native_paths.add(lp)
            continue
        if event["reason"] != "compiler-artifact":
            continue
        files = [Path(name) for name in event["filenames"]]
        paths.update(
            path.parent for path in files if path.suffix in {".rlib", ".rmeta", ".so"}
        )
        if any(path.suffix == ".rlib" for path in files):
            name = event["target"]["name"]
            libs[name] = [path for path in files if path.suffix in {".rlib", ".rmeta"}]

    extra = ("serde_json", "tokio", "tokio_util")
    cmd = ["rustc", "--edition=2024", str(src), "-o", str(oracle)]
    for path in sorted(paths):
        cmd += ["-L", f"dependency={path}"]
    for np in sorted(native_paths):
        cmd += ["-L", f"native={np}"]
    for package in (*packages, *extra):
        name = package.replace("-", "_")
        for file in libs[name]:
            cmd += ["--extern", f"{name}={file}"]
    subprocess.run(cmd, cwd=root, env=build_env, check=True)


def build_cmr_consumer(stage: Path, compiler: str) -> Path:
    stage.mkdir(parents=True, exist_ok=True)
    src = Path(__file__).resolve().with_name("code_mode_runtime_consumer.blood.in")
    (stage / "main.blood").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    # Prefer finalized crates/ when materialized, falling back to staged workspace
    crates_root = (
        REPO_CRATES if (REPO_CRATES / "codex_code_mode_runtime").is_dir() else STAGE_CRATES
    )
    crates_dst = stage / "crates"
    shutil.copytree(crates_root, crates_dst, symlinks=True)

    # Consumer depends on codex_code_mode_runtime, codex_code_mode_protocol, codex_protocol
    (stage / "package.blood").write_text(
        'package consumer "0.1.0"\n'
        'codex_code_mode_runtime = { path = "crates/codex_code_mode_runtime" }\n'
        'codex_code_mode_protocol = { path = "crates/codex_code_mode_protocol" }\n'
        'codex_protocol = { path = "crates/codex_protocol" }\n'
        "caps {\n"
        "    allow_stdio = true,\n"
        "    allow_clock = true,\n"
        "    allow_args = true,\n"
        "}\n",
        encoding="utf-8",
    )
    members = sorted(p.name for p in crates_dst.iterdir() if (p / "package.blood").is_file())
    lines = ['workspace "parity"', '    "."']
    lines.extend(f'    "crates/{m}"' for m in members)
    (stage / "workspace.blood").write_text("\n".join(lines) + "\n", encoding="utf-8")

    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def script(source, *, tools=None, ns_inst=None, trunc="client", max_tokens=None, with_preload=False, rev=None):
    step = {"action": "execute", "source": source}
    if tools is not None:
        step["enabled_tools"] = tools
    if ns_inst is not None:
        step["namespace_instructions"] = ns_inst
    if max_tokens is not None:
        step["max_output_tokens"] = max_tokens
    if rev is not None:
        step["catalog_revision"] = rev
    return {
        "output_truncation": trunc,
        "with_preload": with_preload,
        "steps": [step],
    }


def cases():
    # 1. V8 init idempotence & conflict
    yield "v8_init", {}

    # 2. Core JS evaluation + text() coercion
    yield "session_script", script("const a = 2 + 3 * 4; text(`sum=${a}`);")
    yield "session_script", script("text('hello'); text(42); text(true); text(false); text(null); text(undefined);")
    yield "session_script", script("text({ a: 1, b: [2, 3] });")
    yield "session_script", script("text(() => 1); text('ok');")
    yield "session_script", script("const [x, y] = [10, 20]; const { k } = { k: x + y }; text(k);")
    yield "session_script", script("let s = 0; for (let i = 1; i <= 5; i += 1) { s += i; } text(s);")
    yield "session_script", script("const arr = [1, 2, 3, 4]; text(arr.filter(x => x % 2 === 0).map(x => x * 10).join(','));")
    yield "session_script", script("try { throw new Error('boom'); } catch (e) { text(e.message); } finally { text('fin'); }")

    # 3. image() helper normalization, detail parsing, MCP blocks, errors
    yield "session_script", script("image('data:image/png;base64,AA==');")
    yield "session_script", script("image('data:image/png;base64,AA==', 'LOW');")
    yield "session_script", script("image('data:image/png;base64,AA==', 'auto');")
    yield "session_script", script("image('data:image/png;base64,AA==', 'original');")
    yield "session_script", script("image({ image_url: 'data:image/png;base64,AA==', detail: 'low' });")
    yield "session_script", script("image({ type: 'image', data: 'AA==', mime_type: 'image/jpeg' });")
    yield "session_script", script("image({ type: 'image', data: 'AA==', mimeType: 'image/webp' }, 'low');")
    yield "session_script", script("image('https://example.com/a.png');")
    yield "session_script", script("image('ftp://example.com/a.png');")
    yield "session_script", script("image('data:image/png;base64,AA==', 'bogus');")

    # 4. audio() helper normalization + short vs valid WAV duration filtering
    short_wav = make_wav_data_url(16000, 100)  # 6.25ms (< 25ms -> omitted!)
    valid_wav = make_wav_data_url(16000, 800)  # 50ms (>= 25ms -> preserved!)
    yield "session_script", script("audio('data:audio/mp3;base64,AA==');")
    yield "session_script", script(f"audio('{short_wav}'); text('done');")
    yield "session_script", script(f"audio('{valid_wav}');")
    yield "session_script", script("audio({ type: 'audio', data: 'AA==', mime_type: 'audio/mp3' });")
    yield "session_script", script("audio('https://example.com/a.mp3');")

    # 5. content() helper (single, array, encrypted error, invalid)
    yield "session_script", script("content({ type: 'text', text: 'mcp-txt' });")
    yield "session_script", script("content([{ type: 'text', text: 'a' }, { type: 'image', data: 'AA==', mimeType: 'image/png' }]);")
    yield "session_script", script("content({ type: 'text', text: 'secret', _meta: { 'codex/encryptedContent': true } });")

    # 6. generatedImage() helper
    yield "session_script", script("generatedImage({ image_url: 'data:image/png;base64,AA==' });")
    yield "session_script", script("generatedImage({ image_url: 'data:image/png;base64,AA==', output_hint: 'saved to /tmp/x.png' });")
    yield "session_script", script("generatedImage({ image_url: 'data:image/png;base64,AA==', output_hint: 123 });")

    # 7. store() / load() across cells + validation
    yield "session_script", {
        "output_truncation": "client",
        "steps": [
            {"action": "execute", "source": "store('k', { v: 99 }); text('stored');"},
            {"action": "execute", "source": "const got = load('k'); text(got.v); text(typeof load('missing'));"},
        ],
    }
    yield "session_script", script("store('bad', undefined);")
    yield "session_script", script("store('bad', { '$serde_json::private::RawValue': 'x' });")

    # 8. exit() suppresses trailing output & errors
    yield "session_script", script("text('before'); exit(); text('after'); throw new Error('ignored');")

    # 9. notify() non-empty & blank rejection
    yield "session_script", script("notify('step 1'); notify('step 2'); text('ok');")
    yield "session_script", script("notify('   ');")

    # 10. yield_control() + wait() + missing cell + shutdown()
    yield "session_script", {
        "output_truncation": "client",
        "steps": [
            {"action": "execute", "source": "text('part1'); yield_control(); text('part2');"},
            {"action": "wait", "yield_time_ms": 1000},
            {"action": "wait", "yield_time_ms": 1000},
            {"action": "shutdown"},
            {"action": "execute", "source": "text('after-sd');"},
        ],
    }

    # 11. Nested tools (Function, Freeform, MCP fallback strip/mismatch/isError, tool error, ALL_TOOLS)
    tools = [
        {"name": "echo", "tool_name": "echo", "description": "Echo tool", "kind": "function"},
        {"name": "free_echo", "tool_name": "free_echo", "description": "Freeform tool", "kind": "freeform"},
        {"name": "mcp_echo", "tool_name": "mcp_echo", "namespace": "mcp__srv__", "description": "MCP echo", "kind": "function"},
        {"name": "mcp_mismatch", "tool_name": "mcp_mismatch", "namespace": "mcp__srv__", "description": "MCP mismatch", "kind": "function"},
        {"name": "mcp_error", "tool_name": "mcp_error", "namespace": "mcp__srv__", "description": "MCP error", "kind": "function"},
        {"name": "fail_tool", "tool_name": "fail_tool", "description": "Failing tool", "kind": "function"},
    ]
    yield "session_script", script(
        "const r = await tools.echo({ a: 1 }); text(r.tool + ':' + r.input.a);",
        tools=tools,
    )
    yield "session_script", script(
        "const r = await tools.free_echo('raw-input'); text(r.kind + ':' + r.input);",
        tools=tools,
    )
    yield "session_script", script(
        "const r = await tools.mcp_echo(); text(r);",
        tools=tools,
    )
    yield "session_script", script(
        "const r = await tools.mcp_mismatch(); text(r);",
        tools=tools,
    )
    yield "session_script", script(
        "const r = await tools.mcp_error(); text(r);",
        tools=tools,
    )
    yield "session_script", script(
        "try { await tools.fail_tool(); } catch (e) { text('caught:' + e); }",
        tools=tools,
    )
    yield "session_script", script(
        "text(ALL_TOOLS.length + ':' + ALL_TOOLS[0].name + ':' + ALL_TOOLS[2].name);",
        tools=tools,
        ns_inst={"mcp__srv__": "Use srv carefully."},
    )

    # 12. Catalog revision caching, unknown, zero, conflict, upgrade
    t_alpha = [{"name": "alpha", "tool_name": "alpha", "description": "Alpha", "kind": "function"}]
    t_beta = [{"name": "beta", "tool_name": "beta", "description": "Beta", "kind": "function"}]
    yield "session_script", {
        "output_truncation": "client",
        "steps": [
            {"action": "execute", "source": "text(1);", "catalog_revision": 0},
            {"action": "execute", "source": "text(1);", "catalog_revision": 5},
            {"action": "execute", "source": "text(ALL_TOOLS[0].name);", "enabled_tools": t_alpha, "catalog_revision": 1},
            {"action": "execute", "source": "text(ALL_TOOLS[0].name);", "enabled_tools": [], "catalog_revision": 1},
            {"action": "execute", "source": "text(1);", "enabled_tools": t_beta, "catalog_revision": 1},
            {"action": "execute", "source": "text(ALL_TOOLS[0].name);", "enabled_tools": t_beta, "catalog_revision": 2},
        ],
    }

    # 13. ToolPreload matching vs non-matching
    t_helper = [{"name": "helper_tool", "tool_name": "helper_tool", "description": "Helper", "kind": "function"}]
    yield "session_script", script(
        "text(typeof PRELOADED + ':' + PRELOADED);",
        tools=t_helper,
        with_preload=True,
    )
    yield "session_script", script(
        "text(typeof PRELOADED);",
        tools=t_alpha,
        with_preload=True,
    )

    # 14. Async combinators & Promise APIs & timers
    yield "session_script", script(
        "let out = []; await stream_settled([Promise.resolve(10), Promise.reject('e')], (r) => { out.push(r.status + ':' + r.index); }); text(out.join(','));"
    )
    yield "session_script", script(
        "const res = await Promise.all([Promise.resolve(1), Promise.resolve(2)]); text(res.join('+'));"
    )
    yield "session_script", script(
        "const id = setTimeout(() => { text('cancelled'); }, 50); clearTimeout(id); text('clean');"
    )

    # 15. Security: restricted globals & static import rejection
    yield "session_script", script(
        "text(typeof console + ',' + typeof Atomics + ',' + typeof SharedArrayBuffer + ',' + typeof WebAssembly);"
    )
    yield "session_script", script("import foo from 'bar';")

    # 16. Server-mode bounded output truncation & media quota
    yield "session_script", script(
        "text('short');",
        trunc="server",
        max_tokens=100,
    )
    yield "session_script", script(
        "text('x'.repeat(2000));",
        trunc="server",
        max_tokens=50,
    )
    yield "session_script", script(
        "for (let i = 0; i < 22; i += 1) { image('data:image/png;base64,AA=='); }",
        trunc="server",
        max_tokens=4000,
    )


def frame(payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + payload


def test_ui_sandbox_parity(oracle: Path, blood: Path, env: dict) -> int:
    # Feed identical framed HostMessage stream to both oracle --ui-sandbox and blood --ui-sandbox
    pkts = [
        {
            "instance": 1,
            "message": {
                "type": "initialize",
                "source": (
                    "export function greet() { return 'hello ui'; } "
                    "export async function asyncGreet() { return 'async hi'; } "
                    "export function badType() { return 42; }"
                ),
            },
        },
        {
            "instance": 1,
            "message": {"type": "dispatch", "id": 10, "export_name": "greet", "return_mode": "sync"},
        },
        {
            "instance": 1,
            "message": {"type": "dispatch", "id": 11, "export_name": "asyncGreet", "return_mode": "maybe_async"},
        },
        {
            "instance": 1,
            "message": {"type": "dispatch", "id": 12, "export_name": "badType", "return_mode": "sync"},
        },
        {
            "instance": 2,
            "message": {
                "type": "initialize",
                "source": "import x from 'y'; export function f() { return 'x'; }",
            },
        },
    ]
    stdin_bytes = b"".join(frame(json.dumps(p).encode("utf-8")) for p in pkts)

    def run_ui(bin_path: Path) -> list:
        res = subprocess.run(
            [str(bin_path), "--ui-sandbox"],
            input=stdin_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=15,
        )
        out = res.stdout
        pos = 0
        decoded = []
        while pos + 4 <= len(out):
            n = struct.unpack(">I", out[pos : pos + 4])[0]
            pos += 4
            body = out[pos : pos + n]
            pos += n
            if not decoded and body == b"codex-plugin-host-ready":
                decoded.append("READY")
            else:
                obj = json.loads(body.decode("utf-8"))
                # Normalize script_error message text (V8 vs Blood syntax/runtime wording)
                if isinstance(obj, dict) and isinstance(obj.get("message"), dict):
                    msg = obj["message"]
                    if msg.get("type") == "error" and "script_error" in msg and msg["script_error"] is not None:
                        msg["script_error"] = {"present": True}
                decoded.append(obj)
        return decoded

    rust_frames = run_ui(oracle)
    blood_frames = run_ui(blood)
    if rust_frames != blood_frames:
        print(
            f"UI sandbox mismatch:\nRust:  {rust_frames}\nBlood: {blood_frames}",
            file=sys.stderr,
        )
        raise ValueError("code_mode_runtime: UI sandbox frames differ")
    return len(rust_frames)


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="cmr_parity-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_cmr_oracle(
            root,
            Path(__file__).resolve().with_name("code_mode_runtime_oracle.rs"),
            oracle,
        )
        blood = build_cmr_consumer(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(
                    f"{row[:220]}\nRust:  {expected[:400]}\nBlood: {result[:400]}",
                    file=sys.stderr,
                )
            raise ValueError(f"code_mode_runtime: {len(failures)} of {size} checks differ")
        ui_frames = test_ui_sandbox_parity(oracle, blood, env)
        accepted = sum(counts.values()) + ui_frames
        total = size + ui_frames
        print(
            f"code_mode_runtime: {total} Rust comparisons ({size} session/runtime + {ui_frames} UI sandbox frames), {accepted} accepted, 0 rejected"
        )


if __name__ == "__main__":
    main()
