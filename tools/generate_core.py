"""Generate the core helper fragment using only Blood and the Rust source tree."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def generate_core(root, destination):
    bootstrap = Path(os.environ.get("R2B_BOOTSTRAP", "../rust2blood/bootstrap"))
    with tempfile.TemporaryDirectory() as tmp:
        compiler = Path(tmp) / "r2b"
        subprocess.run(
            [os.environ.get("BLOOD", "blood"), "build", "-o", compiler],
            cwd=bootstrap,
            check=True,
        )
        # These four functions live in the separate codex_utils_string library.
        selection = Path(tmp) / "selected.tsv"
        rows = Path("port.tsv").read_text().splitlines()
        selection.write_text(
            "\n".join(row for row in rows if not row.startswith("utils/string/src/truncate.rs\t"))
        )
        result = subprocess.run(
            [compiler, "port", root, selection, "codex_infinity_blood"],
            env={"PATH": tmp},
            stdout=subprocess.PIPE,
            check=True,
        )
        destination.write_bytes(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    out = Path("generated.blood")
    with tempfile.TemporaryDirectory(dir=".") as tmp:
        candidate = Path(tmp) / out.name
        generate_core(args.root, candidate)
        if out.is_file() and candidate.read_bytes() == out.read_bytes():
            print("generated.blood matches Blood bootstrap output")
        elif args.check:
            raise SystemExit("generated.blood is stale; run make generate-core")
        else:
            candidate.replace(out)


if __name__ == "__main__":
    main()
