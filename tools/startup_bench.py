"""Compare warm POSIX startup and time to the first usable native TUI prompt."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import statistics
import struct
import subprocess
import tempfile
import termios
import time


def prompt(binary, session, env):
    master, slave = pty.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
        start = time.perf_counter_ns()
        with subprocess.Popen(
            [binary, "tui", "--session", session],
            stdin=slave, stdout=slave, stderr=slave, env=env,
        ) as child:
            try:
                screen = bytearray()
                while not screen.endswith(b"> "):
                    if not select.select([master], [], [], 10)[0] or len(screen) > 65536:
                        raise RuntimeError("missing TUI prompt")
                    screen.extend(os.read(master, 8192))
                elapsed = time.perf_counter_ns() - start
                os.write(master, b"/quit\n")
                if child.wait(timeout=5):
                    raise RuntimeError("TUI did not exit cleanly")
                return elapsed, bytes(screen)
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(slave)
        os.close(master)


def launch(binary, args, env):
    start = time.perf_counter_ns()
    result = subprocess.run(
        [binary, *args], env=env, capture_output=True, check=True, timeout=10,
    )
    return time.perf_counter_ns() - start, (result.stdout, result.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--samples", type=int, default=15)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("expected positive sample count")
    binaries = [args.before.resolve(), args.after.resolve()]
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        session = Path(tmp)
        env = {"HOME": tmp, "PATH": tmp, "TERM": "xterm-256color", "CIB_CODEX": "/usr/bin/true"}
        turns = [
            {"role": role, "content": "x" * 65536}
            for _ in range(16) for role in ("user", "assistant")
        ]
        (session / "cib-history.json").write_text(
            json.dumps({"version": 1, "model": "offline", "turns": turns})
        )
        for label, run in [
            ("version", lambda b: launch(b, ["--version"], env)),
            ("agent_true", lambda b: launch(b, ["agent"], env)),
            ("empty_tui", lambda b: prompt(b, session / "empty", env)),
            ("resume_2MiB", lambda b: prompt(b, session, env)),
        ]:
            timings = [[], []]
            expected = None
            for i in range(args.samples + 1):
                for j in (i % 2, 1 - i % 2):
                    elapsed, output = run(binaries[j])
                    if expected is not None and output != expected:
                        raise RuntimeError(f"output changed for {label}")
                    expected = output
                    if i:
                        timings[j].append(elapsed / 1e6)
            results[label] = dict(zip(("before", "after"), map(statistics.median, timings)))
    print(json.dumps({"samples": args.samples, "median_ms": results}, indent=2))


if __name__ == "__main__":
    main()
