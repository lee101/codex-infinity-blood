"""Exercise native multi-file patching only inside disposable directories."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

BINARY = Path(__file__).resolve().parents[1] / "cib"


class Patch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "work"
        self.root.mkdir()
        self.file = self.root / "original"
        self.file.write_bytes(b"one\r\ntwo\nthree")
        self.file.chmod(0o750)

    def patch(self, body, *args, code=0, wrapper=False):
        data = "*** Begin Patch\n" + (body + "\n" if body else "") + "*** End Patch\n"
        if wrapper:
            data = "<<'EOF'\n" + data + "EOF\n"
        result = subprocess.run(
            [BINARY, "apply-patch", *args],
            cwd=self.root,
            input=data.encode(),
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(result.returncode, code, (body, result))
        return result

    def test_empty_agent_result(self):
        result = self.patch("", "--check", code=1)
        self.assertIn(b"empty patch", result.stderr)
        self.assertEqual(self.file.read_bytes(), b"one\r\ntwo\nthree")

    def test_mixed(self):
        body = """*** Update File: original
*** Move to: sub/猫
@@
 one
-two
+two!
 three
*** Add File: nested/fresh
+hello
*** Delete File: obsolete"""
        obsolete = self.root / "obsolete"
        obsolete.touch()
        self.assertEqual(self.patch(body, "--check").stdout, b"Checked 3 edits\n")
        self.assertEqual(set(self.root.iterdir()), {self.file, obsolete})
        self.assertEqual(self.patch(body, wrapper=True).stdout, b"Applied 3 edits\n")
        self.assertFalse(obsolete.exists())
        self.assertFalse(self.file.exists())
        self.assertEqual((self.root / "sub/猫").stat().st_mode & 0o777, 0o750)
        self.assertEqual(
            (self.root / "sub/猫").read_bytes(), b"one\r\ntwo!\r\nthree\r\n"
        )
        self.assertEqual((self.root / "nested/fresh").read_bytes(), b"hello\n")

    def test_sequential(self):
        self.patch("""*** Add File: empty
*** Update File: empty
+hello
*** Update File: original
-one
+first
*** Update File: original
-first
+FIRST""")
        self.assertEqual(self.file.read_bytes(), b"FIRST\r\ntwo\nthree\r\n")
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o750)
        self.assertEqual((self.root / "empty").read_bytes(), b"hello\n")

    def test_preflight(self):
        for bad in [
            "*** Delete File: absent",
            "*** Update File: original\n@@\n-missing",
            "*** Add File: original\n+oops",
            "*** Add File: a\n+x\n*** Add File: a/b\n+y",
            "*** Update File: original\n@@\n@@\n+x",
            "*** Update File: original\n@@\n+x\n*** End of File\n+bad",
            "*** Add File: foo\n+bad\x00file",
        ]:
            self.patch("*** Add File: sub/new\n+hello\n" + bad, code=1)
            self.assertEqual(list(self.root.iterdir()), [self.file])
            self.assertEqual(self.file.read_bytes(), b"one\r\ntwo\nthree")

    def test_paths(self):
        outside = self.root.parent / "victim"
        outside.write_text("private")
        (self.root / "link").symlink_to(outside)
        (self.root / "dir").symlink_to(self.root.parent)
        os.link(outside, self.root / "hard")
        os.mkfifo(self.root / "pipe")
        (self.root / "binary").write_bytes(b"\xff")
        for name in [
            "../victim",
            str(outside),
            "link",
            "hard",
            "dir/victim",
            "pipe",
            "binary",
        ]:
            self.patch("*** Delete File: " + name, code=1)
        for name in ["dir/fresh", "new/../../escaped", ".git/config", "x//y", "./name"]:
            self.patch("*** Add File: " + name + "\n+hello", code=1)
        self.assertEqual(outside.read_text(), "private")
        self.assertFalse((outside.parent / "fresh").exists())
        self.assertFalse((self.root / "new").exists())

    def test_environment_and_collision(self):
        for remote in ["", "remote", "remote\n*** Environment ID: other"]:
            self.patch(
                f"*** Environment ID: {remote}\n*** Delete File: original", code=1
            )
        target = self.root / "destination"
        target.write_text("keep")
        self.patch(
            "*** Update File: original\n*** Move to: destination\n-one\n+first", code=1
        )
        self.assertEqual(target.read_text(), "keep")
        self.assertTrue(self.file.exists())


if __name__ == "__main__":
    unittest.main()
