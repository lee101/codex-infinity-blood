"""Compare the native CLI with Codex's actual thread allocator and protocol."""

import itertools
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

root, cli = map(Path, sys.argv[1:])
root, cli = root.resolve(), cli.resolve()
packages = [
    "codex-protocol",
    "codex-thread-context-ids",
    "codex-thread-context-ids-test-support",
]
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
for line in artifacts.splitlines():
    event = json.loads(line)
    if event["reason"] == "compiler-artifact":
        for name in event["filenames"]:
            if name.endswith(".rlib"):
                libs[event["target"]["name"]] = Path(name)

with tempfile.TemporaryDirectory() as tmp:
    oracle = Path(tmp) / "oracle"
    src = oracle.with_suffix(".rs")
    src.write_text("""
use std::io::Read;
use codex_protocol::ThreadId;
use codex_thread_context_ids_test_support::thread_context_ids;

fn main() {
    let mut input = Vec::new();
    std::io::stdin().read_to_end(&mut input).unwrap();
    let mut args = std::env::args().skip(1);
    let thread = ThreadId::from_string(&args.next().unwrap()).unwrap();
    let ids = thread_context_ids().request_ids(thread);
    println!("{}", ids.id_by_content(&args.next().unwrap(), &input));
}
""")
    cmd = [
        "rustc",
        "--edition=2024",
        src,
        "-o",
        oracle,
        "-L",
        f"dependency={libs['codex_protocol'].parent / 'deps'}",
    ]
    for package in packages:
        name = package.replace("-", "_")
        cmd += ["--extern", f"{name}={libs[name]}"]
    subprocess.run(cmd, cwd=root, check=True)
    rng = random.Random(812)
    threads = [
        "00000000-0000-0000-0000-000000000000",
        "01937C2B-3D16-78E1-A46D-A1A0C83E4139",
        "12345678-1234-4123-8123-123456789abc",
    ]
    values = [rng.randbytes(n) for n in [0, 1, 39, 40, 47, 48, 63, 64, 65, 4096, 65537]]
    count = 0
    for thread, kind, data in itertools.product(
        threads, ["", "msg", "tool_result", "猫"], values
    ):
        expected = subprocess.check_output(
            [oracle, thread, kind], input=data, timeout=10
        )
        actual = subprocess.check_output(
            [cli, "context-id", thread, kind], input=data, timeout=10
        )
        if actual != expected:
            raise SystemExit(f"Mismatch for {thread} {kind!r} {len(data)} bytes")
        count += 1
    print(f"{count} prompt-item IDs matched the Rust thread allocator")
