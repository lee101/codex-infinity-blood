"""Compile the original head/tail buffer with small const-generic capacities."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

source = (Path(sys.argv[1]) / "utils/head-tail-buffer/src/lib.rs").resolve()
budgets = [0, 1, 2, 3, 4, 5, 8, 11, 16, 23, 64]
program = (
    "#[path="
    + json.dumps(str(source))
    + "] mod reference;"
    + r"""
use reference::HeadTailBuffer;
fn probe<const N:usize>(){
    for split in [0,1,4,9,13,21,34,52]{
        let data=b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
        let mut left=HeadTailBuffer::<N>::default();
        let mut right=HeadTailBuffer::<N>::default();
        for chunk in data[..split].chunks(2) {left.push_chunk(chunk);}
        for chunk in data[split..].chunks(3){right.push_chunk(chunk);}
        left.push_buffer(right);
        println!("{:?} {:?} {:?} {:?} {:?}",left.retained_bytes(),left.omitted_bytes(),left.total_bytes(),String::from_utf8(left.to_bytes()).unwrap(),String::from_utf8(left.to_bytes_with_omission_marker()).unwrap());
    }
}
fn main(){
"""
    + "".join(f"probe::<{n}>();" for n in budgets)
    + "}"
)
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "reference"
    subprocess.run(
        ["rustc", "--edition=2024", "-o", exe, "-"],
        input=program,
        text=True,
        check=True,
    )
    expected = iter(subprocess.check_output([exe], text=True).splitlines())
suite = [
    "namespace codex_infinity_blood",
    "",
    'test "Rust merged buffers and ring wrap" {',
]
for n in budgets:
    for split in [0, 1, 4, 9, 13, 21, 34, 52]:
        row = next(expected)
        suite.append(
            f"    check_merged({n}, {split}, "
            + row.replace(" ", ", ", 3).replace('" "', '", "')
            + ")"
        )
suite.append("}")
Path("buffer_parity.blood").write_text("\n".join(suite) + "\n")
