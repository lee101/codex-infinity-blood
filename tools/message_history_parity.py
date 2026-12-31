"""Compare the public message-history API on independent temporary files."""

import fcntl
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def oracle(stage, root):
    project = stage / "rust"
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    # Compile both history modules verbatim. Extract the original config
    # types, including their derives, without linking the entire CLI graph.
    config = (root / "config/src/types.rs").read_text()
    start = "/// Settings that govern if and what will be written to"
    end = "// ===== Analytics configuration"
    if config.count(start) != 1 or config.count(end) != 1:
        raise ValueError("unexpected history config source layout")
    types = config[config.index(start) : config.index(end)]
    history = json.dumps(str(root / "message-history/src/lib.rs"), ensure_ascii=False)
    code = Path(__file__).with_name("message_history_oracle.rs").read_text()
    (project / "src/main.rs").write_text(
        "extern crate self as codex_config;\n"
        "pub mod types { use schemars::JsonSchema; use serde::{Serialize, Deserialize};\n"
        + types
        + f"}}\n#[path={history}] mod codex_message_history;\n"
        + code
    )
    manifest = """[package]
name="message-history-oracle"
version="0.1.0"
edition="2024"
[dependencies]
memchr="2.7.6"
schemars="0.8.22"
serde={version="1",features=["derive","rc"]}
serde_json={version="1",features=["arbitrary_precision"]}
tokio={version="1",features=["rt","macros","fs","io-util"]}
tracing="0.1.44"
[profile.dev]
debug=0
"""
    (project / "Cargo.toml").write_text(manifest)
    target = project / "target"
    subprocess.run(
        ["cargo", "build", "--quiet", "--offline", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=600,
    )
    return target / "debug/message-history-oracle"


def consumer(stage, blood):
    project = stage / "consumer"
    crate = Path("crates/codex_message_history")
    shutil.copytree(
        crate, project / crate, ignore=shutil.ignore_patterns("*tests.blood")
    )
    (project / "workspace.blood").write_text(
        'Workspace { members: [".","crates/*"], toolchain: "0.0.24" }\n'
    )
    shutil.copyfile(
        Path(__file__).with_name("message_history_consumer.blood.in"),
        project / "main.blood",
    )
    (project / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", ffi: Ffi { symbols: [] }, '
        'deps: [Dep { name: "codex_message_history", caps: [] }], '
        "caps: [.Env,.Fs,.Clock,.Stdio] }\n"
    )
    subprocess.run(
        [blood, "build", "-o", "probe"], cwd=project, check=True, timeout=180
    )
    return project / "probe"


def entry(i, text=None):
    data = {
        "session_id": str(i),
        "ts": i,
        "text": text if text is not None else f"row {i}",
    }
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"


def reads():
    yield "missing", None, ["metadata"]
    yield "missing", None, ["lookup", "current", "0"]
    mixed = (
        entry(0, 'unicode 猫 "quote"\nline').replace(b"\n", b"\r\n")
        + b"\ninvalid\n{}\n"
        + entry(4)
        + entry(5).rstrip()
    )
    for name, data in (("empty", b""), ("mixed", mixed)):
        yield name, data, ["metadata"]
        for mode in ("lookup", "batch"):
            for offset in range(8):
                yield name, data, [mode, "current", str(offset)]
            for identity in ("zero", "wrong"):
                yield name, data, [mode, identity, "4"]
    for name, data in (
        ("invalid-utf8", b"\xff\n" + entry(1)),
        ("bad-surrogate", rb'{"session_id":"s","ts":1,"text":"\ud800"}' + b"\n"),
        (
            "ignored-surrogate",
            rb'{"session_id":"s","ts":1,"text":"x","extra":"\ud800"}' + b"\n",
        ),
        ("sequence", b'["s",1,"test"]\n'),
        ("duplicate", b'{"session_id":"s","ts":1,"text":"x","text":"y"}\n'),
        ("unknown", b'{"session_id":"s","ts":1,"text":"x","extra":true}\n'),
    ):
        for mode in ("lookup", "batch"):
            for offset in (0, 1):
                yield name, data, [mode, "current", str(offset)]
    for size in (127, 128, 129, 301):
        data = b"".join(entry(i) for i in range(size))
        yield "rows", data, ["batch", "current", str(size - 1)]
    for size in (8192, 65535, 65536, 65537, 75000):
        large = entry(1, "x" * (size - len(entry(1, ""))))
        data = entry(0) + large + entry(2) + entry(3)
        for end in (1, 3):
            yield f"size-{size}", data, ["batch", "current", str(end)]
    data = b"".join(entry(i, "x" * 400) if i % 3 else b"\n" for i in range(350))
    yield "multibuffer", data, ["batch", "current", "349"]


def run(binary, home, cap, args):
    output = subprocess.check_output(
        [binary, home, cap, *args], timeout=15, env={"HOME": str(home), "LANG": "C"}
    )
    return [json.loads(line) for line in output.split(b"\n") if line]


def append(binary, home, cap, seed, text):
    path = home / "history.jsonl"
    if seed is not None:
        home.mkdir()
        path.write_bytes(seed)
        path.chmod(0o644)
    start = int(time.time())
    run(binary, home, cap, ["append", "test", text])
    if not path.exists():
        assert cap == "disabled"
        return None
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    data = path.read_bytes()
    assert data.endswith(b"\n")
    # Compare all retained bytes, excluding the wall-clock field of the new row.
    lines = data.split(b"\n")
    timestamp = json.loads(lines[-2])["ts"]
    assert start <= timestamp <= int(time.time())
    lines[-2] = lines[-2].replace(f'"ts":{timestamp}'.encode(), b'"ts":0', 1)
    return b"\n".join(lines)


def compare(stage, rust, probe):
    count = 0
    home = stage / "reads"
    home.mkdir()
    path = home / "history.jsonl"
    for name, data, args in reads():
        if data is not None:
            path.write_bytes(data)
        for cap in ("-", "4096") if args[0] == "batch" else ("-",):
            want = run(rust, home, cap, args)
            got = run(probe, home, cap, args)
            if want != got:
                raise AssertionError((name, args, cap, str(want)[:200], str(got)[:200]))
            count += 1
    path.write_bytes(entry(0))
    with path.open("rb") as locked:
        args = ["lookup", "current", "0"]
        for mode in (fcntl.LOCK_SH, fcntl.LOCK_EX):
            fcntl.flock(locked, mode)
            want = run(rust, home, "-", args)
            got = run(probe, home, "-", args)
            if got != want or (want == [None]) != (mode == fcntl.LOCK_EX):
                raise AssertionError((mode, want, got))
            count += 1
    seed = b"".join(entry(i) for i in range(12))
    for cap, initial, text in (
        ("disabled", None, "skip"),
        ("-", None, '猫\t"quoted"\nline'),
        ("-", seed, "uncapped"),
        ("0", seed, "zero"),
        ("1", seed, "oversized" * 500),
        ("128", seed, "last"),
        ("300", seed, "trim"),
        ("1024", seed, "under"),
    ):
        want = append(rust, stage / f"rust-{count}", cap, initial, text)
        got = append(probe, stage / f"blood-{count}", cap, initial, text)
        if want != got:
            raise AssertionError((cap, str(want)[:200], str(got)[:200]))
        count += 1
    print(f"Matched {count} Rust message-history filesystem cases")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        compare(
            stage,
            oracle(stage, Path(sys.argv[1]).resolve()),
            consumer(stage, sys.argv[2]),
        )
