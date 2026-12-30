"""Run the native home resolver only against disposable directories."""

import os
import subprocess
import tempfile
from pathlib import Path

binary = Path(__file__).resolve().parents[1] / "cib"
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    current = home / ".codexinfinity"
    legacy = home / ".codex"
    env = {"HOME": tmp, "PATH": tmp, "CIB_CODEX": str(home / "missing")}

    def run(*args, status=0, **overrides):
        result = subprocess.run(
            [binary, "home", *args],
            cwd=home,
            env={**env, **overrides},
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        assert result.returncode == status, result
        assert "synthetic-data" not in result.stdout + result.stderr
        return result.stdout.removesuffix("\n")

    assert run() == str(current)
    assert run("--instructions") == ""
    assert run("--legacy") == str(legacy)
    assert run("--migrate") == str(current)
    assert not current.exists()
    default = legacy / "AGENTS.md"
    override = legacy / "AGENTS.override.md"
    legacy.mkdir()
    default.write_bytes(b"  global\xff\n")
    for value, expected in [("  \t", "global\ufffd"), ("\u3000local\u0085", "local")]:
        override.write_text(value)
        assert run("--instructions", CODEX_HOME=str(legacy)) == expected
    override.unlink()
    override.mkdir()
    assert run("--instructions", CODEX_HOME=str(legacy)) == "global\ufffd"
    override.rmdir()
    override.symlink_to(override.name)
    assert run("--instructions", CODEX_HOME=str(legacy)) == "global\ufffd"
    override.unlink()
    (legacy / "config.toml").write_text("mode = 42\n")
    for name in ["auth.json", ".credentials.json", "ignore"]:
        (legacy / name).write_text("synthetic-data")
    assert run() == str(current)
    run("--unexpected", status=2)
    run("--migrate", "extra", status=2)
    assert not current.exists()
    (home / "override").symlink_to(".codex")
    assert run(
        "--migrate", CODEX_INFINITY_HOME="override", CODEX_HOME="missing"
    ) == str(legacy.resolve())
    assert run(CODEX_INFINITY_HOME="", CODEX_HOME="override") == str(legacy.resolve())
    run("--migrate", CODEX_INFINITY_HOME="missing", CODEX_HOME="override", status=1)
    run("--migrate", CODEX_HOME=".codex/config.toml", status=1)
    assert not current.exists()
    current.symlink_to("missing-target")
    run("--migrate", status=1)
    assert current.is_symlink() and not (home / "missing-target").exists()
    current.unlink()
    assert run("--migrate", CODEX_HOME="") == str(current)
    assert {p.name for p in current.iterdir()} == {
        "config.toml",
        "auth.json",
        ".credentials.json",
    }
    for name in ["auth.json", ".credentials.json"]:
        assert os.readlink(current / name) == str(legacy / name)
    config = current / "config.toml"
    assert (
        not config.is_symlink()
        and config.read_bytes() == (legacy / "config.toml").read_bytes()
    )
    config.write_text("changed\n")
    assert run("--migrate") == str(current)
    assert (
        config.read_text() == "changed\n"
        and (legacy / "config.toml").read_text() == "mode = 42\n"
    )
print("Home preview, precedence, first-use migration and repeated use passed")
