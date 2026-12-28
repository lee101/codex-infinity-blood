# /// script
# dependencies = ["tiktoken==0.14.0"]
# ///
"""Replay overlapping file reads offline. Count tool output, not API framing."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

import tiktoken

root = Path(__file__).resolve().parents[1]
encoding = tiktoken.get_encoding("o200k_base")
source = (root / "file_tool.blood").read_text().splitlines()[:200]
windows = [(1, 100), (51, 150), (101, 200)]
mock = """#!/usr/bin/env python3
import json, sys
history = json.load(sys.stdin)['input']
parts = [x['output'] for x in history if x.get('type') == 'function_call_output']
n = len(parts)
if n == 3:
    output = [dict(type='message', content=[dict(type='output_text', text=json.dumps(parts))])]
else:
    args = dict(offset=1+n*50, limit=100)
    output = [dict(type='function_call', name='read_file', call_id=str(n), arguments=json.dumps(args))]
print('HTTP/2 200\\r\\n\\r\\n'+json.dumps(dict(status='completed',output=output)))
"""


def numbered(start, end):
    return "".join(f"{i}: {source[i - 1]}\n" for i in range(start, end + 1))


with tempfile.TemporaryDirectory() as tmp:
    curl = Path(tmp) / "curl"
    curl.write_text(mock)
    curl.chmod(0o700)
    sample = Path(tmp) / "sample"
    sample.write_text("\n".join(source))
    parts = json.loads(
        subprocess.check_output(
            [root / "cib", "exec", "--file", sample, "-m", "fixture", "Review"],
            env={
                "HOME": tmp,
                "PATH": tmp + os.pathsep + os.environ["PATH"],
                "OPENAI_API_KEY": "fixture",
                "CIB_HTTP_TRANSPORT": "curl",
            },
            timeout=15,
        )
    )
before = [numbered(a, b) for a, b in windows]
assert parts == [
    before[0],
    numbered(101, 150) + "Previously shown lines omitted.",
    numbered(151, 200) + "Previously shown lines omitted.",
]
old, new = [
    sum(len(encoding.encode_ordinary(p)) for p in group) for group in (before, parts)
]
print(json.dumps(dict(encoding=encoding.name, baseline=old, current=new)))
assert new < old
