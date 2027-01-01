"""Compile both sides of a native package comparison and feed identical inputs."""

import os
import sys
import tempfile
from pathlib import Path

from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def verify(name, package, cases, *, direct=(), extra=(), environments=({},), registry=()):
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases))
    if not rows:
        raise ValueError(f"No {name} parity inputs")
    with tempfile.TemporaryDirectory(prefix=name + "-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root, [package], Path(__file__).resolve().with_name(name + "_oracle.rs"), oracle,
            extra=("serde_json", *extra),
        )
        blood = build_consumer(
            stage / "client", compiler, name + "_consumer.blood.in",
            package.replace("-", "_"), *direct, registry=registry,
        )
        total = accepted = 0
        for i, overrides in enumerate(environments):
            # Give the probes synthetic inputs, never the developer's credentials.
            env = dict(HOME=str(stage), LANG="C", PATH=os.defpath, **overrides)
            failures, size, counts = compare_batch(oracle, blood, rows, env)
            if failures:
                for row, expected, result in failures[:4]:
                    print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
                raise ValueError(f"{name} env {i}: {len(failures)} of {size} checks differ")
            total += size
            accepted += sum(counts.values())
        if not accepted:
            raise ValueError(f"No {name} reference acceptances")
        print(f"{name}: {total} Rust comparisons, {accepted} accepted, {total-accepted} rejected")
