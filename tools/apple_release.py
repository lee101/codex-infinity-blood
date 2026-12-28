"""Stamp only the final CIB entry point and atomically install a checked binary."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = "aarch64-apple-darwin"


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
