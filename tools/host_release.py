"""Stage host metadata and atomically install a checked native CIB binary."""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = {
    ("Darwin", "arm64"): "aarch64-apple-darwin",
    ("Linux", "x86_64"): "x86_64-unknown-linux-gnu",
}.get((platform.system(), platform.machine()))
if not target or ("linux" in target and platform.libc_ver()[0] != "glibc"):
    raise SystemExit("Expected Apple Silicon or x86_64 Linux with glibc")


def commit():
    if "STABLE_GIT_COMMIT" in os.environ:
        value = os.environ["STABLE_GIT_COMMIT"]
        if value != "dev" and not re.fullmatch("[0-9a-fA-F]{40}", value):
            raise SystemExit(
                "STABLE_GIT_COMMIT must be dev or a full hexadecimal Git commit"
            )
        return value
    if (root / ".git").exists() and shutil.which("git"):

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

        if not git("status", "--porcelain"):
            rev = git("rev-parse", "HEAD")
            if re.fullmatch("[0-9a-f]{40}", rev):
                return rev
    return "dev"


stamp = commit()
blood = shutil.which(sys.argv[1])
if not blood:
    raise SystemExit("Cannot find Blood compiler")
with tempfile.TemporaryDirectory(dir=root, prefix=".release-") as tmp:
    stage = Path(tmp)
    shutil.copyfile(root / "package.lock", stage / "package.lock")
    for path in root.glob("*.blood"):
        shutil.copyfile(path, stage / path.name)
    shutil.copyfile(root / "http_driver.c", stage / "http_driver.c")
    shutil.copyfile(root / "system_proxy.c", stage / "system_proxy.c")
    shutil.copyfile(root / "winhttp_proxy.c", stage / "winhttp_proxy.c")
    shutil.copyfile(root / "patch_fs.c", stage / "patch_fs.c")
    shutil.copyfile(root / "process_probe.c", stage / "process_probe.c")
    shutil.copytree(root / "crates", stage / "crates")
    metadata = stage / "crates/codex_build_info/lib.blood"
    text, count = re.subn(
        r'^pub fn build_target\(\) -> str \{ "[a-zA-Z0-9_-]+" \}$',
        f'pub fn build_target() -> str {{ "{target}" }}',
        metadata.read_text(),
        flags=re.MULTILINE,
    )
    if count != 1:
        raise SystemExit("Expected one generated build target")
    metadata.write_text(text)
    if "linux" in target and "CIB_CURL_PREFIX" in os.environ:
        prefix = Path(os.environ["CIB_CURL_PREFIX"])
        vendor = stage / "vendor"
        shutil.copytree(prefix / "include/curl", vendor / "include/curl")
        (vendor / "lib").mkdir()
        shutil.copyfile(prefix / "lib/libcurl.so", vendor / "lib/libcurl.so")
        manifest = stage / "package.blood"
        text = manifest.read_text()
        if text.count("ffi: Ffi {") != 1 or "linux: Link" in text:
            raise SystemExit("Unexpected FFI configuration")
        manifest.write_text(
            text.replace(
                "ffi: Ffi {",
                'ffi: Ffi {\n        linux: Link { include_dirs: ["vendor/include"], lib_dirs: ["vendor/lib"] }',
            )
        )
    (stage / "stamp.blood").write_text(
        f'namespace codex_infinity_blood\nfn stamped_commit() -> str {{ "{stamp}" }}\n'
    )
    out = stage / "cib"
    subprocess.run(
        [
            str(Path(blood).resolve()),
            "build",
            "--release",
            "--opt",
            "3",
            "--lto",
            "thin",
            "--target",
            target,
            "-o",
            str(out),
        ],
        cwd=stage,
        check=True,
    )
    subprocess.run([out, "--help"], stdout=subprocess.DEVNULL, check=True, timeout=10)
    report = json.loads(subprocess.check_output([out, "build-info"], timeout=10))
    expected = None
    if stamp != "dev":
        identity = f"git:{stamp.lower()}:{target}".encode()
        expected = "sha256:" + hashlib.sha256(identity).hexdigest()
    if (
        report["info"] != {"version": "0.0.0", "build_commit": stamp, "target": target}
        or report["build_id"] != expected
    ):
        raise SystemExit("Release metadata did not match the requested build")
    out.replace(root / "cib")
    print(f"Installed {target} build {stamp}")
