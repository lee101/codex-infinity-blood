"""Run POSIX path resolution against the source crate and the compiled Blood library."""

import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
ns = "codex_utils_absolute_path"
generated = subprocess.check_output(
    [compiler, "package", root, ns.replace("_", "-"), ns]
)
if generated != Path("crates", ns, "lib.blood").read_bytes():
    raise SystemExit("Stale generated absolute path package")
oracle = r"""
use codex_utils_absolute_path::*;
use std::path::Path;
use ts_rs::TS;
fn main() {
    println!("{}",serde_json::to_string(&schemars::schema_for!(AbsolutePathBuf)).unwrap());
    println!("{}",serde_json::to_string(&AbsolutePathBuf::decl()).unwrap());
    let cases: Vec<String> = serde_json::from_reader(std::io::stdin()).unwrap();
    for path in cases {
        let base = AbsolutePathBuf::from_absolute_path_checked("/work/tree").unwrap();
        let raw = serde_json::to_string(&path).unwrap();
        let p = AbsolutePathBuf::from_absolute_path(&path).unwrap();
        let unguarded = serde_json::from_str::<AbsolutePathBuf>(&raw).ok();
        let guarded = {
            let _guard = AbsolutePathBufGuard::new(base.as_path());
            AbsolutePathBufGuard::with_home_directory(Path::new("/custom"), ||
                serde_json::from_str::<AbsolutePathBuf>(&raw).unwrap())
        };
        println!("{}",serde_json::to_string(&serde_json::json!([
            p, AbsolutePathBuf::relative_to_current_dir(&path).unwrap(),
            AbsolutePathBuf::from_absolute_path_checked(&path).ok(),
            base.join(&path), base.join_literal(Path::new(&path)), p.parent(),
            p.ancestors().collect::<Vec<_>>(), unguarded, guarded,
            normalize_windows_device_path(&path), p.canonicalize().ok(),
            canonicalize_preserving_symlinks(Path::new(&path)).ok(),
            canonicalize_existing_preserving_symlinks(Path::new(&path)).ok(),
            p.normalize_system_aliases().ok()
        ])).unwrap());
    }
}
"""
driver = r"""
namespace codex_utils_absolute_path
priv fn checked(path: str) -> Option<AbsolutePathBuf> needs { std.sys.Env } {
    let p = AbsolutePathBuf.from_absolute_path_checked(path) catch { _ => { return .None } }
    .Some(move p)
}
priv fn physical(p: AbsolutePathBuf) -> Option<AbsolutePathBuf> needs { std.sys.Fs } {
    let resolved = p.canonicalize() catch { _ => { return .None } }
    .Some(move resolved)
}
priv fn logical(s: str, strict: bool) -> Option<str> needs { std.sys.Fs, std.sys.Env } {
    if strict {
        let p = canonicalize_existing_preserving_symlinks(s) catch { _ => { return .None } }
        return .Some(move p)
    }
    let p = canonicalize_preserving_symlinks(s) catch { _ => { return .None } }
    .Some(move p)
}
priv fn aliases(p: AbsolutePathBuf) -> Option<AbsolutePathBuf> needs { std.sys.Fs } {
    let a = p.normalize_system_aliases() catch { _ => { return .None } }
    .Some(move a)
}
priv fn decode(raw: str) -> Option<AbsolutePathBuf> {
    let p = std.json.decode<AbsolutePathBuf>(raw) catch { _ => { return .None } }
    .Some(move p)
}
pub fn main() -> u8 needs { std.sys.Fs, std.sys.Env, std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out(AbsolutePathBuf.json_schema())?
    std.sys.Stdio.write_out("\n")?
    std.sys.Stdio.write_out(std.json.encode(AbsolutePathBuf.ts_decl()))?
    std.sys.Stdio.write_out("\n")?
    let data = std.sys.Stdio.read_all_bytes(1048576)?
    let text = data.to_str() catch { _ => { return 1 } }
    let cases = std.json.decode<Vec<str>>(text) catch { _ => { return 2 } }
    let base = AbsolutePathBuf.from_absolute_path_checked("/work/tree")?
    let guard = AbsolutePathBufGuard.new("/work/tree").with_home_directory("/custom")
    for s in cases {
        let raw = std.json.encode(s)
        let p = AbsolutePathBuf.from_absolute_path(s)?
        let guarded = guard.deserialize(raw) catch { _ => { return 3 } }
        let w = std.json.Writer.new()
        w.begin_array()
        w.value(p)
        w.value(AbsolutePathBuf.relative_to_current_dir(s)?)
        w.value(checked(s))
        w.value(base.join(s))
        w.value(base.join_literal(s))
        w.value(p.parent())
        w.value(p.ancestors())
        w.value(decode(raw))
        w.value(guarded)
        w.value(normalize_windows_device_path(s))
        w.value(physical(p))
        w.value(logical(s,false))
        w.value(logical(s,true))
        w.value(aliases(p))
        w.end_array()
        let line = std.json.Writer.finish(move w)
        std.sys.Stdio.write_out(line)?
        std.sys.Stdio.write_out("\n")?
    }
    0
}
"""
with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    (stage / "Cargo.toml").write_text(f"""
[package]
name="paths-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-utils-absolute-path={{path={json.dumps(str(root / "utils/absolute-path"))}}}
serde_json="1"
schemars="0.8.22"
ts-rs="11"
""")
    (stage / "src/main.rs").write_text(oracle)
    (stage / "package.blood").write_text(
        f'Package {{ name: "{ns}", version: "0.1.0", entry: "{ns}.main" }}\n'
    )
    (stage / "library.blood").write_bytes(generated)
    (stage / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", "target"], cwd=stage, check=True
    )
    (stage / "real/child").mkdir(parents=True)
    (stage / "real/file").write_text("test")
    (stage / "link").symlink_to("real/child")
    (stage / "missing").symlink_to("absent")
    (stage / "cycle").symlink_to("cycle")
    cases = [
        "",
        "/",
        "//",
        ".",
        "..",
        "~",
        "~///work",
        r"~\work",
        "~someone",
        "..//../../",
        "~/cat/..",
        "/tmp",
        "/tmp/../tmp",
        "/猫/🐈",
        "/雪/../x",
        r"\\?\D:\dir",
        r"\\.\C:/folder",
        r"\\?\UNC\server\folder",
        r"\\.\UNC\server\folder",
        r"\\?\GLOBALROOT\Device",
        "/a/./b//c/../d",
    ]
    nodes = [
        "link",
        "link/..",
        "link/../file",
        "link/missing/child",
        "missing",
        "cycle",
        "real/file/",
        "real/file/.",
        "real/file/../file",
        "real/file/./../..",
        "real/file/./file",
        "real/file/a",
        "real/child",
        "absent/../real",
        "real/file/..",
    ]
    cases += nodes + [str(stage) + "/" + s for s in nodes]
    cases += [
        "/".join(parts)
        for parts in itertools.product(
            ["", ".", "..", "~", "猫", "ab", "🚀", "x.y"], repeat=3
        )
    ]
    payload = json.dumps(cases, ensure_ascii=False).encode()

    def run(path):
        result = subprocess.check_output(
            [stage / path],
            cwd=stage,
            input=payload,
            timeout=40,
            env={"HOME": str(stage / "real"), "PATH": "/usr/bin:/bin"},
        )
        return [json.loads(line) for line in result.splitlines()]

    expected = run("target/debug/paths-oracle")
    actual = run("probe")
    if expected[:2] != actual[:2]:
        raise ValueError((expected[:2], actual[:2]))
    for s, x, y in zip(cases, expected[2:], actual[2:], strict=True):
        for i, (left, right) in enumerate(zip(x, y, strict=True)):
            if left != right:
                raise ValueError((s, i, left, right))
    print(f"{len(cases) * 14} path results plus JSON schema and TypeScript matched")
