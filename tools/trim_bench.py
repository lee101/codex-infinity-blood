"""Alternate two cib builds on identical offline instruction and patch inputs."""

import argparse
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time


def chat_rss(builds, root, env, samples):
    saved = root / "cib-history.json"
    history = {
        "version": 1,
        "model": "offline",
        "turns": [
            {"role": role, "content": "x" * 65536}
            for _ in range(64) for role in ("user", "assistant")
        ],
    }
    saved.write_text(json.dumps(history, separators=(",", ":")))
    peaks = [[], []]
    for i in range(samples):
        for j in (i % 2, 1 - i % 2):
            # /model saves the session without sending a request. No curl on PATH.
            run = subprocess.run(
                ["/usr/bin/time", "-l", builds[j], "chat", "--session", root],
                cwd=root, env={**env, "OPENAI_API_KEY": "offline", "CIB_HTTP_TRANSPORT": "curl"},
                input="/model\n/quit\n", text=True, capture_output=True, check=True, timeout=20,
            )
            peak = re.search(r"(\d+)\s+maximum resident set size", run.stderr)
            if not peak or json.loads(saved.read_bytes()) != history:
                raise RuntimeError(f"invalid chat measurement from {builds[j]}")
            peaks[j].append(int(peak[1]) / 2**20)
    return dict(zip(("before", "after"), map(statistics.median, peaks)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--samples", type=int, default=15)
    parser.add_argument("--chat-rss", action="store_true", help="measure chat peak RSS on macOS")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("expected at least one sample")
    if args.chat_rss and sys.platform != "darwin":
        parser.error("--chat-rss requires macOS /usr/bin/time")
    builds = [args.before.resolve(), args.after.resolve()]
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = {"HOME": tmp, "CODEX_INFINITY_HOME": tmp, "PATH": tmp}

        def measure(name, command, data, expected):
            times = [[], []]
            for i in range(args.samples + 1):
                for j in (i % 2, 1 - i % 2):
                    start = time.perf_counter_ns()
                    run = subprocess.run(
                        [builds[j], *command], cwd=root, env=env, input=data,
                        capture_output=True, timeout=20, check=True,
                    )
                    elapsed = time.perf_counter_ns() - start
                    if run.stdout != expected or run.stderr:
                        raise RuntimeError(f"unexpected output for {name} from {builds[j]}")
                    if i:
                        times[j].append(elapsed / 1e6)
            results[name] = dict(zip(("before", "after"), map(statistics.median, times)))

        for size in (4096, 2**20, 4 * 2**20):
            text = "x猫".encode() * (size // 4)
            (root / "AGENTS.md").write_bytes("\u3000".encode() + text + b"\n")
            measure(f"home_{size}", ["home", "--instructions"], b"", text)
        patch = (b"*** Begin Patch\n*** Add File: sample\n" +
                 (b"+" + b"x" * 1022 + b"\n") * 1024 + b"*** End Patch\n")
        measure("check_patch_1MiB", ["apply-patch", "--check"], patch, b"Checked 1 edits\n")
        report = {"samples": args.samples, "median_ms": results}
        if args.chat_rss:
            report["chat_8MiB_median_peak_rss_MiB"] = chat_rss(builds, root, env, args.samples)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
