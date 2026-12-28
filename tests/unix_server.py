"""One-shot native app-server tests over a private AF_UNIX socket."""

import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import unittest

from server import BINARY, INIT, request


class UnixServer(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "cib.sock"

    def command(self, directory):
        return [BINARY, "app-server", "--native", "--unix-once", directory]

    def start(self):
        self.proc = subprocess.Popen(
            self.command(self.folder), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={"HOME": str(self.folder), "CIB_CODEX": "/missing"},
        )
        self.addCleanup(self.stop)
        peer = socket.socket(socket.AF_UNIX)
        self.addCleanup(peer.close)
        peer.settimeout(5)
        for _ in range(250):
            if self.proc.poll() is not None:
                self.fail(self.proc.stderr.read())
            try:
                peer.connect(str(self.path))
                return peer
            except (FileNotFoundError, ConnectionRefusedError):
                time.sleep(0.02)
        self.fail("listener did not start")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.communicate(timeout=5)

    def test_fragmented_input_and_partial_eof(self):
        peer = self.start()
        init = request("initialize", INIT, "hello")
        peer.sendall(init[:4].encode())
        peer.sendall((init[4:] + "\r\n" + '{"method":"initialized"}\n').encode())
        peer.sendall(("!\n" + request("unavailable", key=2)).encode())
        peer.shutdown(socket.SHUT_WR)
        with peer.makefile("rb") as source:
            replies = [json.loads(line) for line in source]
        self.assertEqual(len(replies), 3)
        self.assertEqual(replies[0]["id"], "hello")
        self.assertEqual(replies[1]["error"]["code"], -32700)
        self.assertEqual(replies[2]["error"]["code"], -32601)
        self.assertEqual(self.proc.wait(timeout=5), 0)
        self.assertFalse(self.path.exists())

    def test_large_request_and_replaced_path(self):
        peer = self.start()
        key = "x" * 300000
        peer.sendall((request("initialize", INIT, key) + "\n").encode())
        with peer.makefile("rb") as source:
            self.assertEqual(json.loads(source.readline())["id"], key)
        self.path.unlink()
        self.path.write_text("replacement")
        peer.close()
        self.assertEqual(self.proc.wait(timeout=5), 0)
        self.assertEqual(self.path.read_text(), "replacement")

    def test_unsafe_directory_and_existing_file(self):
        self.folder.chmod(0o755)
        result = subprocess.run(self.command(self.folder), timeout=5, capture_output=True)
        self.assertGreater(result.returncode, 0)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o755)
        self.folder.chmod(0o700)
        self.path.write_text("existing")
        result = subprocess.run(self.command(self.folder), timeout=5, capture_output=True)
        self.assertGreater(result.returncode, 0)
        self.assertEqual(self.path.read_text(), "existing")

    def test_oversize_request(self):
        peer = self.start()
        peer.sendall(b"x" * (8388608 + 1))
        self.assertEqual(self.proc.wait(timeout=10), 2)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
