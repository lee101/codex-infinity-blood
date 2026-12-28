"""Compare native plugin discovery with the trusted Rust workspace, offline."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from rust_oracle import compile_oracle

workspace = Path(sys.argv[1]).resolve()
cib = Path(sys.argv[2]).resolve()
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    src = base / "oracle.rs"
    oracle = base / "oracle"
    src.write_text("""
fn main() {
    let root = std::env::args_os().nth(1).unwrap();
    let found = codex_utils_plugins::find_plugin_manifest_path(std::path::Path::new(&root));
    println!("{}", serde_json::to_string(&found).unwrap());
}
""")
    compile_oracle(workspace, ["codex-utils-plugins", "codex-protocol"], src, oracle)
    root = base / "demo"
    root.mkdir()
    manifest = root / "plugin.json"
    legacy = [root / f".{name}-plugin" / "plugin.json"
              for name in ("codex", "claude", "cursor")]
    cases = []

    def check(label):
        def run(cmd):
            return json.loads(subprocess.check_output(cmd, timeout=5))

        expected = run([oracle, root])
        actual = run([cib, "plugin-id", "manifest", root])
        assert actual == expected, (label, actual, expected)
        cases.append(label)

    check("empty")
    for path in reversed(legacy):
        path.parent.mkdir()
        path.touch()
        check(path.parent.name)
    schema = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    for contents in [
        b'{"name":"npm"}', b'not JSON', b'\xff', b'[]',
        json.dumps({"$schema": schema}).encode(),
        json.dumps({"$schema": schema.replace("1.0", "2.0")}).encode(),
        b'{"$schema":"https://agent-plugins.org/schemas-other/"}',
        b'{"$schema":"https://agent-plugins.org/schemas/a","$schema":false}',
        b'{"$schema":false,"\\u0024schema":"https://agent-plugins.org/schemas/b"}',
        b'{"$schema":"https://agent-plugins.org/schemas/a"} garbage',
        b'{"$schema":"https://agent-plugins.org/schemas/a","n":1e400}',
        *(b'{"$schema":"https://agent-plugins.org/schemas/a","n":' +
          b'[' * depth + b'0' + b']' * depth + b'}' for depth in (125, 126, 127, 128)),
    ]:
        manifest.write_bytes(contents)
        check(contents)
    manifest.unlink()
    manifest.mkdir()
    check("directory")
    manifest.rmdir()
    os.mkfifo(manifest)
    check("fifo")
    manifest.unlink()
    manifest.symlink_to(legacy[0])
    check("root symlink")
    manifest.unlink()
    for path in legacy[:2]:
        path.unlink()
        path.symlink_to(legacy[-1])
        check("legacy file symlink")
        path.unlink()
        path.parent.rmdir()
        path.parent.symlink_to(legacy[-1].parent, target_is_directory=True)
        check("legacy directory symlink")
        path.parent.unlink()
    print(f"Rust/Blood plugin discovery: {len(cases)} cases matched")
