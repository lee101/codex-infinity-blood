"""Alternate two CIB builds against a local capture-only curl replacement."""

import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

before, after = (Path(p).resolve() for p in sys.argv[1:])
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    curl = root / "curl"
    curl.write_text("""#!/bin/sh
set -eu
cat >> "$HOME/wire"
case " $* " in *" --include "*) printf 'HTTP/2 200\\r\\n\\r\\n';; esac
echo '{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
""")
    curl.chmod(0o700)
    env = {"PATH": f"{tmp}:/usr/bin:/bin", "HOME": tmp, "CIB_HTTP_TRANSPORT": "curl", "OPENAI_API_KEY": "fixture"}
    wire = root / "wire"
    fixture = root / "input"
    for args, payload, turns in [
        (["exec", "-"], b"x" * (2 << 20), 1),
        (["chat"], ('x"猫'.encode() * 32768 + b"\n") * 8 + b"/quit\n", 8),
    ]:
        fixture.write_bytes(payload)
        reference = None
        samples = {before: [], after: []}
        for i in range(10):
            for binary in [before, after] if i % 2 == 0 else [after, before]:
                wire.write_bytes(b"")
                with (
                    fixture.open("rb") as stdin,
                    (root / "output").open("wb") as stdout,
                ):
                    start = time.monotonic_ns()
                    with subprocess.Popen(
                        [binary, *args], stdin=stdin, stdout=stdout, cwd=root, env=env
                    ) as child:
                        _, status, usage = os.wait4(child.pid, 0)
                        child.returncode = os.waitstatus_to_exitcode(status)
                        elapsed = (time.monotonic_ns() - start) / 1e6
                        if child.returncode:
                            raise SystemExit(f"{binary} failed with {child.returncode}")
                assert (root / "output").read_bytes() == b"ok\n" * turns
                captured = wire.read_bytes()
                assert captured and (reference is None or captured == reference)
                reference = captured
                if i:
                    rss = usage.ru_maxrss / (
                        1048576 if sys.platform == "darwin" else 1024
                    )
                    samples[binary].append((elapsed, rss))
        print(args[0], len(reference), "identical request bytes")
        for binary, runs in samples.items():
            ms, mib = map(statistics.median, zip(*runs))
            print(f"{binary}: median {ms:.2f} ms, {mib:.2f} MiB peak RSS")
