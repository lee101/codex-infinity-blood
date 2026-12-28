# /// script
# requires-python = ">=3.10"
# dependencies = ["tiktoken==0.14.0"]
# ///
"""Count model-visible context text only; no request framing or local history."""

import json
import subprocess

import tiktoken

enc = tiktoken.get_encoding("o200k_base")


def measure(*args, text=""):
    raw = subprocess.check_output(
        ["./cib", "context-fragment", *args], input=text.encode(), timeout=10
    )
    result = json.loads(raw)
    messages = result if isinstance(result, list) else [result]
    parts = [part["text"] for message in messages for part in message["content"]]
    return {
        "bytes": sum(len(part.encode()) for part in parts),
        "tokens": sum(len(enc.encode_ordinary(part)) for part in parts),
    }


print(json.dumps({
    "tiktoken": tiktoken.__version__,
    "encoding": enc.name,
    "recap_instructions": measure("recap"),
    "recap_ascii": measure("recap", text="User: Check the build.\nAssistant: Tests passed.\n" * 1000),
    "recap_multibyte": measure("recap", text="進捗🦀" * 10000),
    "side_attached": measure("side", "attached"),
    "side_temporary": measure("side", "temporary"),
}, indent=2))
