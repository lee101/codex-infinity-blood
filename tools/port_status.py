"""Publish workspace evidence without treating partial adapters as full ports."""

import argparse
import json
import re
import subprocess
from collections import Counter
from pathlib import Path


def revision(path):
    return subprocess.check_output(
        ["git", "-C", path, "rev-parse", "HEAD"], text=True
    ).strip()


def render(rows, rust, compiler):
    translated = {name for name, (status, _) in rows.items() if status == "candidate"}
    adapters, pending = [], []
    inventory = []
    blockers = Counter()
    for name, (status, detail) in sorted(rows.items()):
        directory = Path("crates", name.replace("-", "_"))
        if not directory.is_dir():
            directory = Path("bindings", directory.name)
        if directory.is_dir():
            link = f"[`{name}`]({directory}/)"
        else:
            link = f"`{name}`"
        if status == "candidate":
            if not (directory / "lib.blood").is_file():
                raise ValueError(f"Missing generated library for {name}")
            inventory.append(f"- {link}")
            continue
        if status != "unsupported":
            raise ValueError(f"Invalid status for {name}")
        if directory.is_dir():
            adapters.append(f"- {link}")
        reason = detail.split("unresolved dependencies: ", 1)
        if len(reason) == 2:
            deps = [
                d for d in reason[1].split(",") if d in rows and d not in translated
            ]
            blockers.update(set(deps))
            detail = ", ".join(deps) if deps else "External dependencies"
        else:
            detail = detail.replace("|", r"\|")
        pending.append(f"| {link} | {detail} |")
    top = sorted(blockers.items(), key=lambda item: (-item[1], item[0]))[:10]
    lines = [
        "# Cargo workspace port status",
        "",
        (
            f"**{len(translated)} of {len(rows)}** packages passed the standalone translation and link audit. "
            f"**{len(pending)}** still need work. A passing translation does not prove runtime equivalence."
        ),
        "",
        (
            f"Source: [Codex Infinity {rust[:10]}](https://github.com/lee101/codex-infinity/tree/{rust}/codex-rs) · "
            f"[rust2blood {compiler[:10]}](https://github.com/lee101/rust2blood/tree/{compiler})"
        ),
        "",
        (
            "Rebuild this snapshot with `make port-status`. The audit uses the OpenSSL adapter. "
            "It checks Cargo membership, portable sources, linking and a TLS runtime probe."
        ),
        "",
        "## Native components outside the translated set",
        "",
        "These packages expose selected behavior in Blood. They are still listed as pending below.",
        "",
        *adapters,
        "",
        (
            "Run [`make protocol-retry-parity`](tools/protocol_retry_parity.py) separately to compare "
            "HTTP error classification, retry advice and WebSocket fallback with Rust. "
            "Use [`make protocol-error-parity`](tools/protocol_error_parity.py) for provider "
            "message extraction and display. Neither implements request replay or a complete client."
        ),
        "",
        "## Most frequent unresolved workspace dependencies",
        "",
        "Counts show how many package reports name each dependency, not how many will pass once it is ported.",
        "",
        *(f"- `{name}`: {count}" for name, count in top),
        "",
        "## Passing translations",
        "",
        *inventory,
        "",
        "## Remaining packages",
        "",
        "The table lists direct workspace blockers where available. External dependencies are omitted when workspace blockers exist.",
        "",
        "| Cargo package | Blocker |",
        "| --- | --- |",
        *pending,
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("codex_rs", type=Path)
    parser.add_argument("compiler_repo", type=Path)
    args = parser.parse_args()
    raw = Path(".migration/standalone-packages.tsv").read_text().splitlines()
    metrics = json.loads(Path(".migration/standalone-probe.json").read_text())
    rows = {}
    for line in raw:
        status, name, detail = line.split("\t", 2)
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or name in rows:
            raise ValueError(f"Invalid or duplicate package {name}")
        rows[name] = (status, detail)
    count = sum(status == "candidate" for status, _ in rows.values())
    if not rows or metrics["packages"] != len(rows) or metrics["translated"] != count:
        raise ValueError("Workspace inventory and link probe disagree")
    report = render(rows, revision(args.codex_rs), revision(args.compiler_repo))
    Path("PORTS.md").write_text(report)


if __name__ == "__main__":
    main()
