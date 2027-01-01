"""Test the Linux launcher ABI and the real, pinned sandbox's non-executing CLI."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile


def invoke(executable, args):
    # Keep argv[0] identical even when the physical executables differ.
    result = subprocess.run(
        [b"bwrap", *args], executable=executable, capture_output=True, timeout=10,
    )
    return result.returncode, result.stdout, result.stderr


def verify_launcher(root, compiler, rust=None):
    with tempfile.TemporaryDirectory(prefix="cib-sandbox-") as tmp:
        binary = Path(tmp) / "launcher"
        subprocess.run(
            [compiler, "build", root, "codex-bwrap", binary, "--no-tls"], check=True,
        )
        for args, expected in (
            (["--version"], 0), (["--help"], 0), (["--unsupported-option"], 1),
            ([b"--unknown-\xff"], 1), (["--bind"], 1), (["--setenv", "KEY"], 1),
        ):
            result = invoke(binary, args)
            assert result[0] == expected, (args, result)
            if args == ["--version"]:
                assert result[1] == b"bubblewrap built for Codex\n"
            if rust:
                assert result == invoke(rust, args), args
        if rust:
            for name in ("CODEX_BWRAP_SOURCE_DIR", "CODEX_SKIP_BWRAP_BUILD"):
                out = Path(tmp) / name
                result = subprocess.run(
                    [compiler, "build", root, "codex-bwrap", out, "--no-tls"],
                    env={**os.environ, name: "1"}, capture_output=True, timeout=30,
                )
                assert result.returncode and not out.exists()
                assert b"vendored bubblewrap build" in result.stderr
    print("Linux sandbox launcher: linked pinned bubblewrap, 6 CLI probes passed")


def verify_argv(blood):
    # No namespace creation or subprocess execution: inspect exactly the
    # arguments and pointer sentinel received at the real native boundary.
    with tempfile.TemporaryDirectory(prefix="cib-argv-") as tmp:
        stage = Path(tmp)
        (stage / "fixture.c").write_text(r"""
#include <string.h>
int bwrap_main(int argc, char **argv) {
    if (argc != 6 || argv[argc]) return 5;
    const char *expected[] = {"bwrap", "", "a b", "a\nb", "\xff", "--"};
    for (int i = 0; i < argc; i++) {
        if (!argv[i] || strcmp(argv[i], expected[i])) return 6 + i;
    }
    return 197;
}
""")
        (stage / "package.blood").write_text("""
Package {
    name: "probe"
    entry: "probe.main"
    ffi: Ffi {
        symbols: ["bwrap_main"]
        linux: Link { c_sources: ["fixture.c"] }
    }
}
""")
        code = Path("bindings/codex_bwrap/lib.blood").read_text().replace(
            "namespace codex_packages.p_codex_bwrap", "namespace probe", 1
        )
        (stage / "main.blood").write_text(code + """
pub fn main() -> u8 needs { std.sys.Env } {
    provide { Bubblewrap } { run_cli() }
}
""")
        subprocess.run([blood, "build", "-o", "argv-probe"], cwd=stage, check=True)
        result = invoke(stage / "argv-probe", [b"", b"a b", b"a\nb", b"\xff", b"--"])
        assert result == (197, b"", b""), result
        print("Sandbox adapter: byte argv, empty strings, null sentinel and exit status passed")


def main(blood, root=None, compiler=None):
    if not sys.platform.startswith("linux"):
        return
    verify_argv(blood)
    if root:
        with tempfile.TemporaryDirectory(prefix="cib-bwrap-reference-") as tmp:
            target = Path(os.environ.get("PARITY_TARGET_DIR", tmp)).resolve()
            subprocess.run(
                ["cargo", "build", "--locked", "--offline", "--target-dir", target,
                 "-p", "codex-bwrap", "--bin", "bwrap"],
                cwd=root, check=True,
            )
            verify_launcher(root, compiler, target / "debug/bwrap")


if __name__ == "__main__":
    main(*sys.argv[1:])
