"""Compare generated CA environment resolution and decoded bytes against Codex."""

import base64
import json
import random
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
source = root / "http-client/src/custom_ca.rs"
rust = source.read_text()
code = subprocess.check_output(
    [compiler, "custom-ca", source, "codex_http_client.custom_ca"]
)
if code != Path("crates/codex_http_client/custom_ca.blood").read_bytes():
    raise SystemExit("Stale generated CA adapter")
[version] = [
    p["version"]
    for p in tomllib.loads((root / "Cargo.lock").read_text())["package"]
    if p["name"] == "rustls-pki-types"
]
# Use the production environment trait, bundle loader, rustls PEM iterator
# and DER slicing. Only log macros and unrelated client error variants are omitted.
oracle = r"""
#![allow(unused,dead_code)]
use std::{env,fs,io,path::{Path,PathBuf}};
use rustls_pki_types::{CertificateDer,pem::{self,PemObject,SectionKind}};
macro_rules! info {($($arg:tt)*)=>{()}}
macro_rules! warn {($($arg:tt)*)=>{()}}
enum BuildCustomCaTransportError {
    ReadCaFile { source_env:&'static str,path:PathBuf,source:io::Error },
    InvalidCaFile { source_env:&'static str,path:PathBuf,detail:String },
}
fn main(){
    let selection=ProcessEnv.configured_ca_bundle().map(|b|format!("{}={}",b.source_env,b.path.display())).unwrap_or_default();
    println!("{}:{}",has_custom_trust(),selection);
    for path in env::args().skip(1){
        let bundle=ConfiguredCaBundle{source_env:CODEX_CA_CERT_ENV,path:path.into()};
        let certs=bundle.load_certificates().ok().map(|items|items.into_iter().map(|d|d.as_ref().to_vec()).collect::<Vec<_>>());
        println!("{}",serde_json::to_string(&certs).unwrap());
    }
}
"""
oracle += (
    rust[rust.index("pub const CODEX_CA_CERT_ENV") : rust.index("type PemSection =")]
    + "type PemSection = (SectionKind, Vec<u8>);\n"
)
oracle += rust[rust.index("trait EnvSource {") : rust.index("#[cfg(test)]\nmod tests")]
probe = r"""
namespace probe
pub fn main() needs { std.sys.Stdio, std.sys.Fs, std.sys.Env } fails { std.sys.IoError } {
    let selected = codex_http_client.custom_ca.configured_ca_bundle()
    let name = if selected is .Some(bundle) { "${bundle.source_env}=${bundle.path}" } else { "" }
    let trust = codex_http_client.custom_ca.has_custom_trust()
    std.sys.Stdio.write_out("$trust:$name\n")?
    for path in std.os.args() {
        let pem = codex_http_client.custom_ca.normalize(std.sys.Fs.read(path)?)
        let output = std.json.encode(pem)
        std.sys.Stdio.write_out("$output\n")?
    }
}
"""


def block(label, data, nl=b"\n"):
    return nl.join(
        [b"-----BEGIN " + label + b"-----", data, b"-----END " + label + b"-----", b""]
    )


cert = b"CERTIFICATE"
trusted = b"TRUSTED CERTIFICATE"
raw = bytes([48, 3, 1, 2, 3])
good = block(cert, base64.b64encode(raw))
cases = [
    b"",
    b"garbage",
    b"\xff\xfe\n" + good,
    good + good,
    good + b"-----BEGIN BAD\n",
    b"-----BEGIN CERTIFICATE-----\nAAA",
    good.replace(b"END", b"STOP"),
    good.replace(b"-----\n", b"-----    \n"),
    good.replace(b"BEGIN ", b"BEGIN  "),
    good.replace(b"-----END", b"-----END OTHER"),
]
for label in [
    cert,
    trusted,
    b"X509 CRL",
    b"PRIVATE KEY",
    b"PUBLIC KEY",
    b"UNKNOWN",
    b"CERTIFICATE REQUEST",
    b"EC PRIVATE KEY",
    b"RSA PRIVATE KEY",
    b"ECHCONFIG",
]:
    for body in [
        b"",
        b"!?=",
        b"AA",
        b"AB==",
        b"AA=Z",
        b"AA===",
        b"AAA",
        b"AAA=",
        b"A=",
        b"MAMBAgM=",
        b"MA M\tB\nAgM=",
        b"AA\vAA",
        b"A\fAAA",
        b"\xff",
    ]:
        cases.extend(
            [
                block(label, body),
                good + block(label, body),
                block(label, body, b"\r") + good,
            ]
        )
rng = random.Random(12345)
for length in [0, 1, 2, 5, 64, 127, 128, 255, 256, 1024]:
    for size in [0, 1, 2, 3, 4, 8, 9, 12]:
        if length >= 128 and size == 0 or size and length >= 256**size:
            continue
        prefix = (
            bytes([48, length])
            if not size
            else bytes([48, 128 + size]) + length.to_bytes(size, "big")
        )
        value = prefix + rng.randbytes(length)
        for der in [value, value + b"aux", value[:-1], value[:2]]:
            cases.append(block(trusted, base64.b64encode(der), b"\r\n"))
for b in range(256):
    cases.append(block(trusted, base64.b64encode(bytes([48, b]) + rng.randbytes(20))))
cases = list(dict.fromkeys(cases))
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    (work / "src").mkdir()
    (work / "src/main.rs").write_text(oracle)
    (work / "Cargo.toml").write_text(
        f'[package]\nname="ca-oracle"\nversion="0.1.0"\nedition="2024"\n[dependencies]\nrustls-pki-types={{version="={version}",features=["std"]}}\nserde_json="1"\n'
    )
    (work / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main" }\n'
    )
    (work / "ca.blood").write_bytes(code)
    (work / "main.blood").write_text(probe)
    subprocess.run([blood, "build", "-o", "probe"], cwd=work, check=True)
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", "target"],
        cwd=work,
        check=True,
    )
    paths = []
    for i, data in enumerate(cases):
        path = work / f"case{i}"
        path.write_bytes(data)
        paths.append(path)

    def run(program, env, args):
        return subprocess.check_output(
            [work / program, *args], env=env, timeout=30
        ).splitlines()

    def compare(env, args):
        a = run("target/debug/ca-oracle", env, args)
        b = run("probe", env, args)
        if a[0] != b[0]:
            raise ValueError((a[0], b[0]))
        mismatches = []
        for i, (row, actual) in enumerate(zip(a[1:], b[1:], strict=True)):
            ders = json.loads(row)
            expected = None
            if ders is not None:
                expected = "".join(
                    block(
                        cert,
                        b"\n".join(
                            encoded[j : j + 64] for j in range(0, len(encoded), 64)
                        ),
                    ).decode()
                    for encoded in (base64.b64encode(bytes(d)) for d in ders)
                )
                expected = expected.replace(
                    "-----BEGIN CERTIFICATE-----\n\n", "-----BEGIN CERTIFICATE-----\n"
                )
            if expected != json.loads(actual):
                mismatches.append((i, cases[i][:100], row[:70], actual[:70]))
        if mismatches:
            raise ValueError((len(mismatches), mismatches[:4]))

    compare({}, paths)
    n = 0
    for primary in [None, "", "  ", "preferred", b"\xff"]:
        for fallback in [None, "", "second", b"\xff"]:
            for directory in [None, "", "dir"]:
                env = {
                    k: v
                    for k, v in zip(
                        ["CODEX_CA_CERTIFICATE", "SSL_CERT_FILE", "SSL_CERT_DIR"],
                        [primary, fallback, directory],
                    )
                    if v is not None
                }
                compare(env, [])
                n += 1
    print(
        f"{len(cases)} PEM and DER fixtures and {n} environment selections matched Rust"
    )
