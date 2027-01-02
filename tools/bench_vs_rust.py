#!/usr/bin/env python3
"""Head-to-head Linux x86-64 performance benchmarks: Release Blood vs Release Rust.

Builds isolated release executables for both Blood (`--release --opt 3 --lto thin`)
and Rust (`RUSTUP_TOOLCHAIN=1.99.1 cargo build --release`) and measures median
wall-clock latency, throughput, binary size, and peak RSS across shared hot paths.
"""

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODEX_RS = Path("/nvme0n1-disk/code/codex-parity-reference/codex-rs")


def run_timed(cmd, cwd, env):
    t0 = time.perf_counter_ns()
    with subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        out, err = proc.communicate()
        _, status, usage = os.wait4(proc.pid, 0) if False else (0, proc.returncode, None)
    elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {cmd}\n{err.decode(errors='replace')}")
    return elapsed_ms, out.decode(errors="replace").strip()


def measure_with_rss(cmd, cwd, env):
    # Measure exact child RSS via `/usr/bin/time -v` rather than `os.wait4`,
    # which inherits the parent Python process's pre-exec RSS on Linux fork().
    time_bin = shutil.which("time") or "/usr/bin/time"
    use_gnu_time = Path(time_bin).exists() and sys.platform.startswith("linux")
    full_cmd = [time_bin, "-v", *cmd] if use_gnu_time else cmd
    t0 = time.perf_counter_ns()
    with subprocess.Popen(full_cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        out_b, err_b = proc.communicate()
        elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
        rc = proc.returncode
        out = out_b.decode(errors="replace").strip()
        err = err_b.decode(errors="replace").strip()
        if rc != 0:
            raise RuntimeError(f"Command failed ({rc}): {cmd}\n{err}")
    rss = 0
    if use_gnu_time:
        for line in err.splitlines():
            if "Maximum resident set size (kbytes):" in line:
                rss = int(line.split(":")[-1].strip()) * 1024
                break
    return {"ms": round(elapsed_ms, 3), "max_rss_bytes": rss, "stdout": out}


BLOOD_BENCH_PKG = '''Package {
    name: "bench_runner"
    version: "0.1.0"
    entry: "bench_runner.main"
    deps: [
        Dep { name: "codex_utils_fuzzy_match", caps: [] }
        Dep { name: "codex_features", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "codex_utils_output_truncation", caps: [] }
        Dep { name: "codex_utils_string", caps: [] }
        Dep { name: "codex_aws_auth", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
    caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio]
}
'''

BLOOD_BENCH_MAIN = r'''namespace bench_runner

fn bench_fuzzy(iters: u64) -> i64 {
    let patterns = ["fs", "codex", "proto", "hist", "sigv4", "trunc", "feat", "sand"]
    let haystacks = [
        "crates/codex_file_system/sandbox.blood",
        "crates/codex_protocol/lib.blood",
        "crates/codex_history/retained_context.blood",
        "crates/codex_aws_auth/signing.blood",
        "crates/codex_utils_output_truncation/lib.blood",
        "crates/codex_features/catalog.blood",
        "crates/codex_model_provider_info/lib.blood",
        "crates/codex_utils_fuzzy_match/lib.blood",
    ]
    let total: i64 = 0
    let i: u64 = 0
    while i < iters {
        let p = patterns[i % patterns.len()]
        let h = haystacks[(i * 3) % haystacks.len()]
        if codex_utils_fuzzy_match.fuzzy_match(h, p) is .Some(m) {
            total += m.1.to_i64()
        }
        i += 1
    }
    total
}

fn bench_features(iters: u64) -> u64 {
    let base = codex_features.Features.with_defaults()
    let flags = [
        codex_features.Feature.ShellTool,
        codex_features.Feature.UnifiedExec,
        codex_features.Feature.CollaborationModes,
        codex_features.Feature.GuardianApproval,
        codex_features.Feature.CodeMode,
        codex_features.Feature.AnalyticsPlanHistory,
        codex_features.Feature.Apps,
        codex_features.Feature.ApplyPatchFreeform,
    ]
    let total: u64 = 0
    let idx: u64 = 0
    let i: u64 = 0
    while i < iters {
        idx = (((idx ^ i) & 0x0fffffffu64) * 2654435761u64 + 1013904223u64) & 0xffffffffu64
        let f = flags[(idx >> 24) % 8]
        if base.enabled(f) { total += 1 }
        i += 1
    }
    total
}

fn bench_truncate(iters: u64) -> u64 {
    let sample = "line 01: compiling native Blood module codex_protocol\nline 02: verifying differential parity against Rust oracle\nline 03: checking bitset membership and wire codecs\nline 04: measuring throughput and peak memory usage\nline 05: output truncation middle-ellipsis benchmark payload with unicode café 日本語 🚀\n"
    let big = ""
    let k: u64 = 0
    while k < 8 { big.push(sample); k += 1 }
    let policy = codex_utils_output_truncation.TruncationPolicy.Bytes(256)
    let total: u64 = 0
    let i: u64 = 0
    while i < iters {
        let out = codex_utils_output_truncation.formatted_truncate_text(big, policy)
        total += out.len()
        i += 1
    }
    total
}

fn bench_sigv4(iters: u64) -> u64 {
    let creds = codex_aws_auth.AwsAccessKeys {
        access_key_id: "AKIAIOSFODNN7EXAMPLE",
        secret_access_key: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        session_token: .Some("session-token-123"),
    }
    let body = std.bytes.of_str("{\"model\":\"claude-3-7\",\"messages\":[{\"role\":\"user\",\"content\":\"hello\"}]}")
    let total: u64 = 0
    let i: u64 = 0
    while i < iters {
        let req = codex_aws_auth.AwsRequestToSign {
            method: "POST",
            url: "https://bedrock-runtime.us-east-1.amazonaws.com/model/anthropic.claude/invoke?b=2&a=1",
            headers: [("content-type", "application/json"), ("x-custom", "bench")],
            body: body.clone(),
        }
        let signed = codex_aws_auth.sign_request_at(creds.clone(), "us-east-1", "bedrock", req, 1700000000i64 + i.to_i64()) catch { _ => break }
        for h in signed.headers {
            if h.0 == "authorization" { total += h.1.len() }
        }
        i += 1
    }
    total
}

fn main() needs { std.sys.Env, std.sys.Stdio, std.sys.Clock } {
    let argv = std.os.args()
    let case = if argv.len() > 0 { argv[0].clone() } else { "all" }
    let iters: u64 = if argv.len() > 1 {
        std.text.parse_u64(argv[1]) catch { _ => 10000 }
    } else {
        10000
    }
    let t0 = std.sys.Clock.now()
    let acc: i64 = match case {
        "fuzzy" => bench_fuzzy(iters),
        "features" => bench_features(iters).to_i64(),
        "truncate" => bench_truncate(iters).to_i64(),
        "sigv4" => bench_sigv4(iters).to_i64(),
        _ => 0i64,
    }
    let dt_ns = std.sys.Clock.now() - t0
    std.sys.Stdio.write_out("$case $iters $dt_ns $acc\n") catch { _ => {} }
}
'''

RUST_BENCH_CARGO = '''[package]
name = "rust_bench_runner"
version = "0.1.0"
edition = "2024"

[dependencies]
codex-utils-fuzzy-match = { path = "__CODEX_RS__/utils/fuzzy-match" }
codex-features = { path = "__CODEX_RS__/features" }
codex-utils-output-truncation = { path = "__CODEX_RS__/utils/output-truncation" }
aws-credential-types = "1.2.11"
aws-sigv4 = "1.3.8"

[profile.release]
opt-level = 3
lto = "thin"
'''

RUST_BENCH_MAIN = r'''use std::hint::black_box;
use std::time::{Duration, Instant, UNIX_EPOCH};

fn bench_fuzzy(iters: u64) -> i64 {
    let patterns = ["fs", "codex", "proto", "hist", "sigv4", "trunc", "feat", "sand"];
    let haystacks = [
        "crates/codex_file_system/sandbox.blood",
        "crates/codex_protocol/lib.blood",
        "crates/codex_history/retained_context.blood",
        "crates/codex_aws_auth/signing.blood",
        "crates/codex_utils_output_truncation/lib.blood",
        "crates/codex_features/catalog.blood",
        "crates/codex_model_provider_info/lib.blood",
        "crates/codex_utils_fuzzy_match/lib.blood",
    ];
    let mut total: i64 = 0;
    for i in 0..iters as usize {
        let p = patterns[i % patterns.len()];
        let h = haystacks[(i * 3) % haystacks.len()];
        if let Some((_, score)) = codex_utils_fuzzy_match::fuzzy_match(h, p) {
            total += score as i64;
        }
    }
    total
}

fn bench_features(iters: u64) -> u64 {
    use codex_features::{Feature, Features};
    let base = Features::with_defaults();
    let flags = [
        Feature::ShellTool,
        Feature::UnifiedExec,
        Feature::CollaborationModes,
        Feature::GuardianApproval,
        Feature::CodeMode,
        Feature::AnalyticsPlanHistory,
        Feature::Apps,
        Feature::ApplyPatchFreeform,
    ];
    let mut total: u64 = 0;
    let mut idx: u64 = 0;
    for i in 0..iters {
        idx = (((idx ^ i) & 0x0fffffffu64) * 2654435761u64 + 1013904223u64) & 0xffffffffu64;
        let f = flags[((idx >> 24) % 8) as usize];
        if base.enabled(f) { total += 1; }
    }
    total
}

fn bench_truncate(iters: u64) -> u64 {
    use codex_utils_output_truncation::{TruncationPolicy, formatted_truncate_text};
    let sample = "line 01: compiling native Blood module codex_protocol\nline 02: verifying differential parity against Rust oracle\nline 03: checking bitset membership and wire codecs\nline 04: measuring throughput and peak memory usage\nline 05: output truncation middle-ellipsis benchmark payload with unicode café 日本語 🚀\n";
    let big = sample.repeat(8);
    let policy = TruncationPolicy::Bytes(256);
    let mut total: u64 = 0;
    for _ in 0..iters {
        let out = formatted_truncate_text(black_box(&big), policy);
        total += out.len() as u64;
    }
    total
}

fn bench_sigv4(iters: u64) -> u64 {
    use aws_credential_types::Credentials;
    use aws_sigv4::http_request::{SignableBody, SignableRequest, SigningSettings, sign};
    use aws_sigv4::sign::v4::SigningParams;
    let body = br#"{"model":"claude-3-7","messages":[{"role":"user","content":"hello"}]}"#;
    let mut total: u64 = 0;
    for i in 0..iters {
        let creds = Credentials::new(
            "AKIAIOSFODNN7EXAMPLE",
            "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            Some("session-token-123".to_string()),
            None,
            "bench",
        );
        let identity = creds.into();
        let headers = [("content-type", "application/json"), ("x-custom", "bench")];
        let req = SignableRequest::new(
            "POST",
            "https://bedrock-runtime.us-east-1.amazonaws.com/model/anthropic.claude/invoke?b=2&a=1",
            headers.into_iter(),
            SignableBody::Bytes(body),
        ).unwrap();
        let params = SigningParams::builder()
            .identity(&identity)
            .region("us-east-1")
            .name("bedrock")
            .time(UNIX_EPOCH + Duration::from_secs(1700000000 + i))
            .settings(SigningSettings::default())
            .build()
            .unwrap();
        let (instr, _) = sign(req, &params.into()).unwrap().into_parts();
        for (k, v) in instr.headers() {
            if k.eq_ignore_ascii_case("authorization") {
                total += v.len() as u64;
            }
        }
    }
    total
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let case = args.get(1).map(String::as_str).unwrap_or("all");
    let iters: u64 = args.get(2).and_then(|s| s.parse().ok()).unwrap_or(10000);
    let t0 = Instant::now();
    let acc: i64 = match case {
        "fuzzy" => bench_fuzzy(iters),
        "features" => bench_features(iters) as i64,
        "truncate" => bench_truncate(iters) as i64,
        "sigv4" => bench_sigv4(iters) as i64,
        _ => 0,
    };
    let dt_ns = t0.elapsed().as_nanos();
    println!("{case} {iters} {dt_ns} {acc}");
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks/linux-x86_64-vs-rust.json")
    args = parser.parse_args()

    blood = shutil.which(os.environ.get("BLOOD", "blood")) or str(Path.home() / ".blood/bin/blood")
    env_blood = dict(os.environ)
    env_rust = dict(os.environ, RUSTUP_TOOLCHAIN="1.99.1")

    cases = [
        ("fuzzy", 50000),
        ("features", 2000000),
        ("truncate", 50000),
        ("sigv4", 10000),
    ]

    with tempfile.TemporaryDirectory(prefix="cib-vs-rust-") as tmp:
        tmp_path = Path(tmp)
        # 1. Build Blood benchmark runner (release --opt 3 --lto thin)
        bdir = tmp_path / "blood_bench"
        bdir.mkdir()
        (bdir / "package.blood").write_text(BLOOD_BENCH_PKG)
        (bdir / "main.blood").write_text(BLOOD_BENCH_MAIN)
        shutil.copytree(ROOT / "crates", bdir / "crates")
        shutil.copyfile(ROOT / "package.lock", bdir / "package.lock")
        (bdir / "workspace.blood").write_text(
            'Workspace {\n    members: [".", "crates/*"]\n    grants: [\n        Grant { via: ["http", "schedule"], caps: [.Clock] }\n    ]\n    toolchain: "0.0.24"\n}\n'
        )
        b_bin = bdir / "bench_blood"
        t0 = time.perf_counter()
        subprocess.run([blood, "build", "--release", "--opt", "3", "--lto", "thin", "-o", str(b_bin)], cwd=bdir, env=env_blood, check=True)
        blood_build_s = round(time.perf_counter() - t0, 3)

        # 2. Build Rust benchmark runner (release, opt-level=3, lto=thin)
        rdir = tmp_path / "rust_bench"
        (rdir / "src").mkdir(parents=True)
        (rdir / "Cargo.toml").write_text(RUST_BENCH_CARGO.replace("__CODEX_RS__", str(CODEX_RS)))
        (rdir / "src/main.rs").write_text(RUST_BENCH_MAIN)
        # Reuse codex-rs Cargo.lock offline if present
        shutil.copyfile(CODEX_RS / "Cargo.lock", rdir / "Cargo.lock")
        target_dir = Path(os.environ.get("CARGO_TARGET_DIR", "/nvme0n1-disk/cargo-target"))
        t0 = time.perf_counter()
        subprocess.run(
            ["cargo", "+1.99.1", "build", "--release", "--offline", "--target-dir", str(target_dir)],
            cwd=rdir,
            env=env_rust,
            check=True,
        )
        rust_build_s = round(time.perf_counter() - t0, 3)
        r_bin = target_dir / "release/rust_bench_runner"

        results = {}
        for case, iters in cases:
            b_samples = []
            r_samples = []
            for _ in range(args.runs):
                bm = measure_with_rss([str(b_bin), case, str(iters)], bdir, env_blood)
                rm = measure_with_rss([str(r_bin), case, str(iters)], rdir, env_rust)
                b_parts = bm["stdout"].split()
                r_parts = rm["stdout"].split()
                b_ns = int(b_parts[2])
                r_ns = int(r_parts[2])
                b_acc = int(b_parts[3])
                r_acc = int(r_parts[3])
                if b_acc == 0 or r_acc == 0 or b_acc != r_acc:
                    raise RuntimeError(f"Checksum mismatch for {case}: blood={b_acc} ({bm['stdout']}) vs rust={r_acc} ({rm['stdout']})")
                b_samples.append({"inner_ms": b_ns / 1e6, "wall_ms": bm["ms"], "rss": bm["max_rss_bytes"], "checksum": b_acc})
                r_samples.append({"inner_ms": r_ns / 1e6, "wall_ms": rm["ms"], "rss": rm["max_rss_bytes"], "checksum": r_acc})
            b_med = round(statistics.median(s["inner_ms"] for s in b_samples), 3)
            r_med = round(statistics.median(s["inner_ms"] for s in r_samples), 3)
            results[case] = {
                "iterations": iters,
                "verified_checksum": b_samples[0]["checksum"],
                "blood_median_ms": b_med,
                "rust_median_ms": r_med,
                "speedup_rust_over_blood": round(r_med / b_med, 3) if b_med > 0 else None,
                "blood_wall_median_ms": round(statistics.median(s["wall_ms"] for s in b_samples), 3),
                "rust_wall_median_ms": round(statistics.median(s["wall_ms"] for s in r_samples), 3),
                "blood_max_rss_bytes": int(statistics.median(s["rss"] for s in b_samples)),
                "rust_max_rss_bytes": int(statistics.median(s["rss"] for s in r_samples)),
            }

        # 3. Also measure live release ./cib CLI cold start & size
        cib_bin = ROOT / "cib"
        cli_results = {}
        if cib_bin.exists():
            for label, argv in [
                ("cib_version", [str(cib_bin), "--version"]),
                ("cib_tokens", [str(cib_bin), "tokens", "Hello, world!"]),
                ("cib_fuzzy", [str(cib_bin), "fuzzy", "fs", "crates/codex_file_system/sandbox.blood"]),
            ]:
                ms_list = [measure_with_rss(argv, ROOT, env_blood)["ms"] for _ in range(args.runs)]
                cli_results[label] = {"median_ms": round(statistics.median(ms_list), 3)}

        report = {
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "system": platform.system(),
            "architecture": platform.machine(),
            "blood": subprocess.check_output([blood, "--version"], text=True).strip(),
            "rustc": subprocess.check_output(["rustc", "+1.99.1", "--version"], text=True).strip(),
            "build_profile": {"blood": ["--release", "--opt", "3", "--lto", "thin"], "rust": ["--release", "opt-level=3", "lto=thin"]},
            "bench_runner_build_seconds": {"blood": blood_build_s, "rust": rust_build_s},
            "bench_runner_binary_bytes": {"blood": b_bin.stat().st_size, "rust": r_bin.stat().st_size},
            "cib_release_binary_bytes": cib_bin.stat().st_size if cib_bin.exists() else None,
            "cib_cli_cold_start": cli_results,
            "microbenchmarks": results,
        }
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
