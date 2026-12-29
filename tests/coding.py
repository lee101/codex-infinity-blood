"""Drive the installed-style native coding UI through a PTY, with no network."""

import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

from native import BINARY, CURL


class Coding(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b = (self.root / name for name in ("private-a", "private-b"))
        self.a.write_text("old\n")
        self.b.write_text("second\n")
        curl = self.root / "curl"
        curl.write_text(CURL)
        curl.chmod(0o700)
        self.env = {
            "TERM": "xterm-256color",
            "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
            "CIB_CODEX": "/missing/backend",
            "CIB_HTTP_TRANSPORT": "curl",
            "OPENAI_API_KEY": "test-fixture",
        }

    def start(self, model="selected-good", rows=24, names=("private-a", "private-b"), short=False):
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, slave)
        self.slave = slave
        self.saved = termios.tcgetattr(slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, 90, 0, 0))
        args = [BINARY] if short else [BINARY, "tui"]
        args.extend(["-m", model])
        for name in names:
            args.extend(["--file", name])
        self.proc = subprocess.Popen(
            args, cwd=self.root, stdin=slave, stdout=slave, stderr=slave, env=self.env
        )
        self.addCleanup(self.stop)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)

    def frame(self, command=None, marker=b"\x1b[?2004h> "):
        if command is not None:
            os.write(self.master, command.encode() + b"\n")
        data = bytearray()
        deadline = time.monotonic() + 10
        while marker not in data:
            timeout = deadline - time.monotonic()
            if timeout <= 0 or not select.select([self.master], [], [], timeout)[0]:
                self.fail(f"waiting for {marker!r}: {data!r}")
            data.extend(os.read(self.master, 16384))
        return bytes(data)

    def quit(self):
        self.frame("/quit", b"\x1b[?1049l")
        self.assertEqual(self.proc.wait(timeout=5), 0)
        self.assertEqual(termios.tcgetattr(self.slave), self.saved)

    def edit(self):
        self.assertIn(b"\x1b[?1049h", self.frame())
        preview = self.frame("/edit update the selected files")
        self.assertIn(b'- "old"', preview)
        self.assertIn(b'+ "new"', preview)
        self.assertIn(b'+ "changed"', preview)
        self.assertEqual(self.a.read_text(), "old\n")
        self.assertEqual(self.b.read_text(), "second\n")
        return re.search(rb"/apply [0-9]{6}", preview)[0].decode()

    def test_apply_only_after_approval(self):
        self.start()
        approve = self.edit()
        self.assertIn(b"Review the changes", self.frame("/apply"))
        self.assertEqual(self.a.read_text(), "old\n")
        self.assertIn(b"Edits applied", self.frame(approve))
        self.assertEqual(self.a.read_text(), "new\n")
        self.assertEqual(self.b.read_text(), "changed\n")
        self.quit()

    def test_external_change_invalidates_entire_review(self):
        self.start()
        approve = self.edit()
        self.b.write_text("outside\n")
        self.assertIn(b"No changes written", self.frame(approve))
        self.assertEqual(self.a.read_text(), "old\n")
        self.assertEqual(self.b.read_text(), "outside\n")
        self.quit()

    def test_paged_review_and_discard(self):
        self.start(rows=7)
        self.frame()
        first = self.frame("/edit update")
        self.assertNotIn(b"/apply", first)
        self.assertIn(b"/next", first)
        last = self.frame("/next")
        self.assertIn(b"/apply", last)
        self.assertIn(b"private-a", self.frame("/back"))
        self.assertIn(b"Discarded", self.frame("/discard"))
        self.quit()
        self.assertEqual(self.a.read_text(), "old\n")

    def test_model_cannot_select_another_file(self):
        self.start(model="selected-escape")
        self.frame()
        self.assertIn(b"No valid edit", self.frame("/edit update"))
        self.quit()
        self.assertFalse((self.root / "private-c").exists())
        self.assertEqual(self.a.read_text(), "old\n")

    def test_read_tool_without_backend(self):
        self.a.write_text("private-first-line\n猫\nlast\n")
        self.start(model="file-success", names=(self.a.name,), short=True)
        self.frame()
        response = self.frame("check line two")
        self.assertIn(b"assistant  line two verified", response)
        self.assertNotIn(b"private-first-line", response)
        os.write(self.master, b"draft\x1b[A")
        self.assertIn(b"check line two", self.frame(marker=b"check line two"))
        os.write(self.master, b"\x1b[B")
        self.assertIn(b"draft", self.frame(marker=b"draft"))
        os.write(self.master, b"\x15")
        self.assertNotIn(b"line two verified", self.frame("/clear"))
        self.quit()

    def test_keyboard_and_bracketed_paste(self):
        self.start()
        self.frame()
        # Delete one composed grapheme, insert in the middle, then submit.
        self.assertIn(b"private-a", self.frame("/flese\u0301\x7f\x1b[D\x1b[D\x1b[Di"))
        os.write(self.master, b"\x1b[200~/quit\n/edit update\x1b[201~")
        pasted = self.frame(marker=b"/quit /edit update")
        self.assertNotIn(b"Review ", pasted)
        os.write(self.master, b"\x03")
        self.frame(marker=b"\x1b[2K> ")
        os.write(self.master, b"\x04")
        self.frame(marker=b"\x1b[?1049l")
        self.assertEqual(self.proc.wait(timeout=5), 0)
        self.assertEqual(termios.tcgetattr(self.slave), self.saved)
        self.assertEqual(self.a.read_text(), "old\n")

    def test_resize_invalidates_approval(self):
        self.start()
        approve = self.edit()
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 12, 70, 0, 0))
        self.assertIn(b"Review discarded", self.frame(approve))
        self.quit()
        self.assertEqual(self.a.read_text(), "old\n")

    def test_quit_never_commits(self):
        self.start()
        self.edit()
        self.quit()
        self.assertEqual(self.a.read_text(), "old\n")

    def test_symlink_and_piped_approval_rejected(self):
        self.a.unlink()
        self.a.symlink_to(self.b)
        self.start()
        self.assertIn(b"regular UTF-8", self.frame(marker=b"regular UTF-8"))
        self.assertEqual(self.proc.wait(timeout=5), 2)
        result = subprocess.run(
            [BINARY, "tui", "--file", self.b.name], cwd=self.root, env=self.env,
            input=b"/edit update\n/apply\n", capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"interactive terminal", result.stderr)


if __name__ == "__main__":
    unittest.main()
