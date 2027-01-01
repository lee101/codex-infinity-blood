"""A compiler may split native code, but never select destination paths."""

import unittest

from tools.libraries import library_files


class LibraryUnits(unittest.TestCase):
    def test_source_round_trip(self):
        ordinary = "namespace demo\n\npub fn answer() -> u64 { 42 }\n"
        self.assertEqual(library_files("demo", ordinary, {}), {"lib.blood": ordinary})
        split = (
            "namespace demo\n// blood unit: lib.blood\n\npub fn answer() -> u64 { meaning() }\n"
            "// blood unit: internal.blood\n\npriv fn meaning() -> u64 { 42 }\n"
        )
        files = library_files("demo", split, {})
        self.assertEqual(list(files), ["lib.blood", "internal.blood"])
        self.assertEqual(files["internal.blood"], "namespace demo\n\npriv fn meaning() -> u64 { 42 }\n")
        self.assertEqual(files["lib.blood"], ordinary.replace("42", "meaning()"))

    def test_invalid_units(self):
        start = "namespace demo\n// blood unit: lib.blood\n\npub const X:u64 = 10\n"
        for name in ("lib.blood", "package.blood", "tests.blood", "dev_tests.blood",
                     "/tmp/file.blood", "../file.blood", "dir/file.blood", "abc.py", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                library_files("demo", start + f"// blood unit: {name}\n\npub const Y:u64 = 9\n", {})
        with self.assertRaises(ValueError):
            library_files("demo", start.replace("lib.blood", "part.blood"), {})
        with self.assertRaises(ValueError):
            library_files("demo", start.rstrip(), {})


if __name__ == "__main__":
    unittest.main()
