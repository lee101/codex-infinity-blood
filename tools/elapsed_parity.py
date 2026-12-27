"""Build expected elapsed times from the original Rust crate."""

import json
import pathlib
import subprocess
import sys
import tempfile

source = (pathlib.Path(sys.argv[1]) / "utils/elapsed/src/lib.rs").resolve()
values = [
    0,
    1,
    250,
    999,
    1000,
    1001,
    1005,
    1015,
    1125,
    1375,
    1500,
    2125,
    59994,
    59995,
    59999,
    60000,
    60999,
    61000,
    75000,
    3600000,
    3601000,
    9223372036854,
]
program = (
    "#[path="
    + json.dumps(str(source))
    + "] mod elapsed; fn main(){for ms in "
    + str(values)
    + '{println!("{}",elapsed::format_duration(std::time::Duration::from_millis(ms)));}}'
)
with tempfile.TemporaryDirectory() as folder:
    binary = pathlib.Path(folder) / "reference"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", binary, "-"],
        input=program,
        text=True,
        check=True,
    )
    expected = subprocess.check_output([binary], text=True).splitlines()
assert len(expected) == len(values)
lines = [
    "namespace codex_utils_elapsed",
    "",
    'test "Duration rounding matches Rust" {',
]
for ms, text in zip(values, expected):
    lines.append(
        f"    assert format_duration(std.time.millis({ms})) == {json.dumps(text)}"
    )
pathlib.Path("crates/codex_utils_elapsed/elapsed_parity.blood").write_text("\n".join(lines + ["}"]) + "\n")
