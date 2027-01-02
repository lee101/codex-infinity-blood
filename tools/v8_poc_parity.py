"""Compare codex-v8-poc public contract (Bazel target, V8 version, sandbox flag) against Rust."""

import os
import sys
import tempfile
from pathlib import Path

from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def cases():
    yield "bazel_target", None
    yield "embedded_v8_version", None
    yield "linked_v8_has_sandbox", None
    yield "all", None


if __name__ == "__main__":
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="v8_poc-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-v8-poc"],
            Path(__file__).resolve().with_name("v8_poc_oracle.rs"),
            oracle,
            extra=(),
        )
        blood = build_consumer(
            stage / "client", compiler, "v8_poc_consumer.blood.in", "codex_v8_poc"
        )
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:4]:
                print(
                    f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}",
                    file=sys.stderr,
                )
            raise ValueError(f"v8_poc: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(
            f"v8_poc: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected"
        )
