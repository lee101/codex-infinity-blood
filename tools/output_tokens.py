# /// script
# requires-python = ">=3.10"
# dependencies = ["tiktoken==0.14.0"]
# ///
"""Measure a pinned tool response before and after the native output policies."""

import hashlib
import json
import subprocess
from pathlib import Path

import tiktoken

source = Path("crates/codex_utils_output_truncation/lib.blood").read_bytes()
enc = tiktoken.get_encoding("o200k_base")
text = source.decode()
envelope = json.dumps(
    {"content": [{"type": "text", "text": text}]},
    ensure_ascii=False,
    separators=(",", ":"),
).encode()


def measure(data):
    return {"bytes": len(data), "tokens": len(enc.encode_ordinary(data.decode()))}


def run(*args, stdin=None):
    output = subprocess.check_output(["./cib", "truncate", *args], input=stdin)
    return measure(output.removesuffix(b"\n"))


report = {
    "source_sha256": hashlib.sha256(source).hexdigest(),
    "encoding": enc.name,
    "tiktoken": tiktoken.__version__,
    "original": measure(source),
    "mcp_original": measure(envelope),
    "policies": [],
}
for n in (256, 512, 1024):
    report["policies"].append({
        "estimated_token_budget": n,
        "snippet": run("tokens", str(n), text),
        "formatted": run("formatted", str(n), text),
        "mcp_byte_budget": n * 4,
        "mcp": run("mcp", str(n * 4), stdin=envelope),
    })
print(json.dumps(report, indent=2))
