# /// script
# requires-python = ">=3.10"
# dependencies = ["tiktoken==0.14.0"]
# ///
"""Measure the literal templates in the public catalog, without local overrides."""

import json
import subprocess
import sys

import tiktoken

revision = "4ec2de16db526d43d6f3487590b404b21714dd7d"
catalog = subprocess.check_output(
    ["git", "show", revision + ":codex-rs/models-manager/models.json"], cwd=sys.argv[1]
)
enc = tiktoken.get_encoding("o200k_base")
rows = json.loads(catalog)["models"]
templates = [m["model_messages"]["instructions_template"] for m in rows]
long = {s for s in templates if len(s.encode()) > 7}
stats = (
    f"models={len(rows)} distinct_long_templates={len(long)} "
    f"pooled_utf8_bytes={sum(len(t.encode()) for t in long)}\n"
)
totals = {}
for flags in [
    [],
    ["--no-personality"],
    ["--without-update-plan"],
    ["--no-personality", "--without-update-plan"],
]:
    counts = []
    for m, expected in zip(rows, templates):
        result = subprocess.run(
            ["./cib", "model-instructions", "--stats", *flags, m["slug"]],
            input=catalog,
            capture_output=True,
            check=True,
        )
        assert result.stderr.decode() == stats
        if not flags:
            assert result.stdout == expected.encode()
        counts.append(len(enc.encode_ordinary(result.stdout.decode())))
    totals[" ".join(flags) or "literal"] = dict(zip([m["slug"] for m in rows], counts))
print(
    json.dumps(
        dict(
            revision=revision,
            encoding=enc.name,
            stats=stats.strip(),
            unpooled_bytes=sum(len(t.encode()) for t in templates),
            tokens=totals,
        ),
        indent=2,
    )
)
