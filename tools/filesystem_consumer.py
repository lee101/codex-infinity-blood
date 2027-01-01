"""Exercise real filesystem events, contention, and atomic helper replacement."""

import fcntl
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from package_consumer import build_consumer


def run(probe, stage):
    workspace = stage / "work"
    (workspace / "staging").mkdir(parents=True)
    (stage / "link").symlink_to(workspace, target_is_directory=True)
    subprocess.run([probe, stage], cwd=stage, timeout=10, check=True)
    source = stage / "setup"
    source.write_bytes(bytes(range(256)) * 512)
    (stage / "runner").write_bytes(b"runner")
    args = dict(cwd=stage, env={"LOCALAPPDATA": stage})
    command = [probe, "stage"]
    lock = stage / "codex-windows-sandbox-integration-test.lock"
    with lock.open("wb") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with subprocess.Popen(command, **args) as competing:
            try:
                competing.wait(timeout=0.12)
            except subprocess.TimeoutExpired:
                pass
            else:
                raise AssertionError("did not honor the existing account lock")
            finally:
                fcntl.flock(held, fcntl.LOCK_UN)
            assert competing.wait(timeout=5) == 0
    dest = stage / "resources/codex-windows-sandbox-setup.exe"
    assert dest.read_bytes() == source.read_bytes()
    assert (dest.parent / "codex-command-runner.exe").read_bytes() == b"runner"
    initial = dest.stat()
    subprocess.run(command, **args, timeout=5, check=True)
    assert os.path.samestat(initial, dest.stat())
    assert initial.st_mtime_ns == dest.stat().st_mtime_ns
    source.write_bytes(source.read_bytes()[:-1] + b"x")
    dest.with_suffix(".staging").write_bytes(b"interrupted install")
    with subprocess.Popen(command, **args) as first, subprocess.Popen(command, **args) as second:
        assert first.wait(timeout=5) == second.wait(timeout=5) == 0
    assert dest.read_bytes() == source.read_bytes()
    assert not dest.with_suffix(".staging").exists()
    assert lock.is_file()
    print("Native watches, staging exclusion, fallback, alias, lock and replacement passed")


def main(blood):
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        exe = build_consumer(stage, blood, "filesystem_exchange.blood.in",
                             "codex_file_watcher", "codex_windows_sandbox_test_support")
        run(exe, stage)


if __name__ == "__main__":
    main(sys.argv[1])
