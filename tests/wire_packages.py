"""Packaging invariants that the successful Serde round trips cannot exercise."""

import unittest
from pathlib import Path

from tools.wire_packages import catalog, render


def row(path, key="a"):
    return {
        "file": path,
        "name": "Event",
        "reference": key,
        "source": "pub struct Event {}",
    }


class Packages(unittest.TestCase):
    def test_fixtures_are_verified_but_not_published(self):
        rows = [row("demo/src/events.rs"), row("demo/src/events_tests.rs", "b")]
        refs = ["a\tEvent\t{}", "b\tEvent\t{}"]
        files, manifest, suite, _ = render(*catalog(rows, refs))
        self.assertIn(Path("crates/codex_wire_demo/m_events.blood"), files)
        self.assertNotIn("events_tests", suite)
        self.assertIn("codex_wire_demo", manifest)
        with self.assertRaises(ValueError):
            catalog(rows, refs[:1])

    def test_rejects_unmatched_reference(self):
        with self.assertRaises(ValueError):
            catalog([row("demo/src/x.rs")], ["a\tEvent\t{}", "b\tOther\t{}"])

    def test_rejects_ambiguous_output_paths(self):
        for first, second in [
            ("foo-bar/src/a.rs", "foo/bar/src/b.rs"),
            ("foo/src/a_b.rs", "foo/src/a/b.rs"),
            ("foo/src/a.rs", "foo/src/a.rs"),
        ]:
            with (
                self.subTest(first=first, second=second),
                self.assertRaises(ValueError),
            ):
                catalog(
                    [row(first), row(second, "b")], ["a\tEvent\t{}", "b\tEvent\t{}"]
                )


if __name__ == "__main__":
    unittest.main()
