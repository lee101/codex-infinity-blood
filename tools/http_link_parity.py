"""Build the same Cargo caller against upstream codex-http-client and Blood."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler = map(lambda arg: Path(arg).resolve(), sys.argv[1:])
hosts = [
    "chatgpt.com",
    "one.chatgpt.com",
    "chatgpt.com.evil",
    "chatgpt-staging.com",
    "chat.openai.com",
    "example.org",
    "CHATGPT.COM",
    "evilchatgpt.com",
    "foo.chat.openai.com",
    "chatgpt.com.",
    "localhost",
    "",
]
with tempfile.TemporaryDirectory() as temp:
    wd = Path(temp)
    members = ["http-client", "utils/rustls-provider", "utils/cargo-bin"]
    for member in members:
        shutil.copytree(
            root / member, wd / member, ignore=shutil.ignore_patterns("target")
        )
    manifest = (root / "Cargo.toml").read_text()
    prefix, tail = manifest.split("members = [", 1)
    (wd / "Cargo.toml").write_text(
        prefix + "members = " + json.dumps(members + ["caller"]) + tail.split("]", 1)[1]
    )
    shutil.copyfile(root / "Cargo.lock", wd / "Cargo.lock")
    (wd / "caller/src").mkdir(parents=True)
    (wd / "caller/Cargo.toml").write_text("""[package]
name="caller"
edition.workspace=true
version.workspace=true
[dependencies]
transport={package="codex-http-client",path="../http-client"}
""")
    src = wd / "caller/src/main.rs"
    program = """
use transport::is_allowed_chatgpt_host as allowed;
use transport::OPENAI_ORGANIZATION_HEADER as ORG;
fn check(host:&str)->bool{allowed(host)}
fn main(){
    let org=ORG;
    let project=transport::OPENAI_PROJECT_HEADER;
    let account=transport::CHATGPT_ACCOUNT_ID_HEADER;
    let fedramp=transport::OPENAI_FEDRAMP_HEADER;
    let agent=transport::OPENAI_AGENT_ASSERTION_HEADER;
    println!("{org} {project} {account} {fedramp} {agent}");
    let headers=transport::RUNTIME_AUTH_HEADERS;
    let n=headers.len();
    println!("{n}");
"""
    for i, h in enumerate(hosts):
        program += (
            f'    let result{i}=check({json.dumps(h)}); println!("{{result{i}}}");\n'
        )
    src.write_text(program + "}\n")
    subprocess.run(
        ["cargo", "metadata", "--no-deps", "--offline", "--format-version", "1"],
        cwd=wd,
        stdout=subprocess.DEVNULL,
        check=True,
    )
    exe = wd / "translated"
    build = [
        compiler,
        "build",
        wd,
        "caller",
        exe,
        "--modules",
        "codex-http-client",
        "chatgpt_hosts,openai_headers",
        "--no-tls",
    ]
    subprocess.run(build, check=True)
    got = subprocess.check_output([exe])
    reference = subprocess.run(
        ["cargo", "run", "--offline", "--quiet", "-p", "caller"], cwd=wd, capture_output=True
    )
    if reference.returncode:
        raise SystemExit(reference.stderr.decode(errors="replace")[-2000:])
    expected = reference.stdout
    if got != expected or len(got.splitlines()) != len(hosts) + 2:
        raise SystemExit(f"Blood {got!r} Rust {expected!r}")
    print(
        f"{len(hosts)} host checks, 5 header constants and runtime header count matched Cargo"
    )
    exe.unlink()
    src.write_text("use transport::HttpClient; fn main(){}")
    rejected = subprocess.run(build, capture_output=True)
    if (
        not rejected.returncode
        or exe.exists()
        or b"missing public dependency function" not in rejected.stderr
    ):
        raise SystemExit(
            f"Unsupported HTTP import was not rejected cleanly: {rejected.stderr!r}"
        )
