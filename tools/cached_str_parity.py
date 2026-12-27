"""Compare Rust's cached strings and instruction projection with native Blood."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root, compiler, blood = sys.argv[1:]
rs = Path(root)
fresh = subprocess.check_output(
    [compiler, "package", root, "codex-utils-cached-str", "codex_utils_cached_str"]
)
assert fresh == Path("crates/codex_utils_cached_str/lib.blood").read_bytes()
assert (
    subprocess.check_output(
        [
            compiler,
            "model-instructions",
            root,
            "codex_infinity_blood.model_instructions",
        ]
    )
    == Path("model_instructions.blood").read_bytes()
)
protocol = (rs / "protocol/src/openai_models.rs").read_text()
manager = (rs / "models-manager/src/model_info.rs").read_text()
rust = r"""
use serde::{Deserialize,Deserializer};
use serde::de::Error as _;
use codex_utils_cached_str::CodexCachedStr;
use ts_rs::TS;
use std::io::BufRead;
#[derive(Deserialize)]
pub struct ModelInfo { slug:String, model_messages:Option<ModelMessages> }
#[derive(Default,Deserialize)]
struct ModelMessages { instructions_template:Option<CodexCachedStr> }
#[derive(Deserialize)]
struct Response {
    #[serde(deserialize_with="deserialize_model_infos_with_legacy_base")]
    models:Vec<ModelInfo>
}
fn main() {
    type S = CodexCachedStr;
    std::panic::set_hook(Box::new(|_|{}));
    for f in [S::decl,S::decl_concrete,S::inline_flattened] {
        assert!(std::panic::catch_unwind(f).is_err());
    }
    println!("{}",serde_json::json!([schemars::schema_for!(S), S::name(), S::inline()]));
    for raw in std::io::stdin().lock().lines() {
        let line = raw.unwrap();
        if let Ok(s)=serde_json::from_str::<S>(&line) {
            println!("{}",serde_json::json!([s,format!("{s:?}"),s.to_string()]));
        } else if let Ok(c)=serde_json::from_str::<Response>(&line) {
            let rows:Vec<_>=c.models.into_iter().map(|m|{
                let mut text=m.model_messages.unwrap().instructions_template.unwrap();
                let original=text.clone();
                strip_personality_section(&mut text);
                (m.slug,original,text)
            }).collect();
            println!("{}",serde_json::to_string(&rows).unwrap());
        } else { println!("null"); }
    }
}
"""
rust += protocol[
    protocol.index(
        "#[derive(Deserialize)]\nstruct ModelInfoWithLegacyBaseInstructions"
    ) : protocol.index("/// Serializes catalog models")
]
rust += protocol[
    protocol.index("pub fn deserialize_model_infos_with_legacy_base") : protocol.index(
        "// convert ModelInfo to ModelPreset"
    )
]
rust += next(
    line
    for line in manager.splitlines()
    if line.startswith("const PERSONALITY_SECTION_HEADER")
)
rust += manager[
    manager.index("fn strip_personality_section") : manager.index(
        "/// Model slugs routed"
    )
]
driver = r"""
test "hash collision survives swap removal" {
    let t = Table { buckets: Map.new<u64,Vec<u64>>(), slots: Vec.new_linear<Slot>(), bytes: 0 }
    let a = intern(mut t,7,"first value")
    let b = intern(mut t,7,"other value")
    assert a.id != b.id
    let id = a.id
    std.sync.Shared.release(move a.value)
    reap(mut t,7,id)
    let c = intern(mut t,7,"other value")
    assert b.id == c.id && t.slots.len() == 1
    std.sync.Shared.release(move b.value)
    std.sync.Shared.release(move c.value)
    Vec.drain_with(move t.slots) { move slot => std.sync.Shared.release(move slot.value) }
}
test "primitive type errors" {
    assert (CodexCachedStr.ts_decl() catch { PrimitiveTypeError.CannotDeclare => "ok", _ => "bad" }) == "ok"
    assert (CodexCachedStr.ts_decl_concrete() catch { PrimitiveTypeError.CannotDeclare => "ok", _ => "bad" }) == "ok"
    assert (CodexCachedStr.ts_inline_flattened() catch { PrimitiveTypeError.CannotFlatten => "ok", _ => "bad" }) == "ok"
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let p = StringPool.new()
    defer StringPool.close(move p)
    let input = std.sys.Stdio.read_all_bytes(1048576)?
    let text = input.to_str() catch { _ => { return } }
    std.sys.Stdio.write_out("[${CodexCachedStr.json_schema()},${std.json.encode(CodexCachedStr.ts_name())},${std.json.encode(CodexCachedStr.ts_inline())}]\n")?
    for line in std.text.lines(text) {
        if line.is_empty() { continue }
        let s = CodexCachedStr.decode(p,line) catch { _ => { return } }
        defer CodexCachedStr.close(move s)
        std.sys.Stdio.write_out("[${s.encode()},${std.json.encode(s.debug())},${std.json.encode("$s")}]\n")?
    }
}
"""
values = ["", "1234567", "éééé", "'\"\\", "a\u0301🙂\u200b", "line\r\n", "x" * 8192]
values += [chr(i) for i in range(256)]
values += [chr(i) for i in range(256, 0x110000, 401) if not 0xD800 <= i <= 0xDFFF]
cases = [
    json.loads(
        subprocess.check_output(
            [
                "git",
                "show",
                "4ec2de16db526d43d6f3487590b404b21714dd7d:codex-rs/models-manager/models.json",
            ],
            cwd=root,
        )
    )
]
for value in [
    "",
    None,
    "é\r\n# Personality\r\n## Nested\r\n#\tNext\n# Personality\n",
    "# Personality\r",
    "# Personality\n#text\n#\n",
]:
    cases.append(
        {
            "models": [
                {
                    "slug": "x",
                    "base_instructions": "legacy",
                    "model_messages": {"instructions_template": value},
                }
            ]
        }
    )
cases.extend(
    [
        {"models": [{"slug": "x", "base_instructions": "legacy"}]},
        {"models": [{"slug": "x"}]},
        {"models": [{"slug": "x", "base_instructions": 12}]},
        {"models": [{"slug": "x", "base_instructions": "secret text"}, {"slug": "b"}]},
    ]
)


def lines(items):
    return "".join(json.dumps(s) + "\n" for s in items).encode()


def decode(raw):
    return [json.loads(line) for line in raw.split(b"\n") if line]


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    shutil.copytree(rs / "utils/cached-str/src", stage / "src")
    (stage / "src/main.rs").write_text(rust)
    (stage / "Cargo.toml").write_text("""[package]
name="codex-utils-cached-str"
version="0.0.0"
edition="2024"
[dependencies]
ts-rs="=11.1.0"
schemars="=0.8.22"
serde={version="=1.0.228",features=["derive","rc"]}
serde_json="=1.0.157"
string_cache="=0.11.0"
""")
    (stage / "package.blood").write_text(
        'Package { name: "codex_utils_cached_str", version: "0.1.0", entry: "codex_utils_cached_str.main" }'
    )
    (stage / "lib.blood").write_text(fresh.decode() + driver)
    subprocess.run([blood, "test"], cwd=tmp, check=True)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=tmp, check=True)
    observed = decode(
        subprocess.check_output(["./probe"], cwd=tmp, input=lines(values))
    )
    subprocess.run(
        ["cargo", "test", "--lib", "--offline", "--quiet"], cwd=tmp, check=True
    )
    expected = decode(
        subprocess.check_output(
            ["cargo", "run", "--offline", "--quiet"],
            cwd=tmp,
            input=lines(values + cases),
        )
    )
    assert len(observed) == len(values) + 1
    for i, row in enumerate(observed):
        assert row == expected[i], (i, row, expected[i])
    for case, rows in zip(cases, expected[len(observed) :], strict=True):
        for slug, literal, stripped in rows or [("x", None, None)]:
            for flags, want in [([], literal), (["--no-personality"], stripped)]:
                r = subprocess.run(
                    ["./cib", "model-instructions", *flags, slug],
                    input=lines([case]),
                    capture_output=True,
                )
                if rows is None:
                    assert (
                        r.returncode == 2 and not r.stdout and b"secret" not in r.stderr
                    )
                else:
                    assert r.returncode == 0 and r.stdout == want.encode(), (
                        slug,
                        flags,
                    )
print(f"Rust/Blood parity passed for {len(values)} strings and {len(cases)} catalogs")
