"""Compare native template output and diagnostics with trusted Codex source."""

import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler = sys.argv[1:]
source = (Path(root) / "utils/template/src/lib.rs").resolve()
cases = [
    ("", []),
    ("a{{ b }}", ["b=猫🦀"]),
    ("a{{x}}{{x}}", ["x=a=b"]),
    ("{{x}}", ["x={{y}}"]),
    ("💡{{foo", []),
    ("{{ a {{ b }} }}", []),
    ("{{   }}", []),
    ("{{b}}{{a}}", ["z=1"]),
    ("{{a}}", ["x=1", "x=2"]),
    ("{{ a }}", ["a=1", "b=3", "a=2"]),
    ("{{\u2003a\u2003}}", ["a=m"]),
    ("{{a}}", ["a=1", "z=2", "b=3"]),
]
for left, middle, right in itertools.product(
    range(1, 6), ("", "x", " 猫 "), range(1, 6)
):
    cases.append(("🧪" + "{" * left + middle + "}" * right, ["x=ok", "猫=val"]))
with tempfile.TemporaryDirectory(dir=".") as tmp:
    stage = Path(tmp).resolve()
    output = stage / "placeholders.blood"
    with output.open("w") as sink:
        subprocess.run(
            [
                compiler,
                "display",
                source,
                "codex_utils_template",
                "Segment",
                "TemplateError",
                "parse_placeholder",
                "build_variable_map",
                "TemplateRenderError",
            ],
            stdout=sink,
            check=True,
        )
    code = f"#[path={json.dumps(str(source))}] mod tpl;\n"
    code += """
fn check(text:&str, args:&[(&str,&str)]) {
    match tpl::render(text,args.iter().copied()) {
        Ok(value)=>println!("ok{value}"),
        Err(message)=>println!("err{message}"),
    }
}
fn main() {
"""
    for text, args in cases:
        values = ",".join(
            "("
            + ",".join(json.dumps(x, ensure_ascii=False) for x in item.split("=", 1))
            + ")"
            for item in args
        )
        code += f"check({json.dumps(text, ensure_ascii=False)},&[{values}]);\n"
    binary = stage / "oracle"
    subprocess.run(
        ["rustc", "-Adead_code", "--edition=2024", "-", "-o", binary],
        input=code + "}",
        check=True,
        text=True,
    )
    results = subprocess.check_output([binary], text=True).splitlines()
    tests = [
        "namespace codex_infinity_blood",
        "",
        'test "Codex template diagnostics and escaping" {',
    ]
    for (text, args), expected in zip(cases, results, strict=True):
        ctor = "Ok" if expected.startswith("ok") else "Err"
        value = expected[2:] if ctor == "Ok" else expected[3:]
        quoted = json.dumps(text, ensure_ascii=False)
        params = json.dumps(["render", *args], ensure_ascii=False)
        result = json.dumps(value, ensure_ascii=False)
        tests.append(
            f"    assert render_template({quoted}, {params}) == .{ctor}({result})"
        )
    tests.append("}")
    dest = stage / "template_parity.blood"
    dest.write_text("\n".join(tests) + "\n")
    dest.replace(dest.name)
    output.replace(Path("crates/codex_utils_template") / output.name)
    print(len(cases), "template comparisons")
