#!/usr/bin/env python3
"""Scaffold open-source metadata (README.md, LICENSE, NOTICE, package.blood) for
every ported Blood subdependency and optionally publish each subdependency as a
standalone public GitHub repository under `lee101/blood-<cargo-name>`."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER = "lee101"
UPSTREAM_REV = "d4f8414efa2653d7976e0537cb85b5cf4fedd408"
UPSTREAM_URL = f"https://github.com/lee101/codex-infinity/tree/{UPSTREAM_REV}/codex-rs"


def parse_manifest(path: Path) -> dict:
    text = path.read_text()
    name = re.search(r'name:\s*"([^"]+)"', text)
    version = re.search(r'version:\s*"([^"]+)"', text)
    deps = re.findall(r'Dep\s*\{\s*name:\s*"([^"]+)"', text)
    return {
        "name": name.group(1) if name else path.parent.name,
        "version": version.group(1) if version else "0.1.0",
        "deps": deps,
    }


def count_symbols(directory: Path) -> tuple[int, int, int, int]:
    pub_types = 0
    pub_fns = 0
    tests = 0
    loc = 0
    for bf in sorted(directory.glob("*.blood")):
        if bf.name == "package.blood":
            continue
        text = bf.read_text()
        lines = text.splitlines()
        loc += len(lines)
        for line in lines:
            s = line.strip()
            if re.match(r"^pub\s+(struct|enum|type|service|interface)\b", s):
                pub_types += 1
            elif re.match(r"^pub\s+fn\b", s):
                pub_fns += 1
            elif re.match(r'^test\s+"', s):
                tests += 1
    return pub_types, pub_fns, tests, loc


BLOOD_REGISTRY_DEPS = {"http", "image", "tls", "tls.io"}


def format_dep_link(dep: str) -> str:
    if dep in BLOOD_REGISTRY_DEPS:
        return f"- `{dep}` (Blood registry package)"
    return f"- `{dep}` (`https://github.com/{OWNER}/blood-{dep.replace('_', '-')}`)"


def crate_readme(ns: str, cargo_name: str, is_binding: bool, info: dict, stats: tuple[int, int, int, int]) -> str:
    pub_types, pub_fns, tests, loc = stats
    deps_md = (
        "\n".join(format_dep_link(d) for d in info["deps"])
        if info["deps"]
        else "- None (pure Blood `std`)"
    )
    kind = "native FFI/ABI binding" if is_binding else "native Blood library"
    workspace_note = (
        "Standalone workspace included (`workspace.blood`); run directly from this repository:"
        if not info["deps"]
        else f"This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/{OWNER}/codex-infinity-blood) (`blood test {ns}`):"
    )
    return f"""# {ns} (`blood-{cargo_name}`)

Open-source {kind} port of Rust [`{cargo_name}`]({UPSTREAM_URL}) from [Codex Infinity](https://github.com/{OWNER}/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/{OWNER}/codex-infinity-blood) and [`rust2blood`](https://github.com/{OWNER}/rust2blood).

## Summary

- **Blood package**: `{ns}` (`{info['version']}`)
- **Upstream Cargo crate**: `{cargo_name}` (`0.180.0-infinity.1`, pinned at `{UPSTREAM_REV[:10]}`)
- **Public API**: {pub_types} public types/services, {pub_fns} public functions ({loc} lines of Blood)
- **Unit tests**: {tests} Blood `test` blocks

## Dependencies

{deps_md}

## Check & Test

{workspace_note}

```sh
blood check
blood test {ns}
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
"""


def ensure_binding_manifests():
    bwrap_manifest = ROOT / "bindings/codex_bwrap/package.blood"
    bwrap_manifest.write_text(
        'Package {\n    name: "codex_bwrap"\n    version: "0.1.0"\n    ffi: Ffi { symbols: ["bwrap_main"] }\n}\n'
    )
    rustls_manifest = ROOT / "bindings/codex_utils_rustls_provider/package.blood"
    rustls_manifest.write_text(
        'Package {\n    name: "codex_utils_rustls_provider"\n    version: "0.1.0"\n    ffi: Ffi { symbols: ["r2b_openssl_*", "r2b_rustls_*"] }\n}\n'
    )


def discover_subdeps() -> list[tuple[Path, str, str, bool]]:
    out = []
    for base, is_binding in [("crates", False), ("bindings", True)]:
        for d in sorted((ROOT / base).iterdir()):
            if d.is_dir() and (d / "lib.blood").exists():
                ns = d.name
                cargo_name = ns.replace("_", "-")
                out.append((d, ns, cargo_name, is_binding))
    return out


def scaffold() -> list[dict]:
    ensure_binding_manifests()
    license_text = (ROOT / "LICENSE").read_text()
    notice_text = (ROOT / "NOTICE").read_text()
    records = []
    for d, ns, cargo_name, is_binding in discover_subdeps():
        manifest = d / "package.blood"
        info = parse_manifest(manifest) if manifest.exists() else {"name": ns, "version": "0.1.0", "deps": []}
        stats = count_symbols(d)
        (d / "README.md").write_text(crate_readme(ns, cargo_name, is_binding, info, stats))
        (d / "LICENSE").write_text(license_text)
        (d / "NOTICE").write_text(notice_text)
        repo_name = f"blood-{cargo_name}"
        records.append(
            {
                "namespace": ns,
                "cargo_package": cargo_name,
                "repo": f"{OWNER}/{repo_name}",
                "url": f"https://github.com/{OWNER}/{repo_name}",
                "path": str(d.relative_to(ROOT)),
                "binding": is_binding,
                "deps": info["deps"],
                "pub_types": stats[0],
                "pub_fns": stats[1],
                "tests": stats[2],
                "loc": stats[3],
            }
        )
    return records


def write_index(records: list[dict], published: set[str]):
    for r in records:
        r["published"] = r["repo"] in published
    (ROOT / "subdeps.json").write_text(json.dumps(records, indent=2) + "\n")
    lines = [
        "# Open-Source Blood Subdependencies",
        "",
        f"**{len(records)}** ported Codex Infinity Blood packages ({sum(1 for r in records if r['published'])} published as standalone public GitHub repositories under `{OWNER}/blood-*`).",
        "",
        "| Blood Package | Cargo Crate | Standalone Repo | Public Types | Public Fns | Tests | LOC | Status |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in records:
        status = "Published" if r["published"] else "Monorepo"
        repo_cell = f"[`{r['repo']}`]({r['url']})" if r["published"] else f"`{r['repo']}`"
        lines.append(
            f"| [`{r['namespace']}`]({r['path']}/) | `{r['cargo_package']}` | {repo_cell} | {r['pub_types']} | {r['pub_fns']} | {r['tests']} | {r['loc']} | {status} |"
        )
    (ROOT / "SUBDEPS.md").write_text("\n".join(lines) + "\n")


def list_existing_blood_repos() -> set[str]:
    out = subprocess.check_output(
        ["gh", "repo", "list", OWNER, "--limit", "1000", "--json", "name", "--jq", ".[].name"],
        text=True,
    )
    return {f"{OWNER}/{name.strip()}" for name in out.splitlines() if name.strip().startswith("blood-")}


def publish_one(rec: dict, existing: set[str], dry_run: bool) -> bool:
    repo = rec["repo"]
    src_dir = ROOT / rec["path"]
    desc = f"Pure Blood 0.0.24 port of {rec['cargo_package']} (from codex-infinity)"
    if dry_run:
        print(f"[dry-run] would publish {repo} from {rec['path']}")
        return True
    if repo not in existing:
        subprocess.run(
            ["gh", "repo", "create", repo, "--public", "--description", desc],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        existing.add(repo)
    with tempfile.TemporaryDirectory(prefix=f"pub-{rec['namespace']}-") as tmp:
        stage = Path(tmp) / rec["namespace"]
        shutil.copytree(src_dir, stage)
        (stage / ".gitignore").write_text(".blood/\ntarget/\n*.o\n*.a\n")
        if rec["namespace"] == "codex_http_client":
            # False positives on WHATWG charset labels (`ks_c_5601-1987`, `csiso58gb231280`, `ansi_x3.4-1968`)
            (stage / ".gitleaksignore").write_text(
                "response.blood:generic-api-key:290\n"
                "response.blood:generic-api-key:291\n"
                "response.blood:generic-api-key:318\n"
            )
        if rec["namespace"] == "codex_agent_identity":
            # False positives on Blood struct name `Ed25519VerifyingKey` and synthetic test-key/evil.example JWT test fixtures
            (stage / ".gitleaksignore").write_text(
                "lib.blood:generic-api-key:405\n"
                "tests.blood:jwt:183\n"
                "tests.blood:jwt:184\n"
            )
        if rec["namespace"] == "codex_network_proxy":
            # False positives on synthetic `ghp_masked*` redaction unit test fixtures
            (stage / ".gitleaksignore").write_text(
                "tests.blood:generic-api-key:574\n"
                "tests.blood:generic-api-key:575\n"
                "tests.blood:generic-api-key:580\n"
            )
        if rec["namespace"] == "codex_secrets":
            # False positives on synthetic `sk-1234...` / `alice:pw` redaction unit test fixtures
            (stage / ".gitleaksignore").write_text(
                "tests.blood:generic-api-key:217\n"
                "tests.blood:curl-auth-user:223\n"
            )
        # Write standalone workspace.blood for zero-dep crates; for multi-dep crates keep package.blood clean
        if not rec["deps"]:
            (stage / "workspace.blood").write_text('Workspace {\n    members: ["."]\n    toolchain: "0.0.24"\n}\n')
        subprocess.run(["git", "init", "-b", "main"], cwd=stage, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["git", "add", "."], cwd=stage, check=True)
        subprocess.run(
            ["git", "commit", "-m", f"Publish {rec['namespace']} ({rec['cargo_package']}) Blood 0.0.24 package"],
            cwd=stage,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        remote = f"git@github.com:{repo}.git"
        subprocess.run(["git", "remote", "add", "origin", remote], cwd=stage, check=True)
        subprocess.run(["git", "push", "-f", "origin", "main"], cwd=stage, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scaffold", action="store_true", help="Generate README.md, LICENSE, NOTICE, and index")
    parser.add_argument("--publish", action="store_true", help="Create/push standalone public GitHub repos")
    parser.add_argument("--only", nargs="*", help="Limit --publish to specific namespaces")
    parser.add_argument("--exclude", nargs="*", default=[], help="Skip specific namespaces")
    parser.add_argument("--skip-existing", action="store_true", help="Skip repos already on GitHub")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.scaffold and not args.publish:
        args.scaffold = True
    records = scaffold()
    existing = list_existing_blood_repos() if (args.publish or not args.dry_run) else set()
    if args.publish:
        excluded = set(args.exclude)
        selected = [
            r for r in records
            if (not args.only or r["namespace"] in args.only)
            and r["namespace"] not in excluded
            and (not args.skip_existing or r["repo"] not in existing)
        ]
        for idx, rec in enumerate(selected, 1):
            for attempt in range(3):
                try:
                    publish_one(rec, existing, args.dry_run)
                    break
                except subprocess.CalledProcessError:
                    if attempt == 2:
                        raise
                    time.sleep(2 * (attempt + 1))
            print(f"[{idx}/{len(selected)}] published {rec['repo']}", flush=True)
            time.sleep(0.3)
    write_index(records, existing)
    print(f"Indexed {len(records)} subdeps ({sum(1 for r in records if r['published'])} published on GitHub)")


if __name__ == "__main__":
    main()
