"""Compare generated extension records and wire contracts with Rust offline."""

import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
src = Path(root).resolve() / "ext/items"
graph = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-extension-items"])
)
if graph[-1]["package"] != "codex-extension-items":
    raise SystemExit("missing extension package")
for unit in graph:
    path = Path("crates", unit["namespace"], "lib.blood")
    if path.read_text() != unit["source"]:
        raise SystemExit(f"stale {path}")

sleep = {"kind": "clock.sleep", "id": "clock", "durationMs": 15}
search = {"kind": "web.search", "id": "search", "query": "Rust 🌲"}
image = {
    "kind": "image_gen.generation",
    "id": "image",
    "status": "completed",
    "result": "cG5n",
}
values = [
    None,
    True,
    False,
    0,
    1,
    -1,
    1.5,
    "",
    "foo",
    "文 \n🌲",
    [],
    {},
    [1],
    ["a"],
    [None, {"a": [1, 2]}],
    {"x": {"y": 1}},
]
cases = [*values, sleep, search, image, {"kind": "new.item", "id": "x"}]
for item in [sleep, search, image]:
    for field in item:
        cases.append({k: v for k, v in item.items() if k != field})
        cases.extend({**item, field: v} for v in values)
for n in [2**32, 2**63 - 1, 2**63, 2**64 - 1, 2**64, 1.0]:
    cases.append({**sleep, "durationMs": n})
for key in ["action", "results"]:
    cases.extend({**search, key: v} for v in values)
for kind in ["search", "openPage", "findInPage", "other", "unknown", None, 7]:
    for field, val in itertools.product(["query", "queries", "url", "pattern"], values):
        cases.append({**search, "action": {"type": kind, field: val}})
for key in [
    "fileId",
    "revisedPrompt",
    "transparentBackground",
    "failure",
    "savedPath",
    "savedPathUri",
    "savedPathDisplay",
    "inputImages",
    "imagegenRequestId",
    "generationId",
    "imageMetadata",
]:
    cases.extend({**image, key: v} for v in values)
for file_id, result in itertools.product(values, repeat=2):
    cases.append({**image, "result": result, "fileId": file_id})
for limit, reset in itertools.product(
    values + ["image_gen"], values + [-(2**63), 2**63 - 1, 2**63]
):
    cases.append(
        {
            **image,
            "failure": {
                "type": "usageLimitExceeded",
                "limitId": limit,
                "resetsAt": reset,
            },
        }
    )
for path, uri in itertools.product(
    [
        "/tmp/a",
        r"/\/image.png",
        r"C:\dir\file.png",
        r"\\server\share\x",
        "a",
        "/a\0b",
        "~/img",
        "",
    ],
    [
        None,
        "env://build/a",
        "env://env1/a",
        "file:///tmp/x",
        "env://local/C:/NUL.txt",
        "env://bad host/path",
    ],
):
    cases.append({**image, "savedPath": path, "savedPathUri": uri})
    cases.append(
        {**image, "inputImages": [{"path": path, "pathUri": uri, "sha256": "ab" * 32}]}
    )
cases += [
    {
        **image,
        "fileId": "file-ref",
        "result": None,
        "imagegenRequestId": "private",
        "inputImages": [],
    },
    {
        **image,
        "savedPathDisplay": "display only",
        "imageMetadata": {"links": [None, False, {"amount": 1.5}]},
    },
    {
        **search,
        "action": {"type": "findInPage", "url": "https://example.test", "pattern": "x"},
        "results": [42, {"nested": [True, None]}],
    },
]
for label in [
    0,
    1,
    2,
    3,
    4,
    7,
    -1,
    True,
    1.0,
    None,
    "unknown",
    "search",
    "openPage",
    "findInPage",
]:
    for value in [
        {"type": label},
        [label],
        [label, "x"],
        [label, "x", []],
        [label, "x", "a"],
    ]:
        cases.append({**search, "action": value})
    for value in [{"type": label, "limitId": "x"}, [label, "x", 5]]:
        cases.append({**image, "failure": value})
for value in [["p", None, "sha"], ["p", "sha"], [], [None, None, None]]:
    cases.append({**image, "inputImages": [value]})
cases.extend(
    [
        ["clock.sleep", "x", 10],
        ["clock.sleep", {"id": "x", "durationMs": 10}],
        {"kind": 1, "id": "x", "durationMs": 10},
        ["web.search", "x", "qq", None, None],
        ["web.search", "x", "qq", None],
        ["web.search", "x", "qq"],
        ["image_gen.generation", "x", "completed"],
        [1, "id", 100],
    ]
)
payload = "".join(json.dumps(v, ensure_ascii=False) + "\n" for v in cases)


def run(args):
    result = subprocess.check_output(
        args, cwd=wd, input=payload, text=True, timeout=180
    )
    return [json.loads(s) for s in result.splitlines()]


with tempfile.TemporaryDirectory() as tmp:
    wd = Path(tmp)
    (wd / "src").mkdir()
    (wd / "src/main.rs").write_bytes(Path("tools/extension_oracle.rs").read_bytes())
    (wd / "Cargo.toml").write_text(f"""[package]
name="extension-oracle"
version="0.0.0"
edition="2024"
[dependencies]
codex-extension-items={{path={json.dumps(str(src))}}}
serde_json="1"
schemars="0.8.22"
ts-rs="11"
""")
    expected = run(
        [
            "cargo",
            "run",
            "--quiet",
            "--offline",
            "--target-dir",
            Path("target/extensions/target").resolve(),
        ]
    )
    contracts = expected.pop(0)
    (wd / "package.blood").write_text('Package { name:"probe", entry:"probe.main" }\n')
    for u in graph:
        (wd / (u["namespace"] + ".blood")).write_text(u["source"])
    code = Path("tools/extension_probe.blood.in").read_text()
    statements = []
    for name in contracts:
        for key, method in [
            ("ts", "ts_decl"),
            ("inline", "ts_inline"),
            ("schema", "json_schema"),
        ]:
            expr = f"codex_extension_items.{name}.{method}()"
            if key != "schema":
                expr = f"std.json.encode({expr})"
            statements.append(
                "    std.sys.Stdio.write_out("
                + expr
                + ')?; std.sys.Stdio.write_out("\\n")?'
            )
    code = code.replace("    let input =", "\n".join(statements) + "\n    let input =")
    (wd / "main.blood").write_text(code)
    subprocess.run([blood, "build", "-o", "probe"], cwd=wd, check=True)
    actual = run(["./probe"])
    for name, contract in contracts.items():
        for field in ["ts", "inline", "schema"]:
            if contract[field] != actual.pop(0):
                raise SystemExit(f"{name} {field} differs")
    bad = [
        (case, want, got)
        for case, want, got in zip(cases, expected, actual, strict=True)
        if want != got
    ]
    if bad:
        for row in bad[:8]:
            print(row)
        raise SystemExit(f"{len(bad)} mismatches across {len(cases)} cases")
    print(
        f"{len(cases)} extension item cases and {len(contracts)} TS/schema contracts matched Rust"
    )
