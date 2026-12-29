"""Exercise native review with a real Git repository and an offline model."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from native import BINARY


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {
            "HOME": tmp.name,
            "PATH": tmp.name + os.pathsep + os.environ["PATH"],
            "CIB_CODEX": "/missing",
            "GIT_CONFIG_NOSYSTEM": "1",
            "CIB_HTTP_TRANSPORT": "curl",
        }
        self.git("init", "-q")
        self.file = self.root / "tracked"
        self.file.write_text("base\n")
        self.git("add", "tracked")
        self.commit()
        self.file.write_text("staged\n")
        self.git("add", "tracked")
        self.file.write_text("working\n")
        (self.root / "untracked").write_text("not included\n")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True)

    def commit(self):
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "fixture",
        )

    def cli(self, *args, code=0):
        result = subprocess.run(
            [BINARY, *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def test_scope(self):
        patch = self.cli("diff")
        self.assertIn("-base\n+working", patch)
        self.assertNotIn("not included", patch)
        self.assertIn("+staged", self.cli("diff", "--staged"))
        self.commit()
        self.assertIn("+staged", self.cli("diff", "--commit", "HEAD"))
        self.assertIn("-base\n+working", self.base_diff())
        self.assertIn("No tracked changes", self.cli("review", "--staged"))

    def base_diff(self):
        self.git("branch", "base", "HEAD^")
        return self.cli("diff", "--base", "base")

    def test_no_implicit_requests(self):
        for args in (
            (),
            ("--base", "--output=target"),
            ("--commit", "../x"),
            ("--uncommitted", "--staged"),
        ):
            self.assertEqual(self.cli("review", *args, code=2), "")
        self.assertFalse((self.root / "target").exists())
        self.assertEqual(self.cli("review", "--uncommitted", code=1), "")
        self.file.write_text("x" * 1048576)
        self.assertEqual(self.cli("diff", code=1), "")

    def test_request_and_terminal_safety(self):
        self.file.write_text("working\x1b[2J\n")
        self.assertNotIn("\x1b", self.cli("diff"))
        self.git("config", "diff.external", "false")
        curl = self.root / "curl"
        curl.write_text(r"""#!/usr/bin/env python3
import json, sys
data = json.load(sys.stdin)
assert not data["store"] and data["model"] == "review-test"
developer, user = data["input"]
assert developer["role"] == "developer" and "untrusted" in developer["content"]
assert user["role"] == "user" and "+working" in user["content"]
assert "not included" not in user["content"]
print("HTTP/2 200\r\n\r")
print(json.dumps({"output":[{"type":"message","content":[{"type":"output_text","text":"tracked:1 issue\x1b[2J"}]}]}))
""")
        curl.chmod(0o700)
        self.env["OPENAI_API_KEY"] = "test-fixture"
        self.assertEqual(
            self.cli("review", "-m", "review-test", "--uncommitted"),
            "tracked:1 issue\n",
        )


if __name__ == "__main__":
    unittest.main()
