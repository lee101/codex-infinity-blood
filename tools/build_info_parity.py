"""Compare real Rust BuildInfo against CIB under equivalent temporary layouts."""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
binary = Path(sys.argv[2]).resolve()
oracle = r"""
use codex_build_info::{BuildInfo,build_id};
use serde_json::json;
fn main(){
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.first().map(String::as_str)==Some("--id"){
        println!("{}",json!(build_id(&args[1],&args[2])));
        return;
    }
    let info = if args.is_empty(){
        codex_build_info::initialize!();
        BuildInfo::get()
    } else if args[0]=="--from-json" {
        let Ok(info)=serde_json::from_str::<BuildInfo>(&args[1]) else {println!("null");return};
        info
    } else { BuildInfo::from_version(args[1].clone()) };
    println!("{}",json!({
        "display":info.to_string(),
        "display_version":info.display_version(),
        "source":info.is_source_build(),
        "build_id":info.target().and_then(|target|build_id(info.build_commit(),target)),
        "info":info
    }));
}
"""


def compare(*args):
    rust = json.loads(subprocess.check_output([reference, *args], env=env, timeout=5))
    blood = json.loads(
        subprocess.check_output([candidate, "build-info", *args], env=env, timeout=5)
    )
    if rust != blood:
        raise ValueError((args, rust, blood))
    return 1


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp).resolve()
    package = stage / "bundle"
    (package / "bin").mkdir(parents=True)
    (stage / "src").mkdir()
    (stage / "src/main.rs").write_text(oracle)
    (stage / "Cargo.toml").write_text(f"""
[package]
name="build-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-build-info={{path={json.dumps(str(root / "build-info"))}}}
serde_json="1"
""")
    env = {
        "HOME": str(stage),
        "CODEX_HOME": str(stage),
        "STABLE_GIT_COMMIT": "runtime-override",
    }
    stamp = json.loads(
        subprocess.check_output([binary, "build-info"], env=env, timeout=5)
    )["info"]["build_commit"]
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", "target"],
        cwd=stage,
        env={**os.environ, "STABLE_GIT_COMMIT": stamp},
        check=True,
    )
    reference = package / "bin/rust"
    candidate = package / "bin/cib"
    shutil.copy2(stage / "target/debug/build-oracle", reference)
    shutil.copy2(binary, candidate)
    total = compare()
    metadata = package / "codex-package.json"
    for raw in [
        "{}",
        "{",
        '{"version":"bad"}',
        '{"version":"0.0.0+meta"}',
        '{"version":"1.2.3-rc.1+build.9"}',
        '{"version":"2.0.1"}',
    ]:
        metadata.write_text(raw)
        total += compare()
    versions = [
        "",
        "dev",
        "unknown",
        "0.0.0",
        "0.0.0-rc.1",
        "0.0.0+local",
        "0.0.01",
        "1.2.3",
        "1.0.0-alpha.1+test",
        "1.2.3-00",
        "18446744073709551615.0.1",
        "18446744073709551616.0.1",
        "α",
        "1.0.0-α",
        "a" * 40,
    ]
    for v in versions:
        total += compare("--from-version", v)
    for version in ["1.2.3", "0.0.0-test", "invalid", "1.2.3+4", None]:
        for fields in [
            [version, stamp],
            [version, stamp, None],
            [version, stamp, ""],
            [version, stamp, "x86_64-unknown-linux-gnu"],
            [version, None],
            [version, stamp, "unexpected", "extra"],
        ]:
            total += compare("--from-json", json.dumps(fields))
            total += compare(
                "--from-json",
                json.dumps(
                    dict(zip(["version", "build_commit", "target", "extra"], fields))
                ),
            )
    for raw in [
        "{",
        "{}",
        "[]",
        "null",
        '["1.2.3"]',
        '{"version":"1.2.3","version":"1.2.3","build_commit":"dev"}',
    ]:
        total += compare("--from-json", raw)
    rng = random.Random(12345)
    stamps = [
        "",
        "dev",
        "a" * 39,
        "a" * 41,
        "z" * 40,
        "😀" * 10,
        "0123456789abcdef0123456789abcdef01234567",
    ]
    for _ in range(10):
        value = rng.randbytes(20).hex()
        stamps.extend([value, value.upper()])
    for target in [
        "",
        "aarch64-apple-darwin",
        "x86_64-unknown-linux-gnu",
        "x86_64-unknown-linux-musl",
        "x86_64-pc-windows-msvc",
        "other:α",
    ]:
        for value in stamps:
            total += compare("--id", value, target)
    print(f"{total} build metadata and ID comparisons matched Rust")
