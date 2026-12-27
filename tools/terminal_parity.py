"""Compare CIB terminal JSON with a new Rust process for each synthetic environment."""

import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, binary = map(Path, sys.argv[1:])
[unit] = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-terminal-detection"])
)
if Path("crates/codex_terminal_detection/lib.blood").read_text() != unit["source"]:
    raise SystemExit("Stale terminal translation")

REFERENCE = r"""
use codex_terminal_detection::*;
fn main() {
    let info = terminal_info();
    let (mux, version) = match &info.multiplexer {
        Some(Multiplexer::Tmux { version }) => (Some("Tmux"), version.as_ref()),
        Some(Multiplexer::Zellij { version }) => (Some("Zellij"), version.as_ref()),
        None => (None, None),
    };
    let vte = info.backend.map(|TerminalBackend::Vte { version }| version);
    println!("{}",serde_json::json!({
        "name": format!("TerminalName.{:?}",info.name),
        "user_agent": user_agent(),
        "multiplexer": mux, "mux_version":version,
        "vte": vte.is_some(), "vte_version": vte.flatten(),
        "ssh":is_ssh_session(), "dev_container":info.is_vscode_dev_container(),
        "stdout_color":format!("StdoutColorLevel.{:?}",stdout_color_level()),
        "interactive_color":format!("StdoutColorLevel.{:?}",terminal_color_level()),
    }));
}
"""


def cases():
    for p in [
        "Apple_Terminal",
        "Ghostty",
        "Rex",
        "Orca",
        "iTerm",
        "Iterm2",
        "iTerm.app",
        "Warp",
        "WarpTerminal",
        "VS Code",
        "Wez-Term",
        "kitty",
        "alacritty",
        "Konsole",
        "GNOME.Terminal",
        "VTE",
        "WindowsTerminal",
        "dumb",
        "x\nUnsafe/é",
        " TMUX ",
        "TmUx",
        "\u3000VsCode\u3000",
        "\u2002",
    ]:
        for extra in [
            {},
            {"TMUX": "x", "ZELLIJ": "1", "REMOTE_CONTAINERS": "true", "WT_SESSION": ""},
            {"ZELLIJ_VERSION": " 1 ", "VTE_VERSION": "bad", "SSH_CONNECTION": ""},
        ]:
            yield {
                "TERM_PROGRAM": p,
                "TERM_PROGRAM_VERSION": "+7001",
                "TERM": "wezterm-mux",
                **extra,
            }
    keys = [
        "GHOSTTY_RESOURCES_DIR",
        "WEZTERM_VERSION",
        "ITERM_SESSION_ID",
        "ITERM_PROFILE",
        "ITERM_PROFILE_NAME",
        "KITTY_WINDOW_ID",
        "ALACRITTY_SOCKET",
        "KONSOLE_VERSION",
        "GNOME_TERMINAL_SCREEN",
        "VTE_VERSION",
        "WT_SESSION",
    ]
    for i, key in enumerate(keys):
        for value in ["", " \t", "1.2"]:
            yield {key: value}
            yield {k: value for k in keys[i:]}
    for version in [
        "4294967295",
        "4294967296",
        "-2",
        "+0",
        " 12",
        "12 ",
        "000123",
        "1_2",
        "",
    ]:
        yield {
            "TERM_PROGRAM": "VTE",
            "TERM_PROGRAM_VERSION": "42",
            "VTE_VERSION": version,
        }
    for term, extra in itertools.product(
        [
            None,
            "dumb",
            "xterm-ghostty",
            "xterm-rex",
            "wezterm",
            "wezterm-mux",
            "xterm-kitty",
            "alacritty",
            "screen-256color",
            "xterm-direct",
            "vt100",
        ],
        [
            {},
            {"WT_SESSION": "1"},
            {"FORCE_COLOR": ""},
            {"FORCE_COLOR": "false"},
            {"FORCE_COLOR": "1"},
            {"FORCE_COLOR": "2", "NO_COLOR": "1"},
            {"FORCE_COLOR": "3"},
            {"FORCE_COLOR": "-1"},
            {"FORCE_COLOR": "0", "CLICOLOR_FORCE": "1"},
            {"CLICOLOR_FORCE": "0"},
            {"CLICOLOR_FORCE": "1"},
            {"COLORTERM": "24bit"},
            {"NO_COLOR": ""},
            {"CI": "true"},
            {"GITHUB_ACTION": "x"},
            {"TERM_PROGRAM": "Apple_Terminal"},
            {"TERM_PROGRAM": "iTerm.app"},
            {"SSH_TTY": "x", "TMUX_PANE": "a"},
        ],
    ):
        yield {"IGNORE_IS_TERMINAL": "1", **({"TERM": term} if term else {}), **extra}


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    (work / "src").mkdir()
    (work / "src/main.rs").write_text(REFERENCE)
    (work / "Cargo.toml").write_text(f"""[package]
name = "terminal-reference"
version = "0.0.0"
edition = "2024"
[dependencies]
codex-terminal-detection = {{ path = {json.dumps(str(root.resolve() / "terminal-detection"))} }}
serde_json = "1"
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", work / "target"],
        cwd=work,
        check=True,
    )
    reference = work / "target/debug/terminal-reference"
    for count, env in enumerate(cases(), 1):
        expected = json.loads(subprocess.check_output([reference], env=env, timeout=5))
        actual = json.loads(
            subprocess.check_output(
                [binary.resolve(), "terminal-info"], env=env, timeout=5
            )
        )
        if actual != expected:
            raise SystemExit(f"{env!r}: {actual!r} != {expected!r}")
    print(f"{count} isolated terminal environments matched Rust")

    # Also compile a real downstream Cargo binary using a renamed dependency.
    # This catches missing host capabilities across both imports and helpers.
    probe = work / "probe"
    (probe / "src").mkdir(parents=True)
    terminal = probe / "terminal"
    (terminal / "src").mkdir(parents=True)
    for name in ("lib.rs", "color.rs"):
        (terminal / "src" / name).write_bytes(
            (root / "terminal-detection/src" / name).read_bytes()
        )
    (terminal / "Cargo.toml").write_text("""[package]
name = "codex-terminal-detection"
version = "0.0.0"
edition = "2024"
[dependencies]
supports-color = "3.0.2"
tracing = "0.1.44"
""")
    (probe / "Cargo.toml").write_text("""[workspace]
members = ["terminal"]
[package]
name = "terminal-probe"
version = "0.0.0"
edition = "2024"
[dependencies]
term = { package = "codex-terminal-detection", path = "terminal" }
""")
    (probe / "src/main.rs").write_text("""
use term::is_ssh_session as remote;
fn detected() -> bool { remote() }
fn main() {
    let found = detected();
    let agent = term::user_agent();
    println!("{found} {agent}");
}
""")
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=probe, check=True)
    exe = work / "linked"
    subprocess.run([compiler, "build", probe, "terminal-probe", exe], check=True)
    for env, result in [
        ({}, b"false unknown\n"),
        (
            {"SSH_TTY": "", "TERM_PROGRAM": "a b", "TERM_PROGRAM_VERSION": "1"},
            b"true a_b/1\n",
        ),
    ]:
        assert subprocess.check_output([exe], env=env, timeout=5) == result
    print("Linked terminal caller passed with and without SSH")
