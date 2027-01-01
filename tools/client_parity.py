"""Compile the original codex-client modules and compare them with a Blood consumer."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROVIDERS = [
    ("https://example.org/v1///", "///responses"),
    ("http://localhost:8080", "/"),
    ("https://EXAMPLE.org:443", "some path"),
    ("wss://example.org/ws", ""),
    ("ws://localhost", "events"),
    ("https://example.org", "a/../b"),
    ("bad url", "messages"),
]
FAILURES = [
    "Timeout",
    'Connection(.Route("test"))',
    'Network("test")',
    'Build("test")',
    "RetryLimit",
    "Policy(.Revoked)",
    "ResponseTooLarge {max_bytes:1}",
]
STATUS = [*range(len(FAILURES)), 200, 400, 408, 428, 429, 430, 499, 500, 503, 599, 600]
EVENTS = [
    ["data: one\n\ndata: two\n\n"],
    [": ping\n\nevent: update\ndata: first\ndata:second\n\n"],
    ["data:\n\ndata\n\n"],
    ["data: 未", "完成\n\n", "data: unfinished"],
    ["data:  two spaces\n\n"],
    ["data: a\r", "\n\r", "\ndata: b\r\n\r\n"],
    list("data: one\n\ndata: two\n\n"),
    ["event: ignored\nid: 42\nretry: 500\n\n: ping\ndata: keep\n\n"],
    ["data: \n", "data: next\n\n"],
    ["da", "ta: split\r\n", "da", "ta: across\r\n\r\n"],
]
FRAME = "data: café\r\ndata: 未完成 🧭\r\n\r\ndata: ok\n\n".encode()
BYTE_STREAMS = [
    *[[list(FRAME[:i]), list(FRAME[i:])] for i in range(len(FRAME) + 1)],
    [[b] for b in FRAME],
    [list(FRAME), [240, 159]],
    [list(FRAME) + [255]],
    [[195], [39]],
]


def oracle(stage, root):
    src = stage / "src"
    src.mkdir()
    for name in ("provider", "retry", "sse", "telemetry"):
        shutil.copyfile(root / f"codex-client/src/{name}.rs", src / f"{name}.rs")
    shutil.copyfile("tools/fixtures/client_oracle.rs", src / "main.rs")
    shutil.copyfile(root / "Cargo.lock", stage / "Cargo.lock")
    (stage / "Cargo.toml").write_text("""[package]
name="client-oracle"
edition="2024"
version="0.1.0"
[dependencies]
eventsource-stream="0.2.3"
http="1"
url="2"
serde_json="1"
rand="0.9"
futures="0.3"
tracing="0.1"
tokio={version="1", features=["rt","macros","time","sync"]}
""")
    inputs = [f"provider\t{base}\t{path}" for base, path in PROVIDERS]
    inputs += [f"retry\t{status}" for status in STATUS]
    inputs += ["events\t" + json.dumps(chunks) for chunks in EVENTS]
    inputs += ["bytes\t" + json.dumps(chunks) for chunks in BYTE_STREAMS]
    result = subprocess.run(
        ["cargo", "run", "--offline", "--quiet", "--target-dir", "target"],
        cwd=stage,
        input="\n".join(inputs) + "\n",
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    rows = list(map(json.loads, result.stdout.splitlines()))
    if len(rows) != len(inputs):
        raise ValueError("Unexpected Rust oracle output")
    return iter(rows)


def literal(value):
    return json.dumps(value, ensure_ascii=False).replace("$", "$$")


def stage_consumer(stage, *, executable=False):
    package = stage / "consumer"
    for name in (
        "codex_client",
        "codex_http_client",
        "codex_protocol",
        "codex_async_utils",
        "codex_utils_model_facing_id",
        "codex_response_debug_context",
    ):
        src = Path("crates", name)
        shutil.copytree(src, package / src, ignore=shutil.ignore_patterns("*tests.blood"))
    for filename in ("workspace.blood", "package.lock"):
        shutil.copyfile(filename, package / filename)
    direct = ("codex_client", "codex_http_client", "codex_protocol")
    dependencies = [
        line
        for line in Path("package.blood").read_text().splitlines()
        if any(f'name: "{dep}"' in line for dep in direct)
    ]
    if executable:
        dependencies.append('Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }')
    entry = 'entry: "consumer.main",' if executable else ""
    (package / "package.blood").write_text(
        f'Package {{ name: "consumer", {entry} deps: [\n'
        + "\n".join(dependencies)
        + "\n] }\n"
    )
    return package


def compare(stage, rows, blood):
    package = stage_consumer(stage)
    code = [
        """namespace consumer
test "provider endpoints" {
    let p = codex_client.Provider { name:"AzUrE",base_url:"",query_params:[("version","2025")],
        headers:[],stream_idle_timeout_ms:1000,retry:codex_client.RetryConfig {
        max_attempts:2,base_delay_ms:0,retry_429:true,retry_5xx:true,retry_transport:true } }
"""
    ]
    for base, path in PROVIDERS:
        url, ws = next(rows)
        code.append(f"    p.base_url = {literal(base)}")
        code.append(
            f'    assert p.build_request("GET",{literal(path)}).url == {literal(url)}'
        )
        call = f"p.websocket_url_for_path({literal(path)})"
        code.append(
            f"    assert {call}?.text == {literal(ws)}"
            if ws
            else f"    assert (try {call}) is .Err(_)"
        )
    code.append("}")
    for status in STATUS:
        error = (
            FAILURES[status]
            if status < len(FAILURES)
            else f"Http {{status:{status},url:.None,headers:.None,body:.None,retry_after:.None}}"
        )
        code.append(f'test "retry {status}" {{')
        code.append(f"    let expected: Vec<bool> = {literal(next(rows))}")
        code.append(f"""    for flags in 0..8 {{
        let r = codex_client.RetryOn {{ retry_429: flags%2 == 1, retry_5xx: (flags/2)%2 == 1, retry_transport: flags >= 4 }}
        for attempt in 0..3 {{
            assert r.should_retry(.{error},attempt,2) == expected[flags*3+attempt]
        }}
    }}
}}""")
    for i, chunks in enumerate(EVENTS):
        code.append(f'test "events {i}" {{')
        code.append(f"    let expected: Vec<str> = {literal(next(rows))}")
        code.append(f"""    let decoder = codex_client.SseDecoder.new()
    let count: u64 = 0
    for chunk in {literal(chunks)} {{
        let at: u64 = 0
        loop {{
            let .Some(data) = decoder.next(chunk,mut at) else {{ break }}
            assert count < expected.len() && expected[count] == data
            count += 1
        }}
    }}
    assert count == expected.len()
}}""")
    code.append("""priv fn check_bytes(move parts: Vec<Vec<u8>>, valid: bool, expected: Vec<str>) -> bool {
    let utf8 = codex_client.Utf8Chunks.new()
    let decoder = codex_client.SseDecoder.new()
    let actual = Vec.new<str>()
    for part in move parts {
        let text = utf8.feed(std.bytes.Bytes.from_vec(move part))
        let at = 0u64
        loop {
            let .Some(event) = decoder.next(text,mut at) else { break }
            actual.push(move event)
        }
    }
    utf8.complete() == valid && actual == expected
}
test "eventsource byte split boundaries and malformed UTF-8" {""")
    for parts in BYTE_STREAMS:
        valid, events = next(rows)
        code.append(f"    assert check_bytes({literal(parts)},{literal(valid)},{literal(events)})")
    code.append("}")
    (package / "tests.blood").write_text("\n".join(code) + "\n")
    subprocess.run([blood, "test"], cwd=package, check=True)
    print(
        f"Matched {len(PROVIDERS)} provider cases, {len(STATUS) * 24} retry decisions, "
        f"{len(EVENTS)} event streams and {len(BYTE_STREAMS)} byte streams"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        compare(stage, oracle(stage, Path(sys.argv[1])), sys.argv[2])
