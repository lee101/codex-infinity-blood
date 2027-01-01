"""Run the upstream world-state contributor and cache arbitration without credentials."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PRELUDE = """namespace codex_git_attribution

priv fn describe(s: Section) -> str {
    let state = if s.enabled { "true" } else { "false" }
    let prefix = "${s.id}|${state}|"
    let .Some(f) = s.fragment else { return move prefix }
    "${prefix}${f.role}|${f.start_marker}|${f.end_marker}|${std.enc.hex_str(f.text)}"
}

priv fn policy(generation: u64, timeout: bool) -> Policy {
    let deadline: Option<u64> = .None
    if timeout { deadline = .Some(5) }
    Policy { generation, enabled:!timeout, retry_at_ns:deadline }
}
"""


def oracle(root, stage):
    upstream = root / "ext/git-attribution/src"
    shutil.copyfile(upstream / "world_state.rs", stage / "world_state.rs")
    entry = (upstream / "lib.rs").read_text()
    start = entry.index("cached.is_none_or(", entry.index("insert_if(policy,"))
    end = entry.index("\n                    });", start)
    template = (TOOLS / "attribution_oracle.rs").read_text()
    (stage / "oracle.rs").write_text(
        template.replace("// INSERT_REPLACEMENT", entry[start:end])
    )
    subprocess.run(["rustc", "--edition=2024", "oracle.rs"], cwd=stage, check=True)
    return subprocess.check_output(
        [stage / "oracle"], cwd=stage, text=True
    ).splitlines()


def checks(rows):
    yield PRELUDE
    for i, row in enumerate(rows):
        kind, *args = row.split(" ")
        yield f'test "Rust attribution {kind} {i}" {{'
        if kind == "section":
            enabled, prev, expected = args
            yield f'    assert describe(section({enabled},.{prev})) == "{expected}"'
        elif kind == "match":
            enabled, role, legacy, retained, text = args
            yield f"    let s = section({enabled},.Absent)"
            yield f'    let bytes = std.enc.hex_decode_vec("{text}")?'
            yield "    let text = std.bytes.to_str(bytes.view_of())?"
            yield f'    assert s.matches_legacy("{role}",text) == {legacy}'
            yield f'    assert s.matches_retained("{role}",text) == {retained}'
        elif kind == "cache":
            timeout, generation, old_timeout, expected = args
            old = (
                ".None"
                if generation == "0"
                else f".Some(policy({generation},{old_timeout}))"
            )
            yield f"    assert policy(2,{timeout}).supersedes({old}) == {expected}"
        else:
            raise ValueError(row)
        yield "}"


def main(root, blood):
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        rows = oracle(root, stage)
        if len(rows) != 92:
            raise ValueError(f"unexpected oracle output: {len(rows)} rows")
        package = stage / "attribution"
        shutil.copytree(TOOLS.parent / "crates/codex_git_attribution", package)
        (package / "parity.blood").write_text("\n".join(checks(rows)) + "\n")
        subprocess.run([blood, "test"], cwd=package, check=True)
        print("Matched 10 state transitions, 66 matcher pairs and 16 cache decisions")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
