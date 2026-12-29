"""Compare the native CLI with Codex's actual output budgets and MCP previews."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from rust_oracle import compile_oracle

root, cli = map(Path, sys.argv[1:])
root, cli = root.resolve(), cli.resolve()
packages = ["codex-protocol", "codex-utils-output-truncation"]

reference = """
use codex_utils_output_truncation::*;
use codex_protocol::mcp::CallToolResult;
use std::io::{self,BufRead};

fn main() {
    for row in io::stdin().lock().lines() {
        let (n, input): (usize, serde_json::Value) =
            serde_json::from_str(&row.unwrap()).unwrap();
        if let Some(s) = input.as_str() {
            let result = formatted_truncate_text(s, TruncationPolicy::Tokens(n));
            println!("{}",serde_json::to_string(&result).unwrap());
        } else {
            let result: CallToolResult = serde_json::from_value(input).unwrap();
            println!("{}",serde_json::to_string(&truncate_mcp_tool_result(&result,n)).unwrap());
        }
    }
}
"""


def cases():
    limits = [0, 1, 2, 7, 36, 38, 56, 75, 98, 129, 201, 511, 2**64 - 1]
    for s in ["", "\n", "猫🙂e\u0301\n", "a\r\nb\rc\n" * 14, "a" * 983]:
        for n in limits:
            yield n, s
    text = "test\n\"\\\t猫🙂" * 32
    block = {"type": "text", "text": text}
    link = {"type": "resource_link", "uri": "account://猫"}
    link_size = len(json.dumps(link, separators=(",", ":"), ensure_ascii=False).encode())
    for n in range(2 * link_size, 2 * link_size + 4):
        yield n, {"content": [block, link]}
    for obj in [
        {"content": [block, link, dict(link, uri="account://second")], "isError": True},
        {"content": [dict(link, uri="x" * 600), dict(link, uri=42), link, block]},
        {"content": []},
        {"content": [block], "isError": False},
        {"content": [{"type": "text", "text": ""}, block]},
        {"content": [block], "isError": True, "_meta": {"mcp/www_authenticate": "SECRET" * 30, "x": 5}},
        {"content": [block], "structuredContent": {"z": [1, None], "a": False}},
        {"content": [dict(block, annotations={"audience": ["user"]})]},
        {"content": [{"type": "image", "data": "i" * 500, "mimeType": "image/png"}]},
        *({"content": [dict(block, text="\ufeff \n" + prefix + text)]}
          for prefix in ["{", "[", chr(96) * 3, "~~~"]),
    ]:
        size = len(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode())
        for n in [*limits, size - 1, size]:
            yield n, obj


with tempfile.TemporaryDirectory() as tmp:
    oracle = Path(tmp) / "oracle"
    src = oracle.with_suffix(".rs")
    src.write_text(reference)
    compile_oracle(root, packages, src, oracle)
    rows = list(cases())
    payload = "".join(json.dumps(row) + "\n" for row in rows)
    expected = subprocess.check_output([oracle], input=payload.encode(), timeout=30)
    for (limit, value), row in zip(rows, expected.splitlines(), strict=True):
        if isinstance(value, str):
            raw = subprocess.check_output([cli, "truncate", "formatted", str(limit), value], timeout=10)
            actual = raw.decode().removesuffix("\n")
        else:
            raw = subprocess.check_output([cli, "truncate", "mcp", str(limit)],
                                          input=json.dumps(value).encode(), timeout=10)
            actual = json.loads(raw)
        if actual != json.loads(row):
            raise SystemExit(f"Mismatch at {limit}: {actual!r} vs {row!r}")
    print(f"Matched {len(rows)} Rust output budgets and MCP previews")
