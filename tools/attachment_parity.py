"""Exercise the original store tests and compare Serde with the generated package."""

import itertools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
source = Path(root).resolve() / "attachment-store" / "src"
ns = "codex_attachment_store"
package = Path("crates", ns)
fresh = subprocess.check_output(
    [compiler, "package", root, "codex-attachment-store", ns]
)
if fresh != (package / "lib.blood").read_bytes():
    raise SystemExit("Stale attachment store")

cases = []
for name, digest, size, mime, extra, url in itertools.product(
    [None, "", "cat 🐈.png"],
    [None, "sha256:abc"],
    [None, 0, 2**64 - 1],
    [None, "image/png"],
    [
        None,
        {"kind": "audio"},
        {"duration_ms": 0, "kind": "audio"},
        {"kind": "image", "width": None},
        {"width": 2**32 - 1, "kind": "image", "height": 0},
    ],
    [None, "https://example.test/i?token=private"],
):
    cases.append(
        "m"
        + json.dumps(
            {
                "file_name": name,
                "digest": digest,
                "size_bytes": size,
                "mime_type": mime,
                "format_specific": extra,
                "file_url": url,
            },
            ensure_ascii=False,
        )
    )
for text in [
    "{}",
    '{"unknown":{"width":2}}',
    '{"size_bytes":-1}',
    '{"size_bytes":18446744073709551616}',
    '{"digest":null,"digest":null}',
    '{"file_url":true}',
    "null",
    "false",
]:
    cases.append("m" + text)
for text in [
    "{}",
    '{"kind":"image","width":4294967296}',
    '{"kind":"image","width":-1}',
    '{"kind":"audio","duration_ms":1.5}',
    '{"kind":"Image"}',
    '{"kind":null}',
    '{"kind":"audio","width":false}',
    '{"kind":"image","kind":"audio"}',
    '{"kind":"image","height":1,"height":2}',
    '{"kind":"audio","duration_ms":18446744073709551615}',
]:
    cases.append('m{"format_specific":' + text + "}")
for text in [
    '{"Inline":{"bytes":[]}}',
    '{"Inline":{"bytes":[0,127,128,255]}}',
    '{"File":{"file_id":"file_猫"}}',
    '{"File":{"file_id":"","extra":true}}',
    '{"Inline":{"bytes":[-1]}}',
    '{"Inline":{"bytes":[256]}}',
    '{"Inline":{"bytes":null}}',
    '{"Inline":{"bytes":"abc"}}',
    '{"File":{}}',
    '{"File":{"file_id":false}}',
    '{"File":{"file_id":"a","file_id":"b"}}',
    '{"File":{"file_id":"x"},"Inline":{"bytes":[]}}',
    '{"Other":{}}',
    "{}",
    "null",
]:
    cases.append("u" + text)
rust = r"""
use codex_attachment_store::{AttachmentMetadata, UploadResult};
use std::io::BufRead;
fn check<T:serde::de::DeserializeOwned + serde::Serialize + std::fmt::Debug>(s:&str)->String{
    match serde_json::from_str::<T>(s) {
        Ok(x) => format!("{}\t{x:?}",serde_json::to_string(&x).unwrap()),
        Err(_) => "invalid".to_owned(),
    }
}
fn main() {
    for line in std::io::stdin().lock().lines() {
        let s = line.unwrap();
        println!("{}", if s.starts_with('m') {check::<AttachmentMetadata>(&s[1..])}
                       else {check::<UploadResult>(&s[1..])});
    }
}
"""
driver = r"""
namespace probe
priv fn check<T: std.Json + std.Show>(raw: str) -> str {
    let x = std.json.decode<T>(raw) catch { _ => { return "invalid" } }
    "${std.json.encode(x)}\t$x"
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let input = std.sys.Stdio.read_all_bytes(4194304)?
    for line in std.text.lines(input.to_str() ?? "") {
        if line.is_empty() { continue }
        let result = if line.starts_with("m") { check<codex_attachment_store.AttachmentMetadata>(line[1..line.len()]) }
                     else { check<codex_attachment_store.UploadResult>(line[1..line.len()]) }
        std.sys.Stdio.write_out("$result\n")?
    }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    shutil.copytree(source, stage / "src")
    (stage / "src/main.rs").write_text(rust)
    (stage / "Cargo.toml").write_text("""[package]
name="codex-attachment-store"
version="0.0.0"
edition="2024"
[dependencies]
serde={version="1",features=["derive","rc"]}
serde_json="1"
tracing="0.1"
[dev-dependencies]
pretty_assertions="1"
tokio={version="1",features=["macros","rt","sync"]}
""")
    subprocess.run(
        ["cargo", "test", "--offline", "--quiet", "--lib"], check=True, cwd=stage
    )
    payload = ("\n".join(cases) + "\n").encode()
    expected = subprocess.check_output(
        ["cargo", "run", "--offline", "--quiet"], input=payload, cwd=stage
    )
    shutil.copytree(package, stage / package)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    (stage / "package.blood").write_text(
        'Package { name: "probe", version: "0.1.0", entry: "probe.main", '
        'deps: [Dep { name: "codex_attachment_store", caps: [] }] }\n'
    )
    (stage / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output([stage / "probe"], input=payload, cwd=stage)
    for case, left, right in zip(
        cases, expected.splitlines(), actual.splitlines(), strict=True
    ):
        if left != right:
            raise SystemExit(f"Mismatch {case}\nRust {left!r}\nBlood {right!r}")
    print(f"{len(cases)} attachment wire and redaction cases matched Rust")
