"""Compare the native protocol's typed JSON contracts with the pinned Rust library."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from package_consumer import build_consumer
from rust_oracle import compile_oracle

SEEDS = Path(__file__).with_name("fixtures") / "protocol_wire.jsonl"
FS_DECODERS = {"Event", "EventMsg", "ModelProviderAuthInfo", "SessionConfiguredEvent", "TurnContextItem"}
REJECTED = "!"


def catalog():
    types = {}
    for line in SEEDS.read_text().splitlines():
        row = json.loads(line)
        name, target = row["blood"], row["rust"]
        if (
            not re.fullmatch("[A-Za-z][A-Za-z0-9_]*", name)
            or not re.fullmatch(r"(?:[a-z][a-z_0-9]*::)*[A-Z][A-Za-z0-9_]*", target)
            or name in types
            or not row["cases"]
        ):
            raise ValueError(f"invalid protocol fixture for {name}")
        types[name] = (target, row["cases"])
    if len(types) != 459 or not FS_DECODERS <= types.keys():
        raise ValueError("protocol fixture inventory changed")
    return types


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def mutations(value):
    yield value
    if isinstance(value, str):
        yield {value: None}
        yield {value: {}}
    if not isinstance(value, dict):
        return
    # Serde also accepts many named records as positional sequences.
    sequence = list(value.values())
    yield sequence
    yield sequence[:-1]
    yield [*sequence, "extra"]
    yield {**value, "__extra": 1}
    if len(value) == 1:
        key, payload = next(iter(value.items()))
        yield key
        if isinstance(payload, dict):
            yield {key: list(payload.values())}
    for key, field in value.items():
        yield {k: v for k, v in value.items() if k != key}
        for bad in (None, "", False, -1, {}, [], ["bad"]):
            if type(field) is not type(bad):
                yield {**value, key: bad}
        if type(field) in (float, int):
            for n in (0, 1 << 32, (1 << 64) - 1):
                yield {**value, key: n}
        elif isinstance(field, str):
            yield {**value, key: "Unicode \u03a9 \U0001f680\n"}


def inputs(types):
    for name, (_, seeds) in types.items():
        examples = [None, {}, False, True, 0, [], "", "__unknown", {"type": "__unknown"}]
        for seed in seeds:
            examples.extend(mutations(seed))
        for text in dict.fromkeys(map(compact, examples)):
            yield f"{name} {text}"


def rust_program(types):
    arms = "\n".join(
        f'            "{name}" => cycle::<codex_protocol::{path}>(data),'
        for name, (path, _) in types.items()
    )
    return r'''use std::io::BufRead;

fn cycle<T: serde::Serialize + serde::de::DeserializeOwned>(data: &str) -> String {
    serde_json::from_str::<T>(data)
        .ok()
        .and_then(|record| serde_json::to_string(&record).ok())
        .unwrap_or_else(|| "!".to_owned())
}

fn main() {
    for line in std::io::stdin().lock().lines() {
        let row = line.unwrap();
        let (name, data) = row.split_once(' ').unwrap();
        let output = match name {
''' + arms + r'''
            _ => panic!("uncatalogued record"),
        };
        println!("{output}");
    }
}
'''


def blood_program(types):
    arms = []
    for name in types:
        target = "codex_protocol." + name
        if name == "TurnInput":
            target += "<codex_protocol.UserInput>"
        if name in FS_DECODERS:
            call = (
                "{ let value = " + target + '.decode(data) catch { _ => { return "!" } }; '
                "std.json.encode(value) }"
            )
        else:
            call = f"cycle<{target}>(data)"
        arms.append(f'        "{name}" => {call},')
    return r'''namespace consumer

priv fn cycle<T:std.Json>(data:str) -> str {
    let value = std.json.decode<T>(data) catch { _ => { return "!" } }
    std.json.encode(value)
}

priv fn dispatch(name:str, data:str) -> str needs { std.sys.Fs } {
    match name {
''' + "\n".join(arms) + r'''
        _ => "uncatalogued record",
    }
}
pub fn main() needs { std.sys.Stdio, std.sys.Fs } fails { std.sys.IoError, std.Malformed } {
    let input = std.sys.Stdio.read_all_bytes(67108864)?.to_str()?
    for line in std.text.lines(input) {
        let pair = std.text.split_once(line," ") catch { _ => { continue } }
        std.sys.Stdio.write_out(dispatch(pair.before,pair.after))?
        std.sys.Stdio.write_out("\n")?
    }
}
'''


def equivalent(a, b):
    # True must not pass as 1. Map order, whitespace and decimal spelling are immaterial.
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(
            equivalent(value, b[key]) for key, value in a.items()
        )
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(map(equivalent, a, b))
    return a == b


def compare(types, rust, blood):
    rows = list(inputs(types))
    data = ("\n".join(rows) + "\n").encode()

    def run(exe):
        output = subprocess.check_output([exe], input=data, timeout=180)
        lines = output.decode().split("\n")
        if len(lines) != len(rows) + 1 or lines[-1]:
            raise ValueError(f"{exe} returned the wrong number of records")
        return lines[:-1]

    valid = set()
    accepted = 0
    failures = []
    for row, want, got in zip(rows, run(rust), run(blood), strict=True):
        if want != REJECTED:
            valid.add(row.split(" ", 1)[0])
            accepted += 1
        if REJECTED in (want, got):
            matched = want == got
        else:
            matched = equivalent(json.loads(want), json.loads(got))
        if not matched:
            failures.append((row, want, got))
    if failures:
        for row, want, got in failures[:10]:
            print(f"{row[:180]}\n  Rust: {want[:180]}\n  Blood: {got[:180]}", file=sys.stderr)
        raise ValueError(f"{len(failures)} of {len(rows)} protocol cases differ")
    if valid != types.keys():
        raise ValueError(f"no accepted fixture for {sorted(types.keys() - valid)}")
    print(
        f"Matched {len(rows)} Rust protocol cases across {len(types)} types: "
        f"{accepted} typed outputs, {len(rows)-accepted} rejections"
    )


def main(stage, root, compiler):
    types = catalog()
    src = stage / "oracle.rs"
    src.write_text(rust_program(types))
    rust = stage / "oracle"
    compile_oracle(root, ["codex-protocol"], src, rust, extra=("serde", "serde_json"))
    source = stage / "consumer.blood"
    source.write_text(blood_program(types))
    blood = build_consumer(stage / "consumer", compiler, source, "codex_protocol")
    compare(types, rust, blood)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="protocol-wire-") as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
