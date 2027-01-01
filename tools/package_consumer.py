"""Build a real consumer against selected public Blood packages, without the CLI."""

import re
import shutil
import subprocess
from pathlib import Path

from libraries import caps_for


def stage_packages(stage, *direct):
    """Copy a consumer's transitive local graph, preserving registry grants."""
    pending = list(direct)
    grants = {}
    while pending:
        name = pending.pop()
        source_dir = Path("crates", name)
        if (stage / source_dir).exists():
            continue
        shutil.copytree(source_dir, stage / source_dir, ignore=shutil.ignore_patterns("*tests.blood"))
        for line in (source_dir / "package.blood").read_text().splitlines():
            if match := re.search(r'Dep \{ name: "([^"]+)"', line):
                dep = match[1]
                if "source: .Blood" in line:
                    grants[dep] = line
                else:
                    pending.append(dep)
    if grants:
        for filename in ("workspace.blood", "package.lock"):
            shutil.copyfile(filename, stage / filename)
    else:
        workspace = Path("workspace.blood").read_text()
        (stage / "workspace.blood").write_text(
            re.sub(r"    grants: \[\n.*?\n    \]\n", "", workspace, flags=re.DOTALL)
        )
    return grants


def build_consumer(stage, blood, source, *direct, registry=(), libc=False, name="consumer"):
    grants = stage_packages(stage, *direct)
    deps = []
    for dep in direct:
        permission = ", allow_ffi: true" if dep == "codex_utils_pty" else ""
        deps.append(f'    Dep {{ name: "{dep}", caps: {caps_for(dep)}{permission} }}')
    deps.extend(grants[dep] for dep in registry)
    native = "ffi: Ffi { symbols: [] }, " if libc else ""
    (stage / "package.blood").write_text(
        f'Package {{ name: "{name}", entry: "{name}.main", ' + native + "deps: [\n"
        + "\n".join(deps) + "\n] }\n"
    )
    shutil.copyfile(Path(__file__).parent / source, stage / "main.blood")
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"
