"""Check in-memory patch updates, including original line endings."""

import subprocess
import unittest
from pathlib import Path

binary = Path(__file__).resolve().parents[1] / "cib"


def preview(source, body):
    patch = "*** Begin Patch\n*** Update File: example\n" + body + "\n*** End Patch"
    return subprocess.run(
        [binary, "patch-preview", patch],
        input=source.encode(),
        capture_output=True,
        timeout=10,
        check=False,
    )


class Preview(unittest.TestCase):
    def test_update(self):
        for source, body, expected in [
            ("a\nb\n", "@@\n+last\n@@\n-a\n+A", "A\nb\nlast\n"),
            ("a", "@@\n+first\n@@\n a\n+second", "a\nfirst\nsecond\n"),
            ("a\r\nb", "@@ a\n+last\n@@\n-b\n+B", "a\r\nB\r\nlast\r\n"),
            ("a", "@@\n-a\n-\n+A\n+", "A\n"),
            ("a", "@@\n a\n \n+x", "a\n\nx\n"),
            ("old", "@@\n-old\n+new", "new\n"),
            ("a\r\nb\nc\r", "@@\n a\n-b\n+x\n c", "a\r\nx\r\nc\r"),
            ("a\nb\na\n", "@@\n-a\n+c\n*** End of File", "a\nb\nc\n"),
            ("a\nb\na\n", "@@ b\n-a\n+c", "a\nb\nc\n"),
            ("a\nb\nc", "-a\n+A\n@@\n-c\n+C", "A\nb\nC\n"),
            ("a\n", "@@\n-a\n+b\n ", "b\n"),
            ("a", "@@\n+b", "a\nb\n"),
            ("a", "@@\n-a", ""),
            (
                "  “test” — x  \nnext",
                '@@\n "test" - x\n-next\n+y',
                "  “test” — x  \ny\n",
            ),
        ]:
            with self.subTest(body=body):
                r = preview(source, body)
                self.assertEqual(
                    (r.returncode, r.stdout, r.stderr), (0, expected.encode(), b"")
                )

    def test_reject(self):
        for body in [
            "@@",
            "-missing",
            "🐈",
            "@@\n-a\n+b\n@@\n-missing",
            "*** Delete File: other",
            "-a\n*** Update File: other\n+b",
        ]:
            r = preview("a", body)
            self.assertEqual((r.returncode, r.stdout), (1, b""))


if __name__ == "__main__":
    unittest.main()
