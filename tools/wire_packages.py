"""Build and verify independent Blood packages for the supported Rust JSON declarations."""

import argparse
import json
import re
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path


def catalog(rows, references):
    cases = defaultdict(list)
    for line in references:
        namespace, name, raw = line.split("\t", 2)
        json.loads(raw)
        cases[namespace, name].append(raw)

    modules = defaultdict(dict)
    paths = {}
    owners = {}
    for row in rows:
        path, name = row["file"], row["name"]
        if not re.fullmatch(r"[\w/-]+/src/[\w/-]+\.rs", path, re.ASCII):
            raise ValueError(f"Unexpected source path: {path}")
        values = cases.pop((row["reference"], name), None)
        if not values:
            raise ValueError(f"Missing Serde reference for {path}: {name}")
        directory, source = path[:-3].split("/src/")
        if any(
            part == "tests" or part.endswith("_tests") for part in source.split("/")
        ):
            continue
        package = "codex_wire_" + re.sub("[-/]", "_", directory.lower())
        if owners.setdefault(package, directory) != directory:
            raise ValueError(f"Ambiguous package name: {package}")
        module = "m_" + re.sub("[-/]", "_", source.lower())
        key = package, module
        if paths.setdefault(key, path) != path or name in modules[key]:
            raise ValueError(f"Duplicate generated module or type: {path} {name}")
        modules[key][name] = row["source"].strip(), values
    if cases or not modules:
        raise ValueError("Unmatched Serde fixtures or empty catalog")
    return modules, paths


def render(modules, paths):
    files = {}
    packages = sorted({package for package, _ in modules})
    types = sum(map(len, modules.values()))
    comparisons = sum(
        len(values) for group in modules.values() for _, values in group.values()
    )
    summary = f"{len(packages)} Blood packages, {types} JSON types, {comparisons} Serde comparisons"
    index = [
        "# Blood wire packages",
        "",
        summary + ".",
        "",
        "These are JSON codecs, not implementations of the corresponding Rust services.",
        "Each package is independent and needs only the Blood standard library.",
        "Copy the desired folder under your workspace's `crates/` and add it to your dependencies.",
        "Fields have an `f_` prefix; JSON keys retain their original names.",
        "",
        "```blood",
        'let input = r#"{"plan":[{"step":"Verify","status":"in_progress"}]}"#',
        "let plan = std.json.decode<codex_wire_protocol.m_plan_tool.UpdatePlanArgs>(input)?",
        'assert plan.f_plan[0].f_step == "Verify"',
        "```",
        "",
        "Run `make wire-check` from the project root to verify the published files.",
        "Regenerate with `make wire-packages`. Explicit test modules are excluded.",
        "",
        "| Source module | Blood namespace | Types |",
        "| --- | --- | ---: |",
    ]
    suite = ["namespace wire_checks"]
    for (package, module), group in sorted(modules.items()):
        ns = f"{package}.{module}"
        file = Path("crates", package, module + ".blood")
        index.append(
            f"| [{paths[package, module]}]({file.as_posix()}) | `{ns}` | {len(group)} |"
        )
        declarations = [f"namespace {ns}"]
        for name, (decl, values) in group.items():
            declarations.append(decl)
            ty = f"{ns}.{name}"
            suite.append(f'test "{ty}" {{')
            for i, value in enumerate(values):
                literal = json.dumps(value, ensure_ascii=False).replace("$", "$$")
                suite.append(f"    let v{i} = {literal}")
                suite.append(
                    f"    assert std.json.encode(std.json.decode<{ty}>(v{i})?) == v{i}"
                )
            suite.append("}")
        files[file] = "\n\n".join(declarations) + "\n"
    deps = []
    for package in packages:
        files[Path("crates", package, "package.blood")] = (
            f'Package {{ name: "{package}", version: "0.1.0", caps: [] }}\n'
        )
        deps.append(f'        Dep {{ name: "{package}", caps: [] }}')
    files[Path("README.md")] = "\n".join(index) + "\n"
    manifest = (
        'Package {\n    name: "wire_checks"\n    deps: [\n'
        + "\n".join(deps)
        + "\n    ]\n}\n"
    )
    return files, manifest, "\n".join(suite) + "\n", summary


def write_files(root, files):
    for path, data in files.items():
        dest = root / path
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_text(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("compiler")
    parser.add_argument("blood")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    raw = subprocess.check_output([args.compiler, "wire-catalog", args.root], text=True)
    refs = Path(".migration/serde-reference.tsv").read_text().splitlines()
    files, manifest, suite, summary = render(
        *catalog(map(json.loads, raw.splitlines()), refs)
    )
    output = Path("wire")
    stale = set((output / "crates").rglob("*.blood")) - {output / p for p in files}
    if stale:
        raise SystemExit(f"Review obsolete files before publishing: {sorted(stale)}")
    if not args.write:
        for path, data in files.items():
            if (output / path).read_text() != data:
                raise SystemExit(f"Stale wire package: {path}")
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        write_files(stage, files)
        (stage / "workspace.blood").write_text(
            'Workspace { members: [".", "crates/*"] }\n'
        )
        (stage / "package.blood").write_text(manifest)
        (stage / "tests.blood").write_text(suite)
        subprocess.run([args.blood, "check"], cwd=stage, check=True)
        result = subprocess.run(
            [args.blood, "test"],
            cwd=stage,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        print(result.stdout, end="")
        result.check_returncode()
        passed = re.search(r"\bpassed=(\d+)\b", result.stdout)
        if not passed or int(passed[1]) != suite.count('\ntest "'):
            raise SystemExit("Blood did not verify every published type")
    if args.write:
        write_files(output, files)
    print(summary)


if __name__ == "__main__":
    main()
