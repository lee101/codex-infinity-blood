"""Compare live Git entry discovery and exercise cancellation with blocked workers."""

import json
import select
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from git_discovery_oracle import compile_oracle

LIB = Path("crates/codex_utils_git_discovery")
PATHS = Path("crates/codex_utils_absolute_path")


def build(stage, blood, workers=False):
    name = LIB.name if workers else "git_probe"
    project = stage / name
    shutil.copytree(PATHS, project / PATHS)
    shutil.copyfile("workspace.blood", project / "workspace.blood")
    deps = [PATHS]
    if workers:
        # Attach the gate harness to the implementation, not to the public API.
        harness = Path(__file__).with_name("git_discovery_workers.blood.in").read_text()
        source = (LIB / "lib.blood").read_text() + harness.split("\n", 1)[1]
    else:
        shutil.copytree(LIB, project / LIB)
        deps.append(LIB)
        source = Path(__file__).with_name("git_discovery_consumer.blood.in").read_text()
    (project / "main.blood").write_text(source)
    entries = ", ".join(f'Dep {{ name:"{p.name}", caps:[] }}' for p in deps)
    (project / "package.blood").write_text(
        f'Package {{ name:"{name}", entry:"{name}.main", deps:[{entries}] }}\n'
    )
    subprocess.run([blood, "build", "-o", "probe"], cwd=project, check=True, timeout=120)
    return project / "probe"


def fixtures(base):
    repo = base / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git/HEAD").touch()
    nested = repo / "nested"
    (nested / ".git").mkdir(parents=True)
    child = nested / "child"
    child.mkdir()
    ordinary = child / "file"
    ordinary.touch()
    linked = base / "linked"
    linked.symlink_to(repo)
    cases = [base, repo, child, ordinary, child / "missing", linked, linked / "nested"]
    for name in ["work tree", "猫", "a\nb", "$(false)", "'\";*?", "-option"]:
        path = repo / name
        (path / "sub").mkdir(parents=True)
        (path / ".git").touch()
        cases.extend([path, path / "sub", path / "sub/nonexistent"])
    for name, target in [("dangling", base / "missing"), ("dir", repo / ".git"),
                         ("file", ordinary)]:
        path = repo / name
        path.mkdir()
        (path / ".git").symlink_to(target)
        cases.append(path)
    # Reuse the same lookup key across creation and removal of a nested HEAD.
    return cases + [child] * 3, nested / ".git/HEAD"


def run(binary, cases, head):
    rows = []
    with subprocess.Popen(
        [binary, *cases], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as proc:
        try:
            for i, path in enumerate(cases):
                if i == len(cases) - 2:
                    head.touch()
                if i == len(cases) - 1:
                    head.unlink()
                proc.stdin.write("x")
                proc.stdin.flush()
                if not select.select([proc.stdout], [], [], 5)[0]:
                    raise TimeoutError((binary, path))
                rows.append(json.loads(proc.stdout.readline()))
            if proc.wait(timeout=5):
                raise RuntimeError(binary)
        finally:
            if proc.poll() is None:
                proc.kill()
    return rows


def compare(stage, root, blood):
    oracle = compile_oracle(stage, root)
    probe = build(stage, blood)
    cases, head = fixtures(stage / "fixtures")
    expected = run(oracle, cases, head)
    actual = run(probe, cases, head)
    repo = head.parents[2]
    assert expected[-3:] == [str(repo), str(repo / "nested"), str(repo)]
    for case, want, got in zip(cases, expected, actual, strict=True):
        if want != got:
            raise AssertionError((case, want, got))
    subprocess.run([build(stage, blood, workers=True)], check=True, timeout=10)
    print(f"Matched {len(cases)} Git lookups; sharing, capacity, cancellation and cleanup passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        compare(Path(tmp), *sys.argv[1:])
