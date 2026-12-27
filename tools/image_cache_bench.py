"""Compare two local CIB binaries, including serialization and a fake transport."""

import argparse
import hashlib
import json
import platform
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path


def chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


def fixture(seed):
    header = struct.pack(">IIBBBBB", 1536, 1024, 8, 2, 0, 0, 0)
    row = bytes((index + seed) % 256 for index in range(1536 * 3))
    data = (b"\x00" + row) * 1024
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(data))
        + chunk(b"IEND", b"")
    )


def trial(binary, paths, work):
    env = {
        "HOME": str(work),
        "PATH": str(work),
        "CIB_HTTP_TRANSPORT": "curl",
        "OPENAI_API_KEY": "offline-test",
        "CIB_CODEX": "/missing",
    }
    command = [binary, "exec", "--image", ",".join(map(str, paths)), "inspect"]
    start = time.perf_counter_ns()
    result = subprocess.run(
        command, env=env, capture_output=True, check=True, timeout=60
    )
    ms = (time.perf_counter_ns() - start) / 1e6
    if result.stdout != b"accepted\n":
        raise SystemExit("Transport failed")
    raw = (work / "input.json").read_bytes()
    items = json.loads(raw)["input"][-1]["content"]
    if len(items) != len(paths) + 1 or items[-1] != {
        "type": "input_text",
        "text": "inspect",
    }:
        raise SystemExit("Lost content")
    urls = [part["image_url"] for part in items[:-1]]
    if len(set(urls)) != len(set(paths)):
        raise SystemExit("Distinct image count changed")
    return round(ms, 3), hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("Expected positive run count")
    binaries = [args.before.resolve(), args.after.resolve()]
    report = {
        "architecture": platform.machine(),
        "system": platform.system(),
        "binaries": [
            json.loads(subprocess.check_output([b, "build-info"]))["info"]
            for b in binaries
        ],
        "samples": {},
    }
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        curl = work / "curl"
        curl.write_text(f"""#!{sys.executable}
import sys
with open({str(work / "input.json")!r},"wb") as f:
    f.write(sys.stdin.buffer.read())
print('HTTP/2 200\\r\\n\\r\\n{{"output":[{{"type":"message","content":[{{"type":"output_text","text":"accepted"}}]}}]}}')
""")
        curl.chmod(0o700)
        images = []
        for i in range(4):
            path = work / f"{i}.png"
            path.write_bytes(fixture(i))
            images.append(path)
        for scenario, paths in [
            ("one", images[:1]),
            ("four_distinct", images),
            ("four_equal", [images[0]] * 4),
        ]:
            samples = [[], []]
            digests = set()
            for i in range(args.runs + 1):
                for index in [i % 2, 1 - i % 2]:
                    ms, digest = trial(binaries[index], paths, work)
                    digests.add(digest)
                    if i:
                        samples[index].append(ms)
            if len(digests) != 1:
                raise SystemExit(f"Request bytes changed in {scenario}")
            report["samples"][scenario] = {
                "before_ms": samples[0],
                "after_ms": samples[1],
                "median_before_ms": statistics.median(samples[0]),
                "median_after_ms": statistics.median(samples[1]),
                "body_sha256": digests.pop(),
            }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
