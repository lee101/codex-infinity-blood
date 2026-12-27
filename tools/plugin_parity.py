"""Compare plugin keys, version ordering and installation reads with the Rust package."""

import itertools
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
graph = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-core-plugin-common"])
)
for unit in graph:
    path = Path("crates", unit["namespace"], "lib.blood")
    if path.read_text() != unit["source"]:
        raise SystemExit(f"stale {path}")

rust = r"""
use codex_core_plugin_common::{installed::*,plugin_id::PluginId};
use codex_utils_absolute_path::AbsolutePathBuf;
fn main() {
    let rows: Vec<Vec<String>>=serde_json::from_reader(std::io::stdin()).unwrap();
    for row in rows {
        let arg=&row[1];
        let result = match row[0].as_str() {
            "cmp"=>format!("{:?}", compare_plugin_versions(arg,&row[2])),
            "version"=>validate_plugin_version_segment(arg).err().unwrap_or_default(),
            "key"=>PluginId::parse(arg).map(|id|id.as_key()).unwrap_or_else(|e|e.to_string()),
            "metadata"=>parse_remote_plugin_id(arg).unwrap_or_default(),
            "active"=>active_plugin_version(&AbsolutePathBuf::try_from(std::path::PathBuf::from(arg)).unwrap()).unwrap_or_default(),
            "read"=>match read_remote_plugin_id(arg.as_ref()) {Ok(Some(id))=>id,Ok(None)=>"missing".into(),Err(_)=>"error".into()},
            _=>unreachable!()
        };
        println!("{}",serde_json::to_string(&result).unwrap());
    }
}
"""
driver = r"""
namespace codex_core_plugin_common
pub fn main() -> u8 needs { std.sys.Env, std.sys.Fs, std.sys.Stdio } fails { std.sys.IoError } {
    let raw = std.sys.Stdio.read_all_bytes(4194304)?
    let rows = std.json.decode_bytes<Vec<Vec<str>>>(raw.view_of()) catch { _ => { return 2 } }
    for row in rows {
        let arg = row[1]
        let result = match row[0] {
            "cmp" => match compare_plugin_versions(arg,row[2]) {
                .Less => "Less", .Greater => "Greater", .Equal => "Equal",
            },
            "version" => match validate_plugin_version_segment(arg) {
                .Ok(_) => "", .Err(message) => move message,
            },
            "key" => match PluginId.parse(arg) {
                .Ok(id) => id.as_key(), .Err(message) => std.text.show(message),
            },
            "metadata" => match parse_remote_plugin_id(arg) {
                .Ok(id) => move id, .Err(_) => "",
            },
            "active" => active_plugin_version(codex_utils_absolute_path.AbsolutePathBuf.try_from(arg)?) ?? "",
            "read" => {
                let id = read_remote_plugin_id(arg) catch { _ => { .Some("error") } }
                id ?? "missing"
            },
            _ => { return 3 },
        }
        std.sys.Stdio.write_out("${std.json.encode(result)}\n")?
    }
    0
}
"""
versions = [
    "",
    ".",
    "..",
    "local",
    "dev_2",
    "2",
    "1.0",
    "1.0.0.",
    "01.0.0",
    "0.00.0",
    "2.0.0",
    "10.1.0",
    "18446744073709551615.0.0",
    "18446744073709551616.0.0",
    "1.0.0-",
    "1.0.0+",
    "1.0.0-0.01",
    "1.0.0-00x",
    "1.0.0+a..b",
    "1.0.0+3+1",
    "1.0.0+abc-1",
    "a/b",
    "猫",
    "\n",
    "a b",
    "1.0.0-α",
    "1.0.0-_",
]
versions += [
    "1.0.0" + a + b
    for a, b in itertools.product(
        [
            "",
            "-alpha",
            "-alpha.1",
            "-alpha.2",
            "-alpha.10",
            "-1",
            "-9999999999999999999999999999",
            "-rc.1",
        ],
        ["", "+0", "+00", "+2", "+02", "+10", "+xyz", "+a.1"],
    )
]
rows = [["cmp", x, y] for x, y in itertools.product(versions, repeat=2)]
rows.extend(["version", v] for v in versions)
rows.extend(
    ["key", k]
    for k in [
        "a@b",
        "a.b@market",
        "a@b@c",
        "a@@",
        "@a",
        "a@",
        "a@b.c",
        "no-market",
        "猫@a",
        "..@a",
    ]
)
metadata = [
    "{}",
    "null",
    '[1,"id"]',
    '[1,"id"]junk',
    '[1,"id",3]',
    '[1.0,"id"]',
    '{"schema_version":1,"remote_plugin_id":"x","remote_plugin_id":"y"}',
    '{"schema_version":1,"remote_plugin_id":"x","ignored":false}',
]
metadata += [
    json.dumps(dict(schema_version=n, remote_plugin_id=s))
    for n, s in itertools.product(
        [1, 0, -1, 256, 1.1, "1"],
        ["a", "\u2003猫\u3000", " \n", "a" * 1024, "猫" * 342],
    )
]
rows.extend(["metadata", s] for s in metadata)

with tempfile.TemporaryDirectory() as tmp:
    wd = Path(tmp)
    (wd / "src").mkdir()
    (wd / "src/main.rs").write_text(rust)
    (wd / "Cargo.toml").write_text(f"""[package]
name="plugin-oracle"
edition="2024"
version="0.0.0"
[dependencies]
codex-core-plugin-common={{path={json.dumps(str(root / "core-plugin-common"))}}}
codex-utils-absolute-path={{path={json.dumps(str(root / "utils/absolute-path"))}}}
semver="=1.0.27"
serde_json="1"
""")
    (wd / "package.blood").write_text(
        'Package { name: "codex_core_plugin_common", entry: "codex_core_plugin_common.main" }\n'
    )
    (wd / "main.blood").write_text(driver)
    for unit in graph:
        (wd / (unit["namespace"] + ".blood")).write_text(unit["source"])
    subprocess.run([blood, "build", "-o", "probe"], cwd=wd, check=True)
    subprocess.run(
        ["cargo", "build", "--quiet", "--offline", "--target-dir", "target"],
        cwd=wd,
        check=True,
    )

    for i, contents in enumerate(
        [s.encode() for s in metadata] + [b"\xff", b" " * 16385]
    ):
        path = wd / f"meta{i}"
        path.write_bytes(contents)
        rows.append(["read", str(path)])
    (wd / "alias").symlink_to(wd / "meta2")
    os.mkfifo(wd / "fifo")
    for name in ("alias", "fifo", "missing", "src"):
        rows.append(["read", str(wd / name)])
    for i, items in enumerate(
        [
            [],
            ["2.0.0", "10.0.0"],
            ["2.0.0", "10.0.0", "local"],
            ["1.0.0-rc.3", "1.0.0-rc.12"],
            ["1.0.0+2", "1.0.0+010"],
            ["tagA", "tagB", "bad name", "α"],
            [".hidden", "..a", "a+b"],
        ]
    ):
        folder = wd / f"versions{i}"
        folder.mkdir()
        for item in items:
            (folder / item).mkdir()
        (folder / "999.0.0").symlink_to(wd / "src")
        (folder / "999.0.1").touch()
        rows.append(["active", str(folder)])
    def run(cmd):
        return subprocess.check_output(
            [wd / cmd], input=json.dumps(rows).encode(), cwd=wd, timeout=20
        ).splitlines()

    for row, a, b in zip(
        rows, run("target/debug/plugin-oracle"), run("probe"), strict=True
    ):
        if json.loads(a) != json.loads(b):
            raise SystemExit(f"{str(row)[:140]}: Rust {a[:120]!r} Blood {b[:120]!r}")
    print(
        f"{len(rows)} plugin checks matched Rust including {len(versions) ** 2} ordered version pairs"
    )
