"""Exercise generated POSIX path utilities against the Codex Rust library."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
units = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-utils-path"])
)
assert [unit["namespace"] for unit in units] == [
    "codex_utils_absolute_path",
    "codex_utils_path",
]
for unit in units:
    assert unit["source"] == Path("crates", unit["namespace"], "lib.blood").read_text()
rust = r"""
use codex_utils_path::*;
use std::path::{Path,PathBuf};
use serde_json::json;
fn main(){
    let cases:Vec<String>=serde_json::from_reader(std::io::stdin()).unwrap();
    let dirs=system_path().unwrap();
    println!("{}",json!([dirs.to_str(),is_wsl()]));
    for s in cases {
        let p=Path::new(&s);
        let pair=resolve_symlink_write_paths(p).unwrap();
        let meta=match symlink_metadata_if_exists(p){
            Ok(Some(m))=>if m.is_file(){"file"}else if m.is_dir(){"dir"}else if m.is_symlink(){"link"}else{"other"},
            Ok(None)=>"absent",Err(_)=>"error"
        };
        let list=vec![p.to_path_buf(),PathBuf::from("a"),PathBuf::from("a/."),PathBuf::from("b"),PathBuf::from("./a")];
        println!("{}",json!([meta,pair.read_path,pair.write_path,normalize_for_path_comparison(p).ok(),
           paths_match_after_normalization(p,"real/text"),paths_match_after_normalization(p,"missing"),
           normalize_for_native_workdir(p),replace_path_and_deduplicate(list,Path::new("a"),PathBuf::from("b")),
           open_regular_file(p,RegularFileMode::Read).is_ok(),open_regular_file(p,RegularFileMode::ReadNoFollow).is_ok(),
           system_executable(&s)]));
    }
    for p in ["replace","replace_link","pipe","real","newfile"] {
        println!("{}",open_regular_file(Path::new(p),RegularFileMode::Replace).is_ok());
    }
    for p in ["nested/child/atomic","atomic_link","real","real/text/child"]{
        println!("{}",write_atomically(Path::new(p),"ok 猫").is_ok());
    }
}
"""
probe = r"""
namespace probe
fn metadata(path: str) -> str needs { std.sys.Fs } {
    let info = symlink_metadata_if_exists(path) catch { _ => { return "error" } }
    let .Some(m) = info else { return "absent" }
    match m.kind { .File => "file", .Dir => "dir", .Symlink => "link", .Other => "other" }
}
fn opened(path: str, mode: RegularFileMode) -> bool needs { std.sys.Fs, std.os.Libc } {
    let fd = open_regular_file(path, mode) catch { _ => { return false } }
    std.sys.Fs.close(move fd) catch { _ => { return false } }
    true
}
fn atomic(path: str) -> bool needs { std.sys.Fs } {
    write_atomically(path, "ok 猫") catch { _ => { return false } }
    true
}
fn normalized(path: str) -> Option<str> needs { std.sys.Fs, std.sys.Env } {
    let n = normalize_for_path_comparison(path) catch { _ => { return .None } }
    .Some(move n)
}
pub fn main() -> u8 needs { std.sys.Fs, std.sys.Env, std.sys.Stdio, std.os.Libc } fails { std.sys.IoError } {
    let input = std.sys.Stdio.read_all_bytes(1048576)?
    let cases = std.json.decode_bytes<Vec<str>>(input.view_of()) catch { _ => { return 2 } }
    let dirs = std.json.encode(system_path()?)
    std.sys.Stdio.write_out("[$dirs,${is_wsl()}]\n")?
    for s in cases {
        let pair = resolve_symlink_write_paths(s)
        let w = std.json.Writer.new()
        w.begin_array()
        w.value(metadata(s))
        w.value(pair.read_path)
        w.value(pair.write_path)
        w.value(normalized(s))
        w.value(paths_match_after_normalization(s, "real/text"))
        w.value(paths_match_after_normalization(s, "missing"))
        w.value(normalize_for_native_workdir(s))
        w.value(replace_path_and_deduplicate([s.clone(),"a","a/.","b","./a"],"a","b"))
        w.value(opened(s,.Read))
        w.value(opened(s,.ReadNoFollow))
        w.value(system_executable(s))
        w.end_array()
        std.sys.Stdio.write_out(std.json.Writer.finish(move w))?
        std.sys.Stdio.write_out("\n")?
    }
    let replaces = ["replace","replace_link","pipe","real","newfile"]
    for s in replaces { std.sys.Stdio.write_out("${opened(s,.Replace)}\n")? }
    let writes = ["nested/child/atomic","atomic_link","real","real/text/child"]
    for s in writes { std.sys.Stdio.write_out("${atomic(s)}\n")? }
    0
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp).resolve()
    (stage / "src").mkdir()
    (stage / "Cargo.toml").write_text(f"""
[package]
name="path-utils-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-utils-path={{path={json.dumps(str(root / "utils/path-utils"))}}}
serde_json="1"
""")
    (stage / "src/main.rs").write_text(rust)
    (stage / "package.blood").write_text('Package {name:"probe", entry:"probe.main", ffi: Ffi {symbols: ["open"]}}\n')
    code = (
        "\n".join(u["source"] for u in units)
        .replace("codex_utils_absolute_path", "probe.paths")
        .replace("codex_utils_path", "probe")
    )
    (stage / "main.blood").write_text(code + probe)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    subprocess.run(
        ["cargo", "build", "--quiet", "--offline", "--target-dir", "target"],
        cwd=stage,
        check=True,
    )
    cases = [
        "",
        ".",
        "..",
        "/",
        "./a",
        "a",
        "a/./",
        "a//",
        "missing",
        "missing/.",
        "./missing",
        "x/../missing",
        "real",
        "real/",
        "real/text",
        "real/text/.",
        "real/text/",
        "real/text/..",
        "real/text/../text",
        "real/text/./.",
        "real/text/child",
        "real/../real/text",
        "real/猫",
        "dirlink/text",
        "dangling",
        "link",
        "absolute",
        "cycle",
        "pipe",
        "long0",
        "sh",
        "git",
        "env",
        "../sh",
        "/bin/sh",
        "fake-tool",
        "no-such-tool",
        "name:with:colon",
    ]
    (stage / "real").mkdir()
    (stage / "real/text").write_text("data")
    (stage / "real/猫").write_text("unicode")
    (stage / "dirlink").symlink_to("real")
    (stage / "dangling").symlink_to("absent")
    (stage / "link").symlink_to("dirlink/text")
    (stage / "absolute").symlink_to(stage / "real/text")
    (stage / "cycle").symlink_to("cycle2")
    (stage / "cycle2").symlink_to("cycle")
    for i in reversed(range(64)):
        (stage / f"long{i}").symlink_to(f"long{i + 1}" if i < 63 else "link")
    os.mkfifo(stage / "pipe")
    (stage / "fake-tool").write_text("fixture")
    (stage / "fake-tool").chmod(0o755)

    def run(binary):
        for p in ["replace", "target-file", "original"]:
            (stage / p).write_text("unmodified")
        (stage / "replace_link").symlink_to("target-file")
        (stage / "atomic_link").symlink_to("original")
        env = {**os.environ, "PATH": str(stage)}
        output = subprocess.check_output(
            [stage / binary],
            cwd=stage,
            input=json.dumps(cases),
            text=True,
            env=env,
            timeout=15,
        )
        assert (stage / "original").read_text() == "unmodified"
        assert (stage / "replace_link").is_symlink()
        assert not (stage / "atomic_link").is_symlink()
        for f in ["replace", "target-file", "newfile"]:
            assert (stage / f).read_bytes() == b""
        for f in ["nested/child/atomic", "atomic_link"]:
            assert (stage / f).read_text() == "ok 猫"
            assert (stage / f).stat().st_mode & 0o777 == 0o600
        for f in ["replace_link", "newfile", "atomic_link", "nested/child/atomic"]:
            (stage / f).unlink()
        return [json.loads(line) for line in output.splitlines()]

    expected = run("target/debug/path-utils-oracle")
    actual = run("probe")
    assert len(expected) == len(actual) == len(cases) + 10
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        if a != b:
            raise AssertionError(
                (i, cases[i - 1] if 0 < i <= len(cases) else "metadata or write", a, b)
            )
    print(
        f"{len(cases)} path cases, trusted search path and 9 write attempts matched Rust"
    )
