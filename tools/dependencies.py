"""Report paths from codex-cli to build and normal dependencies on this host."""

import json
import subprocess
import sys
from collections import defaultdict, deque
from pathlib import Path


def closure(metadata, package):
    members = set(metadata["workspace_members"])
    packages = {p["id"]: p for p in metadata["packages"]}
    nodes = {n["id"]: n for n in metadata["resolve"]["nodes"]}
    roots = [k for k in members if packages[k]["name"] == package]
    if len(roots) != 1:
        raise ValueError(f"Missing or ambiguous workspace root {package}")
    start = roots[0]
    paths = {start: [package]}
    consumers = defaultdict(set)
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for dep in sorted(nodes[current]["deps"], key=lambda d: d["pkg"]):
            if not any(edge["kind"] in (None, "build") for edge in dep["dep_kinds"]):
                continue
            child = dep["pkg"]
            if current in members:
                consumers[child].add(packages[current]["name"])
            if child not in paths:
                paths[child] = paths[current] + [packages[child]["name"]]
                queue.append(child)
    return sorted(
        [
            {
                "package": packages[key]["name"],
                "version": packages[key]["version"],
                "workspace": key in members,
                "path": path,
                "consumers": sorted(consumers[key]),
            }
            for key, path in paths.items()
        ],
        key=lambda row: (
            not row["workspace"],
            -len(row["consumers"]),
            row["package"],
            row["version"],
        ),
    )


def main(root, package):
    target = subprocess.check_output(
        ["rustc", "--print", "host-tuple"], cwd=root, text=True
    ).strip()
    metadata = json.loads(
        subprocess.check_output(
            [
                "cargo",
                "metadata",
                "--format-version",
                "1",
                "--locked",
                "--offline",
                "--filter-platform",
                target,
            ],
            cwd=root,
        )
    )
    rows = closure(metadata, package)
    members = [r for r in rows if r["workspace"]]
    external = [r for r in rows if not r["workspace"] and r["consumers"]]
    report = Path(".migration/dependencies.json")
    report.parent.mkdir(exist_ok=True)
    report.write_text(
        json.dumps({"root": package, "target": target, "packages": rows}, indent=2)
        + "\n"
    )
    print(
        f"{package} ({target}) reaches {len(members)} members, {len(rows)} packages overall"
    )
    print(f"{len(external)} external packages directly referenced from the workspace")
    for row in external[:10]:
        print(
            f"{row['package']} {row['version']} used by {len(row['consumers'])} workspace packages"
        )


if __name__ == "__main__":
    main(*sys.argv[1:])
