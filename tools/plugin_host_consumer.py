"""Drive the public Blood plugin host against Blood and upstream Rust children."""

import ctypes
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

from package_consumer import build_consumer


def build(stage, blood, kind):
    folder = stage / kind
    folder.mkdir()
    return build_consumer(folder, blood, f"plugin_{kind}.blood.in", "codex_plugin_host", "codex_utils_pty")


def connected(probe, helper, mode, sock):
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(sock))
        listener.listen(1)
        listener.settimeout(6)
        cmd = [probe, mode, helper, sock]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
            try:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(6)
                    if mode != "drop":
                        pid, = struct.unpack("<I", connection.recv(4, socket.MSG_WAITALL))
                        assert pid > 1 and os.getpgid(pid) == pid
                    if mode != "timeout":
                        process.stdin.write(b"x")
                        process.stdin.flush()
                    assert connection.recv(1) == b""
                    assert process.wait(timeout=8) == 0, (cmd, process.returncode)
                    if mode != "drop":
                        assert not Path(f"/proc/{pid}").exists()
            finally:
                process.stdin.close()
                if process.poll() is None:
                    process.kill()
    sock.unlink()


def reap():
    # A killed plugin grandchild is orphaned. Reap locally, including in
    # containers whose PID 1 does not collect children.
    until = time.monotonic() + 3
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if not pid:
            assert time.monotonic() < until, "plugin descendant survived shutdown"
            time.sleep(0.01)


def lifecycle(stage, probe, helper):
    failing = stage / "failing-plugin-probe"
    unready = stage / "unready-plugin-probe"
    shutil.copyfile(helper, failing)
    shutil.copyfile(helper, unready)
    for path in (failing, unready):
        path.chmod(0o755)
    for mode, path in [
        ("cancelled", helper), ("startup", failing), ("crash", helper), ("roundtrip", helper)
    ]:
        subprocess.run([probe, mode, path], check=True, timeout=10)
        reap()
    connected(probe, helper, "drop", stage / "descendant.sock")
    reap()
    for mode in ("cancel", "timeout"):
        connected(probe, unready, mode, unready.with_suffix(".sock"))
        reap()


def malformed(stage, probe):
    # No runtime used by these fixtures except /bin/sh. Also assert that
    # startup clears the environment, preserves argv and changes directory.
    for mode, body in [
        ("oversize", r"\001\000\020\000"),
        ("incomplete", r"\020\000\000\000cut"),
        ("invalid", r"\003\000\000\000bad"),
    ]:
        helper = stage / mode
        helper.write_text(
            "#!/bin/sh\n"
            'test "$1" = --codex-ui-plugin-process || exit 10\n'
            'test -z "$CODEX_PLUGIN_PROBE" || exit 11\n'
            'test "$PWD" = "${0%/*}" || exit 12\n'
            f"printf '{body}'\n"
        )
        helper.chmod(0o755)
        subprocess.run([probe, mode, helper], timeout=8, check=True,
                       env={**os.environ, "CODEX_PLUGIN_PROBE": "should not reach child"})


def main(blood, source=None):
    if sys.platform != "linux":
        raise SystemExit("Linux required")
    # PR_SET_CHILD_SUBREAPER, scoped to this test process.
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0):
        raise OSError("cannot collect plugin grandchildren")
    with tempfile.TemporaryDirectory(prefix="cib-ph-") as directory:
        stage = Path(directory).resolve()
        probe = build(stage, blood, "exchange")
        helper = build(stage, blood, "fixture")
        malformed(stage, probe)
        lifecycle(stage, probe, helper)
        if source:
            target = Path(os.environ.get("PARITY_TARGET_DIR", stage / "target")).resolve()
            subprocess.run(
                ["cargo", "build", "--locked", "--offline", "-p", "codex-plugin-host",
                 "--bin", "codex-plugin-test-helper", "--target-dir", target],
                cwd=source, check=True,
            )
            lifecycle(stage, probe, target / "debug/codex-plugin-test-helper")
    print(f"Plugin host: 3 malformed handshakes, 7 lifecycle scenarios; Rust comparison: {bool(source)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
