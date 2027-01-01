"""Exercise the public Blood CLI, optionally comparing against the pinned Rust binary."""

import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

from package_consumer import build_consumer


def reference(stage, root):
    target = Path(os.environ.get("PARITY_TARGET_DIR", stage / "target")).resolve()
    subprocess.run(
        ["cargo", "build", "--offline", "--locked", "-p", "codex-file-search",
         "--bin", "codex-file-search", "--target-dir", target],
        cwd=root, check=True,
    )
    table = subprocess.check_output(
        ["cargo", "run", "--locked", "--offline", "--manifest-path", "tools/fuzzy/Cargo.toml",
         "--target-dir", target, "--", "--search-table"],
        env={**os.environ, "CIB_FUZZY_RS": str(root / "utils/fuzzy-match/src/lib.rs")},
    )
    assert Path("crates/codex_file_search/lib.blood").read_bytes().endswith(table)
    return target / "debug/codex-file-search"


def invoke(exe, root, *opts, status=0):
    config = root.parent / "config"
    result = subprocess.run(
        [exe, "-C", root, *opts],
        env={**os.environ, "HOME": str(root.parent), "XDG_CONFIG_HOME": str(config),
             "GIT_CONFIG_GLOBAL": str(root.parent / ".gitconfig"), "LC_ALL": "C"},
        capture_output=True, timeout=30,
    )
    assert result.returncode == status, (exe, opts, result.returncode, result.stderr[:500])
    return result


def same(query, actual, expected):
    # The threaded walk has no stable order for equal match scores.
    def keyed(items):
        return {row["path"]: row for row in items if "path" in row}

    for rows in (expected, actual):
        scores = [row["score"] for row in rows if "score" in row]
        assert scores == sorted(scores, reverse=True), (query, scores[:8])
        assert len(keyed(rows)) == len(scores)
    a, b = keyed(actual), keyed(expected)
    differences = [p for p in a.keys() | b.keys() if a.get(p) != b.get(p)]
    assert not differences, (query, [(p, a.get(p), b.get(p)) for p in sorted(differences)[:3]])
    assert ("matches_truncated" in actual[-1] if actual else False) == (
        "matches_truncated" in expected[-1] if expected else False
    )


def fixtures(stage):
    root = stage / "repo"
    for item, text in {
        ".git/info/exclude": "info-skip\n",
        ".gitignore": "*.log\n!keep.log\nignored-dir/\n",
        ".ignore": "ignored.tmp\n",
        "info-skip": "", "global-skip": "", "ignored.tmp": "", "hidden.log": "", "keep.log": "",
        "ignored-dir/test": "", ".hidden/test-source.rs": "", "lib/sub/.gitignore": "/skip\n",
        "lib/sub/skip": "", "lib/skip": "", "lib/sub/test.py": "", "lib/test": "",
        "lib/t_e-sT": "", "e\u0301/👩‍💻target.txt": "", 'quote"\nname': "", "a b": "",
        "viewmodel/build.gradle": "", "feature/src/ChatViewModel.kt": "",
    }.items():
        path = root / item
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (root / "short").symlink_to("lib/sub", target_is_directory=True)
    (root / "lib/sub/loop").symlink_to(root, target_is_directory=True)
    (root / "broken").symlink_to("does-not-exist")
    (stage / ".gitignore").write_text("*\n")
    (stage / "config/git").mkdir(parents=True)
    (stage / "config/git/ignore").write_text("global-skip\n")
    with open(os.fsencode(root) + b"/non-utf8-\xff", "wb"):
        pass
    return root


def exercise(binary, rust, stage):
    root = fixtures(stage)
    comparisons = 0
    seen = 0

    def search(pattern, *flags, indices=True, limit=16384, threads=1):
        nonlocal comparisons, seen
        args = ["--json", "--threads", str(threads), "--limit", str(limit), *flags]
        if indices:
            args.append("--compute-indices")
        args.extend(["--", pattern])

        def rows(exe):
            return [json.loads(line) for line in invoke(exe, root, *args).stdout.splitlines()]

        data = rows(binary)
        if rust:
            same((pattern, flags), data, rows(rust))
            comparisons += 1
        seen += len(data)
        return data

    all_files = search("", indices=False)
    entries = {row["path"]: row for row in all_files}
    assert entries["short"]["match_type"] == "directory"
    assert all("indices" not in item and item["root"] == str(root) for item in all_files)
    assert {"", "lib/skip", "keep.log", "short/test.py", ".hidden/test-source.rs"} <= entries.keys()
    assert not {"info-skip", "global-skip", "hidden.log", "lib/sub/skip", "ignored.tmp",
                "lib/sub/loop", "ignored-dir/test", "broken"} & entries.keys()
    assert search("target")[0]["indices"] == [6, 7, 8, 9, 10, 11]
    assert search("e👩t")[0]["indices"] == [0, 1, 3, 4, 5, 6]
    assert search("test", limit=1)[-1] == {"matches_truncated": True}
    assert search("test", "-e", "*.py", "-e", "**/test-source.*", "--exclude", "lib/t?e-*")[0]["path"] == "lib/test"
    assert search("viewmodel", limit=2)[0]["path"] == "viewmodel"
    assert search("vm", limit=1)[0]["path"] == "feature/src/ChatViewModel.kt"
    for query in ("te", "^lib", "'test", ".py$", "test !py", "!test", "quote", "a\\ b", "^absent$"):
        search(query)
    for flags in (("-e", "lib"), ("-e", "/lib/"), ("-e", "**/*.{rs,py}"), ("-e", "l[b-i]b/*")):
        search("", *flags)
    for exe in (binary, rust) if rust else (binary,):
        plain = invoke(exe, root, "-l1", "--compute-indices", "test")
        assert plain.stdout == b"lib/test\n" and b"Warning: showing 1 out of" in plain.stderr
        listing = invoke(exe, root)
        assert b"lib" in listing.stdout and b"No search pattern" in listing.stderr
        assert b"codex-file-search" in invoke(exe, root, "--version").stdout
        assert b"--compute-indices" in invoke(exe, root, "--help").stdout
        for opts in (("--bad",), ("--limit", "0"), ("--threads", "0"), ("x", "y")):
            assert invoke(exe, root, *opts, status=2).stderr
        assert invoke(exe, root, "-e", "[", "test", status=1).stderr
    rng = random.Random(1467)
    chars = "aaabbbccctest123-._! ABcTæßáëèü👩‍💻中日ありがとう機4ßßöCÜÉÀ ÅØʔ"
    for i in range(600):
        name = "".join(rng.choices(chars, k=rng.randint(2, 28)))
        path = root / f"folder-{i % 11}" / name
        path.parent.mkdir(exist_ok=True)
        if name.strip("."):
            path.touch()
    for q in ("a", "t", "1", "aa", "te", "Ab", "ba", "ccc", "é", "中", "👩", "a !b", "^folder", "'bb", "a$", "a b"):
        search(q)
    assert len(search("", threads=2)) >= 600
    print(f"file search: {seen} rows, {comparisons} Rust CLI comparisons, native ignore/CLI checks passed")


def main(blood, root=None):
    with tempfile.TemporaryDirectory(prefix="blood-search-") as directory:
        stage = Path(directory)
        binary = build_consumer(stage, blood, "search_exchange.blood.in", "codex_file_search")
        rust = reference(stage, Path(root).resolve()) if root else None
        exercise(binary, rust, stage)


if __name__ == "__main__":
    main(*sys.argv[1:])
