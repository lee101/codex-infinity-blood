"""Compare the string package's public helpers against the original Rust library."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
ns = "codex_utils_string"
generated = subprocess.check_output(
    [compiler, "package", root, ns.replace("_", "-"), ns]
)
if generated != Path("crates", ns, "lib.blood").read_bytes():
    raise SystemExit("Stale generated string package")

uuid = "00112233-4455-6677-8899-aAbBcCdDeEfF"
cases = [
    "",
    "bad value!",
    "///",
    "___abc!___",
    " -:/_ ",
    "_東京_🚀a.b/c+d_",
    "a" * 255 + "!!b",
    "a" * 255 + "!!!",
    "/" * 300 + "a",
    "x" * 100000,
    "漢字🙂abc🤖é",
    "Agentlarım",
    "é👩‍💻𐀀\U0010ffff",
    '\\影\n"$',
    "".join(chr(i) for i in range(128)),
    uuid,
    uuid * 2,
    "0" + uuid + "-z",
    "雪" + uuid + "!" + uuid.upper(),
    uuid.replace("8", "g"),
    "#L74C3",
    "#L74C3-L76C9",
    "#L3-L9",
    "#LC",
    "#L1C2C3",
    "L3",
    "#L4-3",
    "#L4-L5-L6",
    "#L",
    "#",
    "#L猫C🚀",
    "#L9-x",
]
cases += [chr(i) + "a#" + chr(i) for i in range(128)]
payload = json.dumps(cases, ensure_ascii=False).encode()
oracle = r"""
use codex_utils_string::*;
fn main() {
    let cases: Vec<String> = serde_json::from_reader(std::io::stdin()).unwrap();
    for s in cases {
        let n = serialized_json_bytes(&s).unwrap();
        let mut row = vec![sanitize_metric_tag_value(&s), serde_json::to_string(&find_uuids(&s)).unwrap(),
            normalize_markdown_hash_location_suffix(&s).unwrap_or_default(), n.to_string(),
            to_ascii_json_string(&s).unwrap(), to_json_string_bounded(&s,n).unwrap(),
            to_json_string_bounded(&s,n-1).unwrap_or_default(), to_ascii_json_string(&vec![&s,&s]).unwrap()];
        for limit in [0,1,2,3,4,7,9,255,usize::MAX] {
            row.push(take_bytes_at_char_boundary(&s,limit).to_owned());
        }
        println!("{}", serde_json::to_string(&row).unwrap());
    }
}
"""
driver = r"""
namespace codex_utils_string
pub fn main() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    let bytes = std.sys.Stdio.read_all_bytes(1048576)?
    let text = bytes.to_str() catch { _ => { return 1 } }
    let values = std.json.decode<Vec<str>>(text) catch { _ => { return 2 } }
    for s in values {
        let n = serialized_json_bytes<str>(s)
        let location = if normalize_markdown_hash_location_suffix(s) is .Some(value) { value.clone() } else { "" }
        let .Some(exact) = to_json_string_bounded<str>(s, n) else { return 3 }
        if to_json_string_bounded<str>(s, n-1) is .Some(_) { return 4 }
        let row: Vec<str> = [sanitize_metric_tag_value(s), std.json.encode(find_uuids(s)),
            move location, "$n", to_ascii_json_string<str>(s), move exact, "",
            to_ascii_json_string<Vec<str>>([s.clone(),s.clone()])]
        let limits: Vec<u64> = [0,1,2,3,4,7,9,255,std.u64.MAX]
        for limit in limits { row.push(take_bytes_at_char_boundary(s,limit).to_owned()) }
        std.sys.Stdio.write_out("${std.json.encode(row)}\n")?
    }
    0
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    (stage / "Cargo.toml").write_text(f"""
[package]
name="string-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-utils-string={{path={json.dumps(str(root / "utils/string"))}}}
serde_json="1"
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

    def run(path):
        return [
            json.loads(line)
            for line in subprocess.check_output(
                [stage / path], input=payload, timeout=30
            ).splitlines()
        ]

    total = 0
    for s, expected, actual in zip(
        cases, run("target/debug/string-oracle"), run("probe"), strict=True
    ):
        for col, (a, b) in enumerate(zip(expected, actual, strict=True)):
            if a != b:
                raise ValueError(
                    f"{s[:48]!r} column {col} Rust {a[:140]!r} Blood {b[:140]!r}"
                )
            total += 1
    print(f"{total} string, UUID, JSON and UTF-8 boundary comparisons matched")

# Exercise dependency binding as well as direct calls from the Blood test driver.
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    for name in ["consumer", "text"]:
        (stage / name / "src").mkdir(parents=True)
    (stage / "Cargo.toml").write_text(
        '[workspace]\nresolver="3"\nmembers=["text","consumer"]\n'
    )
    (stage / "text/Cargo.toml").write_text("""
[package]
name="text"
version="0.1.0"
edition="2024"
[dependencies]
regex-lite="0.1.8"
serde="1"
serde_json="1"
""")
    for file in ["lib.rs", "json.rs", "truncate.rs"]:
        (stage / "text/src" / file).write_bytes(
            (root / "utils/string/src" / file).read_bytes()
        )
    (stage / "consumer/Cargo.toml").write_text("""
[package]
name="consumer"
version="0.1.0"
edition="2024"
[dependencies]
helpers={package="text",path="../text"}
""")
    (stage / "consumer/src/lib.rs").write_text("""
use helpers::approx_bytes_for_tokens as bytes;
pub fn budget(count:usize)->usize { bytes(count) }
pub fn clean(s:&str)->String { helpers::sanitize_metric_tag_value(s) }
""")
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=stage, check=True)
    command = [compiler, "package", stage, "consumer", "demo"]
    code = subprocess.check_output(command)
    (stage / "package.blood").write_text(
        'Package { name: "demo", version: "0.1.0", caps: [] }\n'
    )
    (stage / "lib.blood").write_bytes(
        code
        + b'\ntest "linked" { assert budget(9) == 36; assert clean("abc !") == "abc" }\n'
    )
    subprocess.run([blood, "test"], cwd=stage, check=True)
    with (stage / "text/src/json.rs").open("a") as f:
        f.write("\npub fn unhandled() {}\n")
    failure = subprocess.run(command, capture_output=True, check=False)
    if (
        not failure.returncode
        or failure.stdout
        or b"unsupported string helper" not in failure.stderr
    ):
        raise SystemExit(
            "Expected changed JSON dependency to reject the complete consumer"
        )
    print(
        "Cargo consumer resolved renamed imports and rejected an unsupported dependency change"
    )
