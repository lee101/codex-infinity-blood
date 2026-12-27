"""Compare generated models with Serde using fixtures derived from the Rust schema."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
package = "codex-backend-openapi-models"
src = Path(root).resolve() / package
source = subprocess.check_output([compiler, "package", root, package, "probe"]).decode()
if (
    source.replace("namespace probe", "namespace codex_backend_openapi_models")
    != Path("crates/codex_backend_openapi_models/lib.blood").read_text()
):
    raise SystemExit("stale OpenAPI models")

records, enums = {}, {}
for path in sorted((src / "src/models").glob("*.rs")):
    text = path.read_text()
    for name, body in re.findall(r"pub struct (\w+) \{(.*?)\n\}", text, re.DOTALL):
        names = re.findall(r"pub (\w+): ", body)
        fields = {}
        for attrs, field, ty in re.findall(
            r"(.*?)pub (\w+): ([^\n]+),", body, re.DOTALL
        ):
            key = re.search(r'rename = "(\w+)"', attrs)
            fields[key[1] if key else field] = ty
        assert len(fields) == len(names)
        records[name] = fields
    for name, body in re.findall(r"pub enum (\w+) \{(.*?)\n\}", text, re.DOTALL):
        enums[name] = re.findall(r'rename = "(\w+)"', body)
assert len(records) == 45 and len(enums) == 2


def sample(ty):
    ty = ty.removeprefix("models::")
    if ty.startswith(("Option<", "Box<")):
        return sample(ty.split("<", 1)[1][:-1])
    if ty.startswith("Vec<"):
        return [sample(ty[4:-1])]
    if ty.startswith("std::collections::"):
        return {k: sample(ty.split(", ")[1][:-1]) for k in ["z", "a"]}
    if ty in records:
        return {k: sample(v) for k, v in records[ty].items()}
    if ty in enums:
        return enums[ty][0]
    return {
        "String": 'héllo "world"',
        "i64": 9007199254740993,
        "i32": -42,
        "f64": 1.25,
        "bool": True,
        "serde_json::Value": {"x": [1, False, None]},
    }[ty]


rust = """use codex_backend_openapi_models::models::{*,analytics::*};
fn main(){
"""
probe = r"""
fn check<T: std.Json>(s: str) -> str {
    let value = std.json.decode<T>(s) catch { _ => { return "ERROR" } }
    std.json.encode(value)
}
fn emit(s: str) needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out(s)?
    std.sys.Stdio.write_out("\n")?
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
"""
labels = []
for name in sorted(records.keys() | enums.keys()):
    if f"pub fn {name}.default()" in source:
        labels.append((name, "default"))
        rust += (
            f'println!("{{}}",serde_json::to_string(&{name}::default()).unwrap());\n'
        )
        probe += f"    emit(std.json.encode({name}.default()))?\n"
    ctor = re.search(rf"pub fn {name}\.new\((.*?)\)", source)
    if ctor:
        args = re.findall(r"move v_\w+: ([^,]+)", ctor[1])
        defaults = {"str": '""', "bool": "false", "i32": "0", "i64": "0"}
        vals = [
            defaults.get(
                t,
                "[]"
                if t.startswith("Vec<")
                else ".None"
                if t.startswith("Option<")
                else t + ".default()",
            )
            for t in args
        ]
        labels.append((name, "new"))
        rust_args = ",".join(["Default::default()"] * len(args))
        rust += f'println!("{{}}",serde_json::to_string(&{name}::new({rust_args})).unwrap());\n'
        probe += f"    emit(std.json.encode({name}.new({', '.join(vals)})))?\n"
    if name in enums:
        cases = [*enums[name], "future", None, 2]
    else:
        obj = sample(name)
        assert obj
        cases = [{}, obj, {**obj, "future": 1}, {k: None for k in obj}, None]
        cases += [{**obj, k: None} for k in obj]
        cases += [{a: v for a, v in obj.items() if a != k} for k in obj]
    inputs = [json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in cases]
    if name in records:
        k = next(iter(obj))
        inputs.append('{"' + k + '":null,' + inputs[1][1:])
    fixtures = ",".join(f'r##"{raw}"##' for raw in inputs)
    labels.extend((name, raw) for raw in inputs)
    rust += f'for s in [{fixtures}] {{println!("{{}}",serde_json::from_str::<{name}>(s).map(|x|serde_json::to_string(&x).unwrap()).unwrap_or_else(|_|"ERROR".into()));}}\n'
    probe += f"    for s in [{fixtures}] {{ emit(check<{name}>(s))? }}\n"

with tempfile.TemporaryDirectory() as tmp:
    wd = Path(tmp)
    (wd / "Cargo.toml").write_text(f"""
[package]
name="model-parity"
version="0.0.0"
edition="2024"
[dependencies]
{package}={{path={json.dumps(str(src))}}}
serde_json="1"
""")
    (wd / "src").mkdir()
    (wd / "src/main.rs").write_text(rust + "}\n")
    (wd / "package.blood").write_text('Package { name:"probe",entry:"probe.main" }\n')
    (wd / "main.blood").write_text(source + probe + "}\n")
    subprocess.run([blood, "build", "-o", "probe"], cwd=wd, check=True)
    actual = subprocess.check_output(["./probe"], cwd=wd, text=True).splitlines()
    expected = subprocess.check_output(
        [
            "cargo",
            "run",
            "--quiet",
            "--offline",
            "--target-dir",
            Path("target/openapi").resolve(),
        ],
        cwd=wd,
        text=True,
    ).splitlines()
    assert len(labels) == 809
    for label, got, want in zip(labels, actual, expected, strict=True):
        if (
            label[0] in records
            and any("BTreeMap" in t for t in records[label[0]].values())
            and want != "ERROR"
            and got != "ERROR"
        ):
            for key, value in json.loads(got).items():
                if isinstance(value, dict) and "a" in value:
                    assert list(value) == sorted(value), (label, key)
        if got != want and (
            "ERROR" in (got, want) or json.loads(got) != json.loads(want)
        ):
            raise SystemExit(f"{label}: Blood {got}, Rust {want}")
    print(f"{len(labels)} Serde comparisons across {len(records) + len(enums)} models")
