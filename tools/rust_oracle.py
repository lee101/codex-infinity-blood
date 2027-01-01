"""Build a reference program against the selected trusted workspace libraries."""

import itertools
import json
import subprocess
from pathlib import Path


def compile_oracle(root, packages, src, oracle, *, extra=("serde_json",)):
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
    paths = set()
    for line in artifacts.splitlines():
        event = json.loads(line)
        if event["reason"] != "compiler-artifact":
            continue
        files = [Path(name) for name in event["filenames"]]
        paths.update(path.parent for path in files if path.suffix in {".rlib", ".rmeta", ".so"})
        if any(path.suffix == ".rlib" for path in files):
            libs[event["target"]["name"]] = [
                path for path in files if path.suffix in {".rlib", ".rmeta"}
            ]

    cmd = [
        "rustc",
        "--edition=2024",
        src,
        "-o",
        oracle,
    ]
    # Support both target/debug/deps and Cargo's per-unit artifact directories.
    # With split metadata, rustc needs the .rmeta as well as the linkable .rlib.
    for path in sorted(paths):
        cmd += ["-L", f"dependency={path}"]
    for package in (*packages, *extra):
        name = package.replace("-", "_")
        for file in libs[name]:
            cmd += ["--extern", f"{name}={file}"]
    subprocess.run(cmd, cwd=root, check=True)
