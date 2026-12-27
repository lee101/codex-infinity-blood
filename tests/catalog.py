"""Check the offline catalog command, including malformed input and combined filters."""

import json
import subprocess


def run(raw, *args):
    return subprocess.run(
        ["./cib", "model-instructions", *args], input=raw, capture_output=True
    )


text = "# Personality\nstyle\n# Tools\n## Plan tool\nplan\n## Other\nkeep"
raw = json.dumps({"models": [{"slug": "x", "base_instructions": text}]}).encode()
assert run(raw, "x").stdout == text.encode()
assert (
    run(raw, "x", "--no-personality", "--without-update-plan").stdout
    == b"# Tools\n## Other\nkeep"
)
assert run(raw, "missing").returncode == 1
assert run(raw, "--unknown", "x").returncode == 2
for bad in [
    b'{"models":[{"slug":"x","slug":"x","base_instructions":"secret"}]}',
    b'{"models":[],"models":[]}',
    b'{"models":[{"slug":"x","base_instructions":"secret","base_instructions":"secret"}]}',
    raw + b"garbage",
    b"\xff",
    b"{}",
    b"[]",
]:
    r = run(bad, "x")
    assert r.returncode == 2 and not r.stdout and b"secret" not in r.stderr
