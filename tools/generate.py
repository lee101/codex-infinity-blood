"""Only replace generated.blood after the entire manifest succeeds."""

import pathlib
import subprocess
import sys
import tempfile

out = pathlib.Path("generated.blood")
with tempfile.TemporaryDirectory(dir=".") as stage:
    tmp = pathlib.Path(stage) / out.name
    with tmp.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "port", sys.argv[1], "port.tsv", "codex_infinity_blood"],
            stdout=sink,
            check=True,
        )
    tmp.replace(out)
