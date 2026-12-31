"""Compare codex-plugin loading, resource binding and bundled hooks against upstream."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import tomllib


def oracle(stage, root):
    project = stage / "rust"
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(
        Path(__file__).with_name("plugin_load_oracle.rs"), project / "src/main.rs"
    )
    manifest = """[package]
name="plugin-load-oracle"
version="0.1.0"
edition="2024"
[dependencies]
http="1"
serde_json="1"
"""
    for name in (
        "plugin",
        "protocol",
        "config",
        "utils/plugins",
        "utils/path-uri",
        "utils/absolute-path",
    ):
        package = "codex-" + name.replace("/", "-")
        manifest += f"{package}={{path={json.dumps(str(root / name))}}}\n"
    manifest += "[profile.dev]\ndebug=0\n"
    # Keep the workspace's proxy-enabled WebSocket forks.
    patches = tomllib.loads((root / "Cargo.toml").read_text())["patch"]
    for source, deps in patches.items():
        manifest += f"[patch.{json.dumps(source)}]\n"
        for name, dep in deps.items():
            if name in ("tokio-tungstenite", "tungstenite"):
                manifest += f'{name}={{git="{dep["git"]}",rev="{dep["rev"]}"}}\n'
    (project / "Cargo.toml").write_text(manifest)
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    subprocess.run(
        ["cargo", "build", "--quiet", "--offline", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=600,
    )
    return target / "debug/plugin-load-oracle"


def consumer(stage, blood):
    project = stage / "consumer"
    packages = (
        "plugin",
        "utils_absolute_path",
        "utils_path_uri",
        "utils_plugins",
        "core_plugin_common",
        "utils_path",
        "utils_model_facing_id",
    )
    for package in packages:
        crate = Path("crates") / ("codex_" + package)
        shutil.copytree(
            crate, project / crate, ignore=shutil.ignore_patterns("*tests.blood")
        )
    (project / "workspace.blood").write_text(
        'Workspace { members: [".","crates/*"], toolchain: "0.0.24" }\n'
    )
    shutil.copyfile(
        Path(__file__).with_name("plugin_load_consumer.blood.in"),
        project / "main.blood",
    )
    deps = ", ".join(
        f'Dep {{ name: "codex_{name}", caps: [] }}' for name in packages[:4]
    )
    (project / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", '
        f"deps: [{deps}], caps: [.Env,.Stdio] }}\n"
    )
    subprocess.run(
        [blood, "build", "-o", "probe"], cwd=project, check=True, timeout=180
    )
    return project / "probe"


def cases():
    for disabled in (
        [],
        ["zeta@test"],
        ["remote-zeta@test"],
        ["broken@test"],
        ["inactive@test"],
        ["missing"],
        ["alpha@test", "zeta@test"],
    ):
        yield ["load", *disabled]
    for text in (
        "",
        "\u2003\n\t ",
        "  a\nb\u00a0c\u0085d  ",
        "a\u200bb",
        "猫" * 1025,
        "a" * 1023 + "\nend",
        "😀" * 1023 + "字b",
    ):
        yield ["description", text]
    for path in (
        "plugin",
        "plugin/icons/logo.svg",
        "plugin-other/logo",
        "other",
        "plugin/assets/../logo",
        "plugin/../bad",
        "plugin/a%20b",
    ):
        yield ["resource", "file:///" + path]
    for name in (
        "browser",
        "chrome",
        "chrome-dev",
        "chrome-internal",
        "computer-use",
        "unified-computer-use",
        "other",
    ):
        for server in ("node_repl", "cua_repl"):
            for event in ("Stop", "Interrupt", "SubagentStop", "SessionStart"):
                for matcher, input_kind in (("", ""), ("", "extra"), ("all", "")):
                    yield [
                        "hook",
                        name + "@openai-bundled",
                        event,
                        server,
                        "turn_ended",
                        matcher,
                        "",
                        input_kind,
                    ]
    for event in ("Stop", "Interrupt", "SubagentStop", "SessionStart"):
        for app in ("connector_openai_browser", "other", ""):
            for extra in ("", "extra"):
                yield [
                    "hook",
                    "browser@openai-curated-remote",
                    event,
                    "codex_apps",
                    "browser.turn_ended",
                    "",
                    app,
                    extra,
                ]
        for matcher in ("", "^(startup|compact)$", "startup"):
            for extra in ("", "extra"):
                yield [
                    "hook",
                    "codex-dream-memory@openai-bundled",
                    event,
                    "codex_apps",
                    "codex_dream_memory.get_mec",
                    matcher,
                    "",
                    extra,
                ]


def main(stage, root, blood):
    rows = list(cases())
    payload = json.dumps(rows, ensure_ascii=False).encode()

    def run(binary):
        output = subprocess.check_output([binary], input=payload, timeout=30)
        return [json.loads(line) for line in output.splitlines()]

    observed = run(consumer(stage, blood))
    expected = run(oracle(stage, root))
    for case, actual, reference in zip(rows, observed, expected, strict=True):
        if actual != reference:
            raise AssertionError(f"{case!r}: Blood={actual!r}, Rust={reference!r}")
    print(
        f"Matched {len(rows)} Rust codex-plugin load, description, resource and hook cases"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
