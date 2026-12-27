"""Check the native path command against a private disposable POSIX tree."""

import os
import subprocess
import tempfile
from pathlib import Path

binary = Path(__file__).resolve().parents[1] / "cib"
with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
    root = Path(tmp)
    env = {"HOME": tmp, "PATH": str(root), "CIB_CODEX": str(root / "missing-codex")}
    (root / "actual/child").mkdir(parents=True)
    (root / "mutable").symlink_to("actual/child")
    (root / "dangling").symlink_to("missing")

    def check(expected, *args, status=0):
        result = subprocess.run(
            [binary, "path", *args],
            cwd=root,
            env=env,
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        assert result.returncode == status and result.stdout == expected, (args, result)

    check(f"{root}/code\n", "resolve", "~///code")
    check("/base/~/code\n", "literal", "~/code", "/base")
    check("/base/file\n", "resolve", "d/../file", "/base")
    check("/x\n", "resolve", "/x", "/base")
    check("", "checked", "relative", status=1)
    check("", "resolve", "x", "relative", status=1)
    check("", "literal", "x", status=2)
    check("", "bad", "x", status=2)
    check(f"{root.resolve()}/actual/child\n", "canonical", root / "mutable")
    check(f"{root}/mutable\n", "existing", root / "mutable")
    check(f"{root}/mutable/absent\n", "logical", root / "mutable/absent")
    check("", "existing", root / "mutable/absent", status=1)
    check("", "canonical", root / "dangling", status=1)
    check(f"{root.resolve()}/mutable/absent\n", "aliases", root / "mutable/absent")
    vanished = root / "removed"
    vanished.mkdir()
    result = subprocess.run(
        [binary, "path", "resolve", "/tmp/foo/../bar"],
        cwd=vanished,
        env=env,
        preexec_fn=lambda: os.rmdir(vanished),
        capture_output=True,
        timeout=5,
        check=True,
    )
    assert result.stdout == b"/tmp/bar\n"
print(
    "Native paths passed with symlinks, missing leaves and a removed working directory"
)
