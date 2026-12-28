"""Exercise a generated Unix listener and client without CIB or a Rust runtime."""

import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

blood = shutil.which(sys.argv[1] if len(sys.argv) > 1 else "blood")
if not blood:
    raise SystemExit("Blood compiler not found")

with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
    base = Path(tmp)
    stage = base / "consumer"
    dep = Path("crates/codex_uds")
    shutil.copytree(dep, stage / dep)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile("tools/uds_consumer.blood.in", stage / "main.blood")
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", ffi: Ffi { symbols: [] }, '
        'deps: [Dep { name: "codex_uds", caps: [] }] }\n'
    )
    exe = base / "probe"
    subprocess.run([blood, "build", "-o", exe], cwd=stage, check=True)

    def run(*args, success=True):
        result = subprocess.run([exe, *args], timeout=4, capture_output=True,
                                env={**os.environ, "HOME": tmp, "TMPDIR": tmp, "CODEX_HOME": tmp})
        if (result.returncode == 0) != success or result.returncode < 0:
            raise AssertionError((args, result.returncode, result.stderr))
        return result

    expected = Path("/tmp").resolve() / f"codex-daemon-{os.geteuid()}"
    assert Path(run("root").stdout.decode().strip()) == expected
    directory = base / "private"
    run("prepare", directory)
    run("check", directory)
    for mode in [0o755, 0o600, 0o777]:
        directory.chmod(mode)
        run("check", directory, success=False)
        assert stat.S_IMODE(directory.stat().st_mode) == mode
        run("prepare", directory)
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    link = base / "link"
    link.symlink_to(directory)
    run("prepare", link, success=False)
    run("check", link, success=False)
    file = base / "regular"
    file.write_bytes(b"preserve")
    run("prepare", file, success=False)
    run("exchange", file, file, success=False)
    assert file.read_bytes() == b"preserve"
    assert run("stale", file, success=False).returncode == 2
    for long in [False, True]:
        path = directory / ("second" if long else "first")
        alias = directory / ("x" * 130 if long else "alias")
        alias.symlink_to(path.name)
        run("exchange", path, alias if long else path)
        run("stale", path)
        assert run("stale", alias, success=False).returncode == 2
        run("exchange", path, path, success=False)
    print("Unix directory, stale socket, nonblocking round trip, half-close and long alias passed")
