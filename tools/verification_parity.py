"""Compare the Linux provider and SEC1 conversion in isolated Blood and Rust consumers."""

import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from verification_oracle import compile_oracle


def consumer(stage, blood):
    crate = Path("crates/codex_user_verification")
    shutil.copytree(crate, stage / crate, ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile(
        Path(__file__).with_name("verification_consumer.blood.in"), stage / "main.blood"
    )
    (stage / "package.blood").write_text(
        'Package { name:"verification_probe", entry:"verification_probe.main", '
        'deps:[Dep { name:"codex_user_verification", caps:[] }] }\n'
    )
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True, timeout=120)
    return stage / "probe"


def run(binary, *args, cases=()):
    return subprocess.check_output(
        [binary, *args], text=True, input="\n".join(cases), timeout=45
    ).splitlines()


def compare(stage, root, blood):
    oracle = compile_oracle(stage, root)
    probe = consumer(stage, blood)
    provider = run(oracle, "provider")
    assert len(provider) == 14 and provider == run(probe, "provider")
    pairs = run(oracle, "fixtures")
    assert len(pairs) == 64
    full = pairs[1]
    cases = pairs + [
        "", "00", full[:-2], full + "00", pairs[0][:-2],
        "06" + full[2:], "07" + full[2:], "04" + "00" * 64, "03" + "ff" * 32,
    ]
    rng = random.Random(742907)
    for prefix, size in [("02", 32), ("03", 32), ("04", 64)]:
        cases.extend(prefix + rng.randbytes(size).hex() for _ in range(16))
    expected = run(oracle, cases=cases)
    actual = run(probe, cases=cases)
    assert len(expected) == len(actual) == len(cases)
    assert expected[:64:2] == expected[1:64:2]
    assert all(row.startswith("ok ") for row in expected[:64])
    for case, want, got in zip(cases, expected, actual):
        if want != got:
            raise AssertionError((case, want, got))
    print(f"Matched {len(cases)} SEC1 inputs and {len(provider)} Linux provider results")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        compare(Path(tmp), *sys.argv[1:])
