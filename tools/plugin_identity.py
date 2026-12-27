"""Build identity constructors and check both variants against trusted Rust."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

base = Path(sys.argv[1]) / "core-plugin-common/src"
namespace = "codex_infinity_blood.plugin"
adapters = """
pub fn local(plugin_id: String) -> PluginIdentity {
    PluginIdentity::Local { plugin_id }
}
pub fn remote(remote_plugin_id: String) -> PluginIdentity {
    PluginIdentity::Remote { remote_plugin_id }
}
"""
with tempfile.TemporaryDirectory(dir=".") as tmp:
    stage = Path(tmp).resolve()
    source = stage / "identity.rs"
    source.write_text((base / "identity.rs").read_text() + adapters)
    compiler = sys.argv[2]
    code = subprocess.check_output([compiler, "module", source, namespace], text=True)
    code += subprocess.check_output(
        [
            compiler,
            "wire",
            base / "installed.rs",
            namespace,
            "RemotePluginInstallMetadata",
        ],
        text=True,
    )
    cases = [
        (ctor, value)
        for ctor in ("remote", "local")
        for value in [
            "",
            "app@market",
            "猫",
            "emoji 🦀",
            "a-b",
            "plugins.example",
            'q"r',
        ]
    ]
    oracle = source.read_text() + "fn main() {\n"
    for ctor, value in cases:
        key = json.dumps(value, ensure_ascii=False)
        oracle += f'println!("{{}}", {ctor}({key}.to_owned()).as_str());\n'
    binary = stage / "oracle"
    subprocess.run(
        ["rustc", "--edition=2024", "-", "-o", binary],
        input=oracle + "}",
        text=True,
        check=True,
    )
    results = subprocess.check_output([binary], text=True).splitlines()
    code += f'\nnamespace {namespace}\n\ntest "plugin identities match Codex" {{\n'
    for (ctor, value), expected in zip(cases, results, strict=True):
        key = json.dumps(value, ensure_ascii=False)
        result = json.dumps(expected, ensure_ascii=False)
        code += f"    assert {ctor}({key}).as_str() == {result}\n"
    dest = stage / "plugin_identity.blood"
    dest.write_text(code + "}\n")
    dest.replace(dest.name)

with tempfile.TemporaryDirectory(dir=".") as tmp:
    stage = Path(tmp).resolve()
    rust = (base / "plugin_id.rs").read_text()
    start = rust.index("pub fn validate_plugin_segment(")
    end = rust.index("\n}", start) + 2
    source = stage / "validator.rs"
    wrapper = """
pub fn validate_key(plugin: &str, market: &str) -> Result<(), String> {
    validate_plugin_segment(plugin, "plugin name")?;
    validate_plugin_segment(market, "marketplace name")?;
    Ok(())
}
"""
    source.write_text(rust + wrapper)
    code = subprocess.check_output(
        [compiler, "slice", source, namespace, "validate_key"], text=True
    )
    checks = [
        ("acme.tools", "marketplace"),
        ("acme", "market.place"),
        ("acme", "marketplace_name-1"),
        ("", "market"),
        ("a", ""),
        (".", "market"),
        ("a", ".."),
        ("a/b", "market"),
        ("a@b", "market"),
        ("a.", "market"),
        (".a", "market"),
        ("a..b", "market"),
        ("猫", "market"),
    ]
    oracle = rust[start:end] + wrapper + "fn main(){\n"
    for plugin, market in checks:
        args = ", ".join(json.dumps(x, ensure_ascii=False) for x in (plugin, market))
        oracle += f'println!("{{:?}}", validate_key({args}));\n'
    binary = stage / "validator"
    subprocess.run(
        ["rustc", "--edition=2024", "-", "-o", binary],
        input=oracle + "}",
        text=True,
        check=True,
    )
    results = subprocess.check_output([binary], text=True).splitlines()
    code += '\ntest "plugin validation matches Rust" {\n'
    for (plugin, market), expected in zip(checks, results, strict=True):
        args = ", ".join(json.dumps(x, ensure_ascii=False) for x in (plugin, market))
        code += f"    assert validate_key({args}) == .{expected}\n"
    dest = stage / "plugin_validation.blood"
    dest.write_text(code + "}\n")
    dest.replace(dest.name)
