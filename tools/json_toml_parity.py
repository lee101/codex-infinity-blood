"""Generate native conversion code and typed fixtures from the source checkout."""

import json
import os
import subprocess
import sys
from pathlib import Path

root, compiler = sys.argv[1:]
tool = Path("tools/json-toml").resolve()
ns = "codex_utils_json_to_toml"
code = subprocess.check_output([compiler, "package", root, ns.replace("_", "-"), ns])
env = {
    **os.environ,
    "CIB_JSON_TOML_RS": str(Path(root).resolve() / "utils/json-to-toml/src/lib.rs"),
    "CARGO_TARGET_DIR": str(tool / "target"),
    "RUSTUP_TOOLCHAIN": "1.99.1",
    "RUSTC_WRAPPER": "",
}
inputs = [
    "{}",
    '{"b":true,"f":false,"empty":null,"a":[],"o":{}}',
    '{"x":0,"x":1}',
    '{"tools":[{"enabled":true,"args":["x",2,null]},[],{},false]}',
    json.dumps(
        {
            "a.b": {
                "": "猫 🚀",
                'a"b': [chr(i) for i in range(32)] + [chr(127), "\\", "/"],
            }
        }
    ),
]
inputs.extend(
    '{"value":' + n + "}"
    for n in [
        "0",
        "-0",
        "-0.0",
        "1.0",
        "-42",
        "1e2",
        "1.25e-7",
        "5e-324",
        "-9223372036854775808",
        "9223372036854775807",
        "-9223372036854775809",
        "9223372036854775808",
        "18446744073709551615",
        "18446744073709551616",
    ]
)
answers = subprocess.check_output(
    ["cargo", "run", "--locked", "--quiet"],
    input="\n".join(inputs) + "\n",
    text=True,
    cwd=tool,
    env=env,
).splitlines()
fixtures = [
    (raw, json.loads(answer)) for raw, answer in zip(inputs, answers, strict=True)
]
(Path("crates") / ns / "lib.blood").write_bytes(code)
Path("tests/json_toml.json").write_text(json.dumps(fixtures, indent=2) + "\n")
