"""Check preservation at the serialized MCP boundary."""

import json
import subprocess


def compact(raw):
    return subprocess.check_output(
        ["./cib", "mcp-compact"], input=raw.encode()
    ).decode()


def envelope(value, fallback, **extra):
    block = {"type": "text", "text": fallback, **extra}
    return '{"content":[' + json.dumps(block) + '],"structuredContent":' + value + "}"


original = envelope('{"a":1.00, "b":2}', '{"b":2,"a":1e0}')
assert compact(original) == '{"structuredContent":{"a":1.00, "b":2}}'
prefix = '{"isError":false,"extra":[ 2e0 ],'
assert (
    compact(prefix + original[1:]) == prefix + '"structuredContent":{"a":1.00, "b":2}}'
)
for raw in [
    original + " garbage",
    "no JSON",
    "",
    "[]",
    original[:-1],
    '{"isError":true,' + original[1:],
    '{"isError":0,' + original[1:],
    '{"structuredContent":null,' + original[1:],
    '{"content":[],' + original[1:],
    original.replace("[{", "[{}, {"),
    original.replace('"type":', '"type":"text","type":'),
    envelope("null", "null"),
    envelope("1", "1", annotations={}),
    envelope("1", "1 trailing"),
    envelope("-0", "0"),
    envelope("[1,2]", "[2,1]"),
    envelope("9007199254740992", "9007199254740993"),
    envelope('{"a":1,"a":2}', '{"a":2}'),
    envelope("true", "true").replace('"type": "text"', '"type": "image"'),
]:
    assert compact(raw) == raw, raw
print("MCP fallback removal and preservation passed")
