"""Time isolated builds on macOS and Linux without changing the checkout."""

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


def measure(cmd, directory, env):
    start = time.perf_counter_ns()
    with subprocess.Popen(
        cmd, cwd=directory, env=env, stdout=subprocess.DEVNULL
    ) as proc:
        _, status, usage = os.wait4(proc.pid, 0)
        elapsed = time.perf_counter_ns() - start
        proc.returncode = os.waitstatus_to_exitcode(status)
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, cmd)
    rss = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    return {"ms": round(elapsed / 1e6, 3), "max_rss_bytes": rss}


def trial(blood, flags):
    with tempfile.TemporaryDirectory(prefix="cib-bench-") as base:
        work = Path(base) / "src"
        work.mkdir()
        shutil.copyfile(ROOT / "http_driver.c", work / "http_driver.c")
        shutil.copyfile(ROOT / "system_proxy.c", work / "system_proxy.c")
        shutil.copyfile(ROOT / "winhttp_proxy.c", work / "winhttp_proxy.c")
        shutil.copyfile(ROOT / "patch_fs.c", work / "patch_fs.c")
        shutil.copyfile(ROOT / "process_probe.c", work / "process_probe.c")
        shutil.copytree(ROOT / "crates", work / "crates")
        shutil.copyfile(ROOT / "package.lock", work / "package.lock")
        for src in ROOT.glob("*.blood"):
            shutil.copyfile(src, work / src.name)
        cache = Path(base) / "cache"
        env = dict(os.environ, BLOOD_CACHE_DIR=str(cache), BLOOD_DAEMON="0")
        env.pop("BLOOD_DB", None)
        # Keep dependency downloads out of compiler timing.
        subprocess.run([blood, "pkg", "fetch"], cwd=work, env=env, check=True, stdout=sys.stderr)
        build = [blood, "build", *flags, "-o", "cib"]
        result = {"clean": measure(build, work, env)}
        binary = work / "cib"
        result["executable_bytes"] = binary.stat().st_size
        result["unchanged"] = measure(build, work, env)
        source = work / "main.blood"
        original = source.read_text()
        marker = "CIB benchmark edit"
        if "Native commands" not in original:
            raise ValueError("Update the help text edit in tools/bench.py")
        source.write_text(original.replace("Native commands", marker, 1))
        result["edited"] = measure(build, work, env)
        if marker not in subprocess.check_output([binary, "--help"], text=True):
            raise RuntimeError("Rebuilt executable failed the edit check")
        result["check"] = measure([blood, "check"], work, env)
        result["tokens"] = measure([binary, "tokens", "Hello, world!"], work, env)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--apple-release", action="store_true")
    args = parser.parse_args()
    flags = []
    if args.apple_release:
        if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
            parser.error("--apple-release requires an Apple Silicon Mac")
        flags = [
            "--release",
            "--opt",
            "3",
            "--lto",
            "thin",
            "--target",
            "aarch64-apple-darwin",
        ]
    if args.runs < 1:
        parser.error("--runs must be positive")
    blood = shutil.which(os.environ.get("BLOOD", "blood"))
    if not blood:
        parser.error("Put blood on PATH or set BLOOD to its executable path")
    samples = [trial(blood, flags) for _ in range(args.runs)]
    summary = {}
    for key, value in samples[0].items():
        if isinstance(value, dict):
            summary[key] = {
                field: statistics.median(sample[key][field] for sample in samples)
                for field in value
            }
        else:
            summary[key] = statistics.median(sample[key] for sample in samples)
    print(
        json.dumps(
            {
                "blood": subprocess.check_output(
                    [blood, "--version"], text=True
                ).strip(),
                "system": platform.system(),
                "architecture": platform.machine(),
                "build_flags": flags,
                "median": summary,
                "samples": samples,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
