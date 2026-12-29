"""Build and smoke-test a source-only distribution without Rust or Codex on PATH."""

from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "source"
        tools = root / "bin"
        tools.mkdir()
        for name in (
            "blood",
            "cc",
            "gcc",
            "clang",
            "ld",
            "ld.lld",
            "as",
            "ar",
            "xcrun",
            "xcode-select",
            "dsymutil",
            "sh",
            "uname",
            "pkg-config",
        ):
            if exe := shutil.which(name):
                (tools / name).symlink_to(exe)
        for pattern in (
            "*.blood",
            "package.lock",
            "*.c",
            "*.h",
            "crates/**/*.blood",
            "crates/**/package.lock",
            "native/**/*.c",
            "native/**/*.h",
        ):
            for path in ROOT.glob(pattern):
                dest = source / path.relative_to(ROOT)
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, dest)
        env = {"PATH": str(tools), "HOME": tmp, "TMPDIR": tmp}
        subprocess.run(
            ["blood", "build", "-o", "cib"],
            cwd=source,
            env={**env, "HOME": str(Path.home())},
            check=True,
            timeout=300,
        )
        env["PATH"] = str(root / "empty")

        def run(*args, stdin=""):
            return subprocess.run(
                [source / "cib", *args],
                env=env,
                cwd=root,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            ).stdout

        assert run("tokens", "abcd") == "1\n"
        assert run("app-server", stdin="not json\n") == run(
            "app-server", "--native", stdin="not json\n"
        )
        assert "Blood chat" in run()


if __name__ == "__main__":
    main()
