"""Compare WebSocket upgrade decisions offline; never bind a socket or persist keys."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RUST = r"""
use codex_websocket_auth::*;
use http::{HeaderMap, HeaderValue, header::AUTHORIZATION};
use serde_json::Value;
use std::io::BufRead;

fn check(row: Value) -> String {
    let field = |name: &str| row[name].as_str().map(str::to_owned);
    let args = WebsocketAuthArgs {
        ws_auth: match row["mode"].as_str() {
            Some("cap") => Some(WebsocketAuthCliMode::CapabilityToken),
            Some("jwt") => Some(WebsocketAuthCliMode::SignedBearerToken),
            _ => None,
        },
        ws_token_file: field("file").map(Into::into),
        ws_token_sha256: field("hash"),
        ws_shared_secret_file: field("key").map(Into::into),
        ws_issuer: field("issuer"),
        ws_audience: field("audience"),
        ws_max_clock_skew_seconds: row["skew"].as_u64(),
    };
    let Ok(settings) = args.try_into_settings() else { return "settings".into() };
    let Ok(policy) = policy_from_settings(&settings) else { return "load".into() };
    let local = is_unauthenticated_non_loopback_listener("127.0.0.1:0".parse().unwrap(), &policy);
    let remote = is_unauthenticated_non_loopback_listener("192.0.2.1:0".parse().unwrap(), &policy);
    let mut headers = HeaderMap::new();
    if let Some(raw) = field("header") {
        headers.insert(AUTHORIZATION, HeaderValue::from_bytes(raw.as_bytes()).unwrap());
    }
    let decision = match authorize_upgrade(&headers, &policy) {
        Ok(()) => "ok".into(),
        Err(e) => format!("{} {}", e.status_code().as_u16(), e.message()),
    };
    format!("{local} {remote} {decision}")
}

fn main() {
    for line in std::io::stdin().lock().lines() {
        println!("{}", check(serde_json::from_str(&line.unwrap()).unwrap()));
    }
}
"""

BLOOD = r"""
namespace probe

priv fn check(row: std.json.Cursor) -> str needs { std.sys.Env, std.sys.Fs, std.sys.Clock } fails { std.json.Bad } {
    let args = codex_websocket_auth.WebsocketAuthArgs {
        ws_token_file:row.opt_str("file")?,
        ws_token_sha256:row.opt_str("hash")?,
        ws_shared_secret_file:row.opt_str("key")?,
        ws_issuer:row.opt_str("issuer")?,
        ws_audience:row.opt_str("audience")?,
        ws_max_clock_skew_seconds:row.opt_u64("skew")?
    }
    let mode = row.str_or("mode","")?
    if mode == "cap" { args.ws_auth = .Some(.CapabilityToken) }
    if mode == "jwt" { args.ws_auth = .Some(.SignedBearerToken) }
    let settings = args.try_into_settings() catch { _ => { return "settings" } }
    let p = codex_websocket_auth.policy_from_settings(settings) catch { _ => { return "load" } }
    let local = codex_websocket_auth.is_unauthenticated_non_loopback_listener(true,p)
    let remote = codex_websocket_auth.is_unauthenticated_non_loopback_listener(false,p)
    let header = row.opt_str("header")?
    codex_websocket_auth.authorize_upgrade(header,p) catch {
        e => { return "$local $remote ${e.status_code()} ${e.message()}" }
    }
    "$local $remote ok"
}

pub fn main() fails { std.sys.IoError, std.Malformed, std.json.Bad } {
    provide { std.sys.Host } {
        let rows = std.sys.Stdio.read_all_bytes(1048576)?.to_str()?
        for line in rows.lines() {
            let result = check(std.json.Cursor.new(line))?
            std.sys.Stdio.write_out("$result\n")?
        }
    }
}
"""


def build(stage, root, blood):
    (stage / "src").mkdir()
    (stage / "src/main.rs").write_text(RUST)
    shutil.copyfile(root / "Cargo.lock", stage / "Cargo.lock")
    (stage / "Cargo.toml").write_text(f"""[package]
name="auth-oracle"
edition="2024"
version="0.1.0"
[dependencies]
codex-websocket-auth={{path={json.dumps(str(root / "websocket-auth"))}}}
http="1"
serde_json="1"
""")
    for name in ("codex_websocket_auth", "codex_utils_absolute_path"):
        folder = Path("crates", name)
        shutil.copytree(
            folder, stage / folder, ignore=shutil.ignore_patterns("*tests.blood")
        )
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main", '
        'deps: [Dep { name: "codex_websocket_auth", caps: [] }] }\n'
    )
    (stage / "main.blood").write_text(BLOOD)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", "target"],
        cwd=stage,
        check=True,
    )


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def signed(key, claims, algorithm="HS256"):
    header = encode(json.dumps({"alg": algorithm}).encode())
    body = encode(json.dumps(claims).encode())
    data = f"{header}.{body}"
    tag = hmac.digest(key.encode(), data.encode(), "sha256")
    return f"Bearer {data}.{encode(tag)}"


def cases(path, key, relative):
    digest = hashlib.sha256(key.encode()).hexdigest()
    for header in [
        None,
        "",
        "Bearer",
        "Bearer    ",
        "Bearer invalid",
        "Bearer café",
        f"Basic {key}",
        f"Bearer\t{key}",
        f" Bearer {key}",
        f"Bearer {key}",
        f"bEaReR  \t{key}\t",
        f"Bearer {key} extra",
    ]:
        yield {"header": header}
        yield {"mode": "cap", "file": path, "header": header}
        yield {"mode": "cap", "hash": f" {digest.upper()} ", "header": header}
    yield {"hash": digest}
    yield {"issuer": ""}
    yield {"mode": "cap"}
    yield {"mode": "cap", "file": path, "hash": digest}
    yield {"mode": "cap", "hash": "z" * 64}
    yield {"mode": "cap", "hash": digest[:-1]}
    yield {"mode": "cap", "file": path, "skew": 0}
    yield {"mode": "jwt"}
    yield {"mode": "jwt", "file": path}
    yield {"mode": "jwt", "key": path, "skew": 2**63}
    yield {"mode": "cap", "file": relative, "header": f"Bearer {key}"}
    yield {"mode": "cap", "file": "missing", "header": f"Bearer {key}"}

    # Keep time-sensitive cases well clear of a clock tick between probes.
    now = int(time.time())
    args = {"mode": "jwt", "key": path, "issuer": " source ", "audience": " target "}
    claims = {"exp": now + 3600, "iss": "source", "aud": "target"}
    for extra in [
        {},
        {"exp": now - 3600},
        {"nbf": now + 3600},
        {"nbf": now - 3600},
        {"iss": "other"},
        {"aud": "other"},
        {"aud": ["x", "target"]},
        {"aud": []},
        {"aud": [None]},
        {"aud": None},
        {"iss": None},
        {"exp": "invalid"},
        {"exp": None},
        {"exp": 2**63 - 1},
    ]:
        yield dict(args, header=signed(key, claims | extra))
    for header in [
        None,
        "Bearer not.a.jwt",
        signed(key, {}),
        signed(key, claims, "none"),
        signed(key, claims, "HS512"),
        signed(key + "x", claims),
    ]:
        yield dict(args, header=header)
    yield dict(args, skew=7200, header=signed(key, claims | {"exp": now - 3600}))
    yield dict(args, issuer=" ", audience="", header=signed(key, {"exp": now + 3600}))


def compare(stage):
    fd = os.memfd_create("auth-parity")
    try:
        path = f"/proc/self/fd/{fd}"
        key = secrets.token_hex(24)
        os.write(fd, f"  {key}\n".encode())
        rows = list(cases(path, key, os.path.relpath(path, stage)))
        data = "".join(json.dumps(row) + "\n" for row in rows).encode()
        results = []
        for executable in ("target/debug/auth-oracle", "probe"):
            output = subprocess.check_output(
                [stage / executable], input=data, pass_fds=(fd,), cwd=stage, timeout=15
            )
            results.append(output.splitlines())
        accepted = set()
        for index, (case, expected, actual) in enumerate(
            zip(rows, *results, strict=True)
        ):
            if expected != actual:
                raise SystemExit(f"Case {index}: Rust {expected!r}, Blood {actual!r}")
            if expected.endswith(b" ok"):
                accepted.add(
                    next((k for k in ("file", "hash", "key") if k in case), "off")
                )
        if accepted != {"off", "file", "hash", "key"}:
            raise SystemExit("Expected a successful upgrade for each credential source")
        print(f"Matched {len(rows)} Rust WebSocket auth cases")
    finally:
        os.close(fd)


if __name__ == "__main__":
    if not hasattr(os, "memfd_create") or not Path("/proc/self/fd").is_dir():
        raise SystemExit("WebSocket auth parity requires Linux memfd and /proc/self/fd")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        build(stage, Path(sys.argv[1]).resolve(), sys.argv[2])
        compare(stage)
