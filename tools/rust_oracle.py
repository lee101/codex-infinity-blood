"""Build a reference program against the selected trusted workspace libraries."""

import itertools
import json
import subprocess
from pathlib import Path


def compile_oracle(root, packages, src, oracle):
    artifacts = subprocess.check_output(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--message-format=json",
            *itertools.chain.from_iterable(("-p", name) for name in packages),
        ],
        cwd=root,
    )
    libs = {}
    for line in artifacts.splitlines():
        event = json.loads(line)
        if event["reason"] == "compiler-artifact":
            for name in event["filenames"]:
                if name.endswith(".rlib"):
                    libs[event["target"]["name"]] = Path(name)

    cmd = [
        "rustc",
        "--edition=2024",
        src,
        "-o",
        oracle,
        "-L",
        f"dependency={libs['codex_protocol'].parent / 'deps'}",
    ]
    for package in packages:
        name = package.replace("-", "_")
        cmd += ["--extern", f"{name}={libs[name]}"]
    cmd += ["--extern", f"serde_json={libs['serde_json']}"]
    subprocess.run(cmd, cwd=root, check=True)
