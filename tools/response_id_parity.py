"""Compare stored allocations, server IDs and string-only wire IDs."""

import json
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path
from uuid import UUID

from protocol_identity_parity import consumer, run
from response_id_oracle import compile_oracle


def fixtures():
    values = [
        "", "_", "__", "_test", "msg_", "msg__", "legacy-id", "msg_input",
        "msg_input_", "msg_input_42", "msg_input_msg_input_42", "msg_input_猫",
        "id_☃", 'msg_"a\\b\n', "x\x00y", "🚀", " ", "item042", "item042_2",
    ]
    for value in values:
        yield ["server", value, ""]
        yield ["wire", json.dumps(value), ""]
        yield ["parse", json.dumps(value), ""]
        yield ["reserve", value, '"item042"']
        for prefix in ["", "msg", "msg_input"]:
            yield ["suffix", prefix, value]
    for n in [0, 1, 2**128 - 1, 0x01937C2B3D1678E1A46DA1A0C83E4139]:
        yield ["admitted", str(UUID(int=n)), ""]

    for salt, value in product(["", "item", "msg", "a_b", "猫"], [0, 42, 999, 1000, 2**64-1]):
        model = dict(salt=salt, ordinal=2**64-1, value=value)
        for kind in [salt, "msg", "reasoning", ""]:
            yield ["generated", kind, json.dumps(model)]

    model = dict(salt="item", ordinal=7, value=42)
    for name in ["item042", "msg_item042", "item_", "", "猫", "a_b"]:
        for extra in [{}, {"prefix": "msg", "suffix": "_1"}, {"prefix": "", "suffix": None}]:
            reservation = json.dumps({"id": name, "id_allocation": model | extra})
            yield ["parse", reservation, ""]
            yield ["wire", reservation, ""]
            for prefix, suffix in product(["", "_", "msg_", "f_g_", "猫_"], ["", "_", "_0", "__3", ".2", "x_1"]):
                yield ["reserve", prefix + name + suffix, reservation]
            for opaque in ["unrelated", "item0420_3", "a_猫_3", "msg_input_uuid"]:
                yield ["reserve", opaque, reservation]

    stored = dict(id="msg_item042", id_allocation=model)
    malformed = [None, True, 0, [], {}, [stored], {"id": "orphan"}, {"id_allocation": model},
                 stored | {"id": 42}, stored | {"id_allocation": None}]
    for key, value in [
        ("prefix", 1), ("suffix", False), ("salt", None), ("ordinal", -1),
        ("value", 2**64), ("value", 1.5), ("value", "42"), ("unknown", 3),
    ]:
        malformed.append(stored | {"id_allocation": model | {key: value}})
    for item in malformed + [stored | {"ignored": []}]:
        for op in ["parse", "wire"]:
            yield [op, json.dumps(item), ""]
    for raw in [
        "", '"a" true', '{"id":"a","id":"b","id_allocation":' + json.dumps(model) + "}",
        '{"id":"a","id_allocation":{"salt":"a","ordinal":0,"value":1,"value":2}}',
    ]:
        yield ["parse", raw, ""]


def reject_untyped_id(project, blood):
    # Before the compiler fix this message emitted a nested ID object verbatim.
    (project / "main.blood").write_text(r'''namespace response_id_probe
pub fn main() fails { std.json.Bad } {
    let id = std.json.decode<std.json.Value>(r#"{"id":"msg_item042","id_allocation":{}}"#)?
    let msg = codex_context_fragments.Message { role:"assistant",content:[],id:.Some(id) }
    let _ = codex_context_fragments.ResponseItem.Message(msg).to_json()
}
''')
    check = subprocess.run(
        [blood, "check"], cwd=project, text=True, capture_output=True, timeout=60
    )
    diagnostic = check.stdout + check.stderr
    if check.returncode == 0 or "expected `str`, found `std.json.Value`" not in diagnostic:
        raise AssertionError(("expected ID type mismatch", diagnostic))


def compare(stage, root, blood):
    cases = list(fixtures())
    oracle = compile_oracle(stage, root)
    probe = consumer(
        stage, blood, "response_id",
        direct=("codex_utils_model_facing_id", "codex_context_fragments"),
        transitive=("codex_utils_string",),
    )
    expected = run(oracle, "\n".join(map(json.dumps, cases)))
    actual = run(probe, json.dumps(cases))
    for case, want, got in zip(cases, expected, actual, strict=True):
        if want != got:
            raise AssertionError((case, want, got))
    reject_untyped_id(probe.parent, blood)
    print(f"Matched {len(cases)} Rust response ID cases, including {expected.count(None)} rejections; rejected untyped Message.id")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        compare(Path(tmp), *sys.argv[1:])
