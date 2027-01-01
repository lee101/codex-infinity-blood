"""Native pipe/terminal lifecycle checks with an optional Rust Command oracle."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from package_consumer import build_consumer


def rust_consumer(stage, root):
    source = stage / "src"
    source.mkdir()
    shutil.copyfile(Path(__file__).with_name("fixtures") / "pty_oracle.rs", source / "main.rs")
    shutil.copyfile(root / "Cargo.lock", stage / "Cargo.lock")
    (stage / "Cargo.toml").write_text(f"""[package]
name = "pty-oracle"
edition = "2024"
version = "0.1.0"
[dependencies]
codex-utils-pty = {{ path = {json.dumps(str(root / "utils/pty"))} }}
tokio = {{ version = "1", features = ["rt", "process", "io-util", "time"] }}
""")
    target = Path(os.environ.get("PARITY_TARGET_DIR", stage / "target")).resolve()
    subprocess.run(["cargo", "build", "--offline", "--target-dir", target], cwd=stage, check=True)
    return target / "debug/pty-oracle"


def invoke(exe, args):
    result = subprocess.run(
        [exe, *args], stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=15,
        env={"HOME": "/not-for-the-child", "PATH": "/usr/bin:/bin", "AMBIENT": "absent"},
    )
    assert not result.stderr, result.stderr[:256]
    values = json.loads(result.stdout)
    return values[0] if len(values) == 1 else (values[0], bytes(values[1]), bytes(values[2]))


def exercise(stage, binary, rust):
    work = stage / "cwd with spaces"
    bin_dir = work / "bin"
    bin_dir.mkdir(parents=True)
    for name, content in (
        ("script", "#!/bin/sh\nprintf '%s' \"$1\"\n"),
        ("text", "printf '%s' \"$1\"\n"),
        ("denied", "echo wrong"),
    ):
        script = bin_dir / name
        script.write_text(content)
        if name != "denied":
            script.chmod(0o755)

    cases = [
        (["sh", work, "-c", 'printf "%s|%s|%s|%s" "$0" "$KEY" "$AMBIENT" "$HOME"; printf err >&2; exit 7'],
         (7, b"probe-arg|spaces and = signs||", b"err")),
        (["/bin/sh", work, "-c", "exit 127"], (127, b"", b"")),
        (["script", work, "argument"], (0, b"argument", b"")),
        (["text", work, "no shebang"], (0, b"no shebang", b"")),
        (["denied", work], 13),
        (["/usr/bin/printf", work, "%s/%s", "", "æ👩"], (0, "/æ👩".encode(), b"")),
        (["/bin/pwd", work], (0, os.fsencode(work) + b"\n", b"")),
        (["/bin/true", stage / "absent"], 2),
        (["missing-command-for-pty-test", work], 2),
        (["/usr/bin/python3", work, "-I", "-c",
          "import os;print(os.getpid()==os.getpgrp()==os.getsid(0))"], (0, b"True\n", b"")),
    ]
    n = 0
    for mode in ("direct", "helper"):
        for args, expected in cases:
            full = [mode, *args]
            actual = invoke(binary, full)
            assert actual == expected, (full, expected, actual)
            if rust:
                reference = invoke(rust, full)
                assert actual == reference, (full, reference, actual)
            n += 1
    for args, expected in (
        (["raw", "/usr/bin/printf", work, "%s"], (0, b"\xff\xfc", b"")),
        (["large", "/bin/sh", work, "-c", 'printf %s "${#PAD}"'], (0, b"100000", b"")),
    ):
        assert invoke(binary, args) == expected
        if rust:
            assert invoke(rust, args) == expected
        n += 1
    for mode in ("tty", "tty-helper"):
        result = invoke(binary, [mode, "/bin/sh", work, "-c",
                                 'test -t 0 && test -t 2 && /bin/stty size </dev/tty; printf end >&2'])
        assert result[0] == 0 and b"30 80\r\n" in result[1] and result[1].endswith(b"end"), result
        assert not result[2]
    # Never let an argument by itself turn an unrelated descriptor into a control socket.
    result = subprocess.run(
        [binary, "--codex-run-as-process-setup", "1"], capture_output=True, timeout=5
    )
    assert result.returncode == 127 and not result.stdout and not result.stderr
    print(f"Linux process adapter: {n} launch cases, two real terminals, Rust comparison: {bool(rust)}")


def main(blood, root=None):
    if not sys.platform.startswith("linux"):
        return
    with tempfile.TemporaryDirectory(prefix="cib-pty-") as directory:
        stage = Path(directory)
        binary = build_consumer(stage, blood, "pty_exchange.blood.in", "codex_utils_pty")
        rust = rust_consumer(stage, Path(root).resolve()) if root else None
        exercise(stage, binary, rust)


if __name__ == "__main__":
    main(*sys.argv[1:])
