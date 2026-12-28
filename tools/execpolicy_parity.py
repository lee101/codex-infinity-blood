"""Compare policy results, managed overlays and every Unicode scalar offline."""

import itertools
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
blood = shutil.which(sys.argv[2])


def build_reference(stage):
    output = subprocess.check_output([
        "cargo", "build", "--locked", "--offline", "-j2", "--message-format=json",
        "-p", "codex-execpolicy-rules", "-p", "codex-utils-json-equality",
    ], cwd=root, text=True)
    libs = {}
    for m in map(json.loads, output.splitlines()):
        name = m.get("target", {}).get("name")
        if name in ("codex_execpolicy_rules", "multimap", "serde", "serde_json",
                    "caseless", "unicode_normalization"):
            [libs[name]] = [p for p in m["filenames"] if p.endswith(".rlib")]
    source = Path("tools/execpolicy_oracle.rs.in").resolve()
    deps = Path(libs["multimap"]).parent
    subprocess.run([
        "rustc", "--crate-name", "reference", "--edition=2024", source, "-O",
        "-L", f"dependency={deps}", "-o", stage / "reference",
        *[arg for name, path in libs.items() for arg in ("--extern", f"{name}={path}")],
    ], cwd=root, check=True)


def rule(key, fold, decision, *tokens):
    return dict(key=key, fold=fold, decision=decision, tokens=tokens)


def cases():
    hosts = itertools.cycle([
        "Example.COM.:443", "  [2001:db8::2]:9000 ", "host:abc", "a/b", "[]",
        "EXAMPLE.ORG...", "a b", "*.example.org", "host:", "127.0.0.1",
        "[::1]:", "a\u2003b", "\u00a0Example.org\u00a0", "a\tb", "a#b", "a?b",
    ])
    path = "/usr/bin/git"
    for fold, protect, resolve, pin, amendment, spelling in itertools.product(
        (True, False), ("none", "single", "exact", "folded"), (True, False),
        (True, False), ([], [["push"]], [["PUſH"]], [["status"]], [["push", "pull"], ["origin"]]),
        (path, "/other/git", "/usr/bin/GIT", "git", "Git"),
    ):
        terms = ["push", "send-pack"]
        rules = [rule("git", fold, "forbidden", terms), rule("git", False, "prompt", ["log"])]
        if protect != "none":
            rules.append(rule(path, protect == "folded", "forbidden",
                              ["push"] if protect == "single" else terms))
        extra = [rule(path, False, "allow", *amendment)]
        yield dict(rules=rules, extra=extra, cmd=[spelling, "PUſH", "origin"],
                   host=next(hosts), resolve=resolve, pin=pin)
    for fold, protect, pin in itertools.product((True, False), (True, False), (True, False)):
        rules = [rule("git", False, "forbidden", ["push", "send-pack"])]
        if protect:
            rules.append(rule("/usr/bin/GIT", fold, "forbidden", ["push"]))
        yield dict(rules=rules, extra=[rule("/usr/bin/GIT", fold, "allow")],
                   cmd=[path, "push"], host=next(hosts), resolve=True, pin=pin)
    for cmd in ([], ["unknown", "", "a b", "'test'", "^x", "a!b", "猫"], ["unknown", "a\x00b"]):
        yield dict(rules=[], extra=[], cmd=cmd, host=next(hosts), resolve=False, pin=False)
    for name, command in (("Straße", "STRASSE"), ("İ", "i\u0307"), ("é", "e\u0301"),
                          ("a\nb", "a\nb"), ("한", "한"), ("ᾴ", "ᾴ")):
        for fold, decision in itertools.product((True, False), ("prompt-user", "forbidden")):
            yield dict(rules=[rule(name, fold, decision, ["a", "b"])],
                       extra=[rule(command, False, "allow", ["a"])], cmd=[command, "a"],
                       host=next(hosts), resolve=True, pin=False)


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    for name in ("codex_execpolicy_rules", "codex_utils_absolute_path"):
        dep = Path("crates", name)
        shutil.copytree(dep, stage / dep)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile("tools/execpolicy_consumer.blood.in", stage / "main.blood")
    (stage / "package.blood").write_text(
        'Package { name:"consumer", entry:"consumer.main", deps:['
        'Dep {name:"codex_execpolicy_rules",caps:[]},'
        'Dep {name:"codex_utils_absolute_path",caps:[]} ] }\n'
    )
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    build_reference(stage)

    def compare(data, *args):
        return [subprocess.check_output([stage / exe, *args], input=data, cwd=stage, timeout=90)
                for exe in ("reference", "probe")]

    rows = list(cases())
    expected, actual = compare(json.dumps(rows, ensure_ascii=False).encode())
    assert len(expected.splitlines()) == len(rows)
    for row, a, b in zip(rows, expected.splitlines(), actual.splitlines(), strict=True):
        for field, left, right in zip(("evaluation", "managed", "fingerprint", "prefixes", "host", "examples"),
                                      json.loads(a), json.loads(b), strict=True):
            assert left == right, (row, field, left, right)
    print(f"{len(rows)} policy evaluations, managed overlays, fingerprints, prefix lists and hosts matched")
    scalars = "".join(chr(c) for c in range(0x110000) if not 0xd800 <= c <= 0xdfff)
    expected, actual = compare(("|".join(scalars) + "|ᾴ|À́|Á̀").encode(), "unicode")
    if expected != actual:
        first = next(i for i, (a, b) in enumerate(itertools.zip_longest(expected, actual)) if a != b)
        raise AssertionError(f"Unicode mismatch at byte {first}")
    print(f"Canonical keys matched Rust for all {len(scalars)} Unicode scalars and ordering probes")
