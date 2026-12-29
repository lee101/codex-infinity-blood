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
        if model:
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

    def test_bare_tui_edit_roundtrip(self):
        self.env["OPENAI_MODEL"] = "selected-good"
        self.start(model=None, names=(), short=True)
        self.assertIn(b"/files", self.frame())
        self.assertIn(b"files: 1", self.frame("/add private-a"))
        self.assertIn(b"Cannot add", self.frame("/add private-a"))
        self.assertIn(b"files: 2", self.frame("/add private-b"))
        preview = self.frame("/edit update the selected files")
        approve = re.search(rb"/apply [0-9]{6}", preview)[0].decode()
        self.assertIn(b"Review the changes", self.frame("/chat"))
        self.assertIn(b"Review the changes", self.frame("/drop 1"))
        self.assertEqual(self.a.read_text(), "old\n")
        self.assertIn(b"Edits applied", self.frame(approve))
        self.assertEqual(self.a.read_text(), "new\n")
        self.assertEqual(self.b.read_text(), "changed\n")
        self.assertIn(b"/plan", self.frame("/chat"))
        self.assertIn(b"No files", self.frame("/files"))
        self.quit()

    def test_review_uses_preview_not_new_worktree_contents(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, env={**self.env, "HOME": str(self.root)},
                           check=True, timeout=10)

        git("init", "-q")
        git("add", self.a.name)
        git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
        self.a.write_text("previewed\n")
        self.env["OPENAI_MODEL"] = "turns"
        self.start(model=None, names=(), short=True)
        self.frame()
        self.assertIn(b"Preview with /diff", self.frame("/review"))
        self.assertIn(b"+previewed", self.frame("/diff"))
        self.a.write_text("later\n")
        (self.root / "curl").write_text(
            "#!/usr/bin/env python3\n"
            "import json,sys\n"
            "data=json.load(sys.stdin)\n"
            "assert '+previewed' in data['input'][-1]['content']\n"
            "assert 'later' not in str(data)\n"
            "print('HTTP/2 200\\r\\n\\r')\n"
            "print(json.dumps({'output':[{'type':'message','content':["
            "{'type':'output_text','text':'checked snapshot'}]}]}))\n"
        )
        self.assertIn(b"checked snapshot", self.frame("/review"))
        self.assertIn(b"Preview with /diff", self.frame("/review"))
        self.assertIn(b"+later", self.frame("/diff"))
        self.frame("/close")
        self.assertIn(b"Preview with /diff", self.frame("/review"))
        self.quit()

    def test_offline_workspace(self):
        self.env.pop("OPENAI_API_KEY")
        self.env["PATH"] = "/nonexistent"
        self.b.write_text("visible\x1b[2J\n" + "line\n" * 32 + "last\n")
        (self.root / "link").symlink_to(self.b)
        self.start(model=None, names=(), short=True, rows=8)
        self.frame()
        self.assertIn(b"Cannot add", self.frame("/add link"))
        self.assertIn(b"Cannot add", self.frame("/add ../outside"))
        self.frame("/add private-a")
        self.frame("/add private-b")
        self.assertIn(b"2:34: last", self.frame("/find last"))
        self.assertIn(b"private-b", self.frame("/files"))
        page = self.frame("/view 2")
        self.assertIn(b"2:1: visible", page)
        self.assertNotIn(b"visible\x1b", page)
        self.assertIn(b"2:6: line", self.frame("/next"))
        self.assertIn(b"2:1: visible", self.frame("/back"))
        self.frame("/close")
        self.assertIn(b"Offline", self.frame("/edit replace"))
        self.frame("/drop 1")
        self.assertIn(b"1:34: last", self.frame("/find last"))
        self.assertIn(b"Use /drop", self.frame("/drop 2"))
        self.frame("/drop 1")
        self.assertIn(b"No files", self.frame("hello"))
        self.assertIn(b"offline:", self.frame("/chat"))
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
