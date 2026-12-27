"""Parse actual CLI stdout as TOML, preserving numeric types and signed zero."""

import json
import math
import subprocess
import tomllib
import unittest
from pathlib import Path


class ConfigToml(unittest.TestCase):
    def typed_equal(self, value, expected):
        self.assertIs(type(value), type(expected))
        self.assertEqual(value, expected)
        if isinstance(value, dict):
            for k, v in value.items():
                self.typed_equal(v, expected[k])
        elif isinstance(value, list):
            for v, e in zip(value, expected, strict=True):
                self.typed_equal(v, e)
        elif isinstance(value, float):
            self.assertEqual(math.copysign(1, value), math.copysign(1, expected))

    def test_rust(self):
        for raw, expected in json.loads(Path("tests/json_toml.json").read_text()):
            with self.subTest(raw=raw):
                output = subprocess.check_output(
                    ["./cib", "config-toml"], input=raw, text=True
                )
                self.typed_equal(tomllib.loads(output), expected)

    def test_invalid(self):
        for raw in [
            b"[]",
            b"3",
            b"{",
            b'{"x":"\xff"}',
            b'{"x":[1e400]}',
            b'{"a":true} []',
        ]:
            with self.subTest(raw=raw):
                p = subprocess.run(
                    ["./cib", "config-toml"],
                    input=raw,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual((p.returncode, p.stdout), (2, b""))


if __name__ == "__main__":
    unittest.main()
