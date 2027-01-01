"""Compare protocol identity consumers against unmodified upstream Rust modules."""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path
from uuid import UUID


def compile_oracles(stage, root):
    project = Path(stage).resolve() / "protocol-rust"
    project.mkdir()
    root = Path(root).resolve()
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    for name in ["thread_id", "agent_path", "session_id", "context_window_id", "context_window_id_tests"]:
        shutil.copyfile(root / "protocol/src" / f"{name}.rs", project / f"{name}.rs")
    for name in ["thread_id", "agent_path", "window_id"]:
        source = Path(__file__).with_name(f"{name}_oracle.rs")
        shutil.copyfile(source, project / source.name)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    (project / "Cargo.toml").write_text("""[package]
name="protocol-oracles"
version="0.1.0"
edition="2024"
[[bin]]
name="agent-path-oracle"
path="agent_path_oracle.rs"
[[bin]]
name="thread-id-oracle"
path="thread_id_oracle.rs"
[[bin]]
name="window-id-oracle"
path="window_id_oracle.rs"
[dependencies]
codex-utils-model-facing-id={path=MODEL_FACING_PATH}
uuid={version="1",features=["v7"]}
schemars="0.8.22"
serde={version="1",features=["derive","rc"]}
serde_json={version="1.0.157",features=["raw_value"]}
ts-rs={version="11",features=["uuid-impl","serde-json-impl","no-serde-warnings"]}
[dev-dependencies]
pretty_assertions="1.4.1"
[profile.dev]
debug=0
""".replace("MODEL_FACING_PATH", json.dumps(str(root / "utils/model-facing-id"))))
    for action in ("test", "build"):
        subprocess.run(
            ["cargo", action, "--offline", "--quiet", "--target-dir", target],
            cwd=project,
            check=True,
            timeout=180,
        )
    return target / "debug"


def consumer(stage, blood, name, *, direct=(), transitive=()):
    stage = stage / name
    dependencies = ["codex_protocol", *direct]
    for package in sorted({"codex_utils_model_facing_id", *dependencies, *transitive}):
        crate = Path("crates", package)
        shutil.copytree(crate, stage / crate, ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile(
        Path(__file__).with_name(f"{name}_consumer.blood.in"), stage / "main.blood"
    )
    entries = ", ".join(f'Dep {{ name:"{dep}", caps:[] }}' for dep in dependencies)
    (stage / "package.blood").write_text(
        f'Package {{ name:"{name}_probe", entry:"{name}_probe.main", '
        f'deps:[{entries}] }}\n'
    )
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True, timeout=120)
    return stage / "probe"


def path_cases():
    names = ["", "a", "_", "09", "a_1", "root", "morpheus", ".", "..", "A", "a-b",
             "a b", "é", "猫", "\x00", "a\\b", "a\n"]
    refs = names + [f"{a}/{b}" for a, b in product(names, repeat=2)]
    absolute = ["/root", "/morpheus", "/rooted", "/morpheus/a", "/root/a/b"]
    absolute.extend("/root/" + ref for ref in refs)
    for path in absolute + names:
        yield ["parse", "/root", path]
        yield ["json", "/root", json.dumps(path)]
    for raw in ["null", "false", "123", "[]", "{}", '"/root" true', r'"\u002froot\/ab"']:
        yield ["json", "/root", raw]
    for base in ["/root", "/root/a_0", "/morpheus"]:
        for ref in refs + ["/root", "/morpheus", "/root/b", "/root/a/", "/other"]:
            yield ["join", base, ref]
            yield ["resolve", base, ref]


def run(binary, data):
    output = subprocess.check_output([binary], input=data, text=True, timeout=30)
    return [json.loads(line) for line in output.splitlines()]


def compare_paths(oracle, probe):
    cases = list(path_cases())
    expected = run(oracle, "\n".join(map(json.dumps, cases)))
    actual = run(probe, json.dumps(cases))
    for case, want, got in zip(cases, expected, actual, strict=True):
        if want != got:
            raise AssertionError((case, want, got))
    print(f"Matched {len(cases)} AgentPath results")


def id_cases():
    rng = random.Random(742907)
    cases = [None, {}, [], 0, True, "", "01937c2b3d1678e1a46da1a0c83e41é"]
    for value in [0, 1, 2**128 - 1] + [rng.getrandbits(128) for _ in range(32)]:
        u = UUID(int=value)
        raw = str(u)
        cases.extend([
            raw, raw.upper(), u.hex, u.hex.upper(), "{" + raw + "}", u.urn,
            "urn:uuid:" + raw.upper(), "URN:UUID:" + raw, "urn:uuid:" + u.hex,
            "{" + u.hex + "}", "{" + raw + "]", " " + raw, raw + "\n",
        ])
    for i in range(len(raw)):
        cases.extend([raw[:i] + "z" + raw[i + 1:], raw[:i] + raw[i + 1:]])
    return [json.dumps(case) for case in cases]


def compare_ids(oracle, probe):
    cases = id_cases()
    data = "\n".join(cases)

    def run(binary):
        return subprocess.check_output([binary], input=data, text=True, timeout=30).splitlines()

    expected = run(oracle)
    actual = run(probe)
    if len(expected) != len(cases) or len(actual) != len(cases):
        raise AssertionError((len(expected), len(actual), len(cases)))
    for case, want, got in zip(cases, expected, actual):
        if want != got:
            raise AssertionError((case, want, got))
    print(f"Matched {len(cases)} ThreadId cases ({expected.count('invalid')} rejected)")


def compare_windows(oracle, probe):
    cases = id_cases()
    for salt in ["window", "Window", "item", "", "猫"]:
        for n in [0, 42, 999, 1000, 2**64 - 1]:
            cases.append(json.dumps({"salt": salt, "ordinal": n, "value": n}))
    cases.extend([
        '"01937C2B3D1678E1A46DA1A0C83E4139"',
        '"urn:uuid:01937c2b-3d16-78e1-a46d-a1a0c83e4139"',
        '{"salt":"window","ordinal":1}',
        '{"salt":"window","ordinal":-1,"value":2}',
        '{"salt":"window","ordinal":1,"value":2,"unknown":true}',
        '{"salt":"window","ordinal":1,"value":2,"value":3}',
    ])
    data = "\n".join(cases)
    for case, want, got in zip(cases, run(oracle, data), run(probe, data), strict=True):
        if want != got:
            raise AssertionError((case, want, got))
    print(f"Matched {len(cases)} SessionId and ContextWindowId cases")


if __name__ == "__main__":
    root, blood = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        binaries = compile_oracles(stage, root)
        compare_paths(binaries / "agent-path-oracle", consumer(stage, blood, "agent_path"))
        compare_ids(binaries / "thread-id-oracle", consumer(stage, blood, "thread_id"))
        compare_windows(binaries / "window-id-oracle", consumer(stage, blood, "window_id"))
