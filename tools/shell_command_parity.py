"""Compare codex-shell-command bash/powershell parsing, command classification, safety, detection, and snapshots against Rust."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import caps_for
from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def cases(root):
    # 1. Shell type detection + is_pathish
    for s in [
        "zsh", "bash", "sh", "pwsh", "powershell", "cmd", "fish", "other",
        "/bin/zsh", "/bin/bash", "/usr/bin/bash", "/bin/sh",
        "powershell.exe", "pwsh.exe", "cmd.exe", "/usr/local/bin/pwsh",
        ".", "..", "./src", "../out", "foo/bar", "C:\\tmp", "plain",
    ]:
        yield "detect_shell_type", s

    # 2. Shell startup scripts
    for st in ["Zsh", "Bash", "Sh", "PowerShell", "Cmd"]:
        yield "startup_script", st

    # 3. Bash plain word-only sequence parser (accepted + rejected)
    for script in [
        "ls -1",
        "ls && pwd; echo 'hi there' | wc -l",
        "echo \"hello world\"",
        "echo 'hi there'",
        "git commit -m \"line1\nline2\"",
        r'echo "/usr"'"'/'"'"local"/bin',
        r'rg -g"*.py" pattern',
        r'echo "\n"',
        r'''echo "~HOME" 'HEAD~1' "HEAD^" 'foo#bar' "=sh" 'file~' ''',
        "echo 123 456",
        # Rejected
        "(ls)",
        "ls || (pwd && echo hi)",
        "ls > out.txt",
        "echo hi & echo bye",
        "echo $(pwd)",
        "echo `pwd`",
        "echo $HOME",
        'echo "hi ${USER}"',
        "find . -{delete,print}",
        "find . -del*",
        "find . -delet?",
        "find . -delet[e]",
        r"find . -de\lete",
        "echo ~",
        "echo HEAD~1",
        "echo HEAD^",
        "echo =sh",
        "echo foo#bar",
        r'echo "\\"',
        "FOO=bar ls",
        "ls &&",
        "&& ls",
        "ls ;; pwd",
        "ls | | wc",
        'rg -g"$VAR" pattern',
    ]:
        yield "bash_plain", script

    for cmd in [
        ["bash", "-lc", "ls -la"],
        ["zsh", "-c", "cat README.md"],
        ["/bin/sh", "-c", "pwd && ls"],
        ["fish", "-c", "ls"],
        ["bash", "-x", "ls"],
    ]:
        yield "bash_lc", cmd

    # 4. ALL 68 PowerShell lowering fixture cases straight from codex-rs!
    fixture_path = Path(root) / "shell-command/src/command_safety/fixtures/powershell_lowering.json"
    for entry in json.loads(fixture_path.read_text()):
        yield "ps_script", entry["script"]

    # 5. PowerShell wrapper extraction, UTF-8 prefixing, tokenization
    for cmd in [
        ["powershell", "-Command", "Write-Host hi"],
        ["powershell", "-nologo", "-command", "Write-Host hi"],
        ["/usr/local/bin/powershell.exe", "-Command", "Write-Host hi"],
        ["pwsh", "-NoProfile", "-c", "Get-ChildItem | Select-String foo"],
        ["powershell", "-Command", "try { [Console]::OutputEncoding=[System.Text.Encoding]::UTF8 } catch {}\nWrite-Host hi"],
        ["powershell", "-UnknownFlag", "-Command", "Write-Host hi"],
        ["bash", "-lc", "echo hi"],
    ]:
        yield "ps_cmd", cmd

    for s in [
        "Get-Content -Raw C:\\repo\\README.md",
        "gc foo\\bar.txt",
        "type notes.md",
        "Write-Output hello",
    ]:
        yield "ps_tokenize", s

    # 6. shlex_join parity
    for toks in [
        ["eza", "--color=always", "src"],
        ["echo", "", "a'b", "c\"d", "^caret", "$var", "a\\b", "plain_123"],
        ["grep", "-R", "COD`EX_SANDBOX", "-n"],
        ["python3", "-c", "import os; print(os.listdir('.'))"],
        ["bad", "nul\x00byte"],
    ]:
        yield "shlex_join", toks

    # 7. parse_command & parse_shell_script classification
    for cmd in [
        ["git", "status"],
        ["git", "grep", "TODO", "src"],
        ["git", "grep", "-l", "TODO", "src"],
        ["git", "ls-files"],
        ["git", "ls-files", "--exclude", "target", "src"],
        ["bash", "-lc", "git status | wc -l"],
        ["bash", "-lc", "echo foo > bar"],
        ["bash", "-lc", 'rg -n "BUG|FIXME|TODO|XXX|HACK" -S | head -n 200'],
        ["bash", "-lc", "rg --files webview/src | sed -n"],
        ["bash", "-lc", "rg --files | head -n 50"],
        ["bash", "-lc", r"rg -l Foo src | xargs perl -pi -e 's/Foo/Bar/g'"],
        ["bash", "-lc", "cat webview/README.md"],
        ["zsh", "-lc", "cat README.md"],
        ["bash", "-lc", "bat --theme TwoDark README.md"],
        ["bash", "-lc", "less -p TODO README.md"],
        ["bash", "-lc", "cd foo && cat foo.txt"],
        ["bash", "-lc", "cd -- -weird && cat foo.txt"],
        ["bash", "-lc", "cd foo && bar"],
        ["bash", "-lc", "ls -la | sed -n '1,120p'"],
        ["eza", "--color=always", "src"],
        ["exa", "-I", "target", "."],
        ["tree", "-L", "2", "src"],
        ["du", "-d", "2", "."],
        ["bash", "-lc", "head -n 50 Cargo.toml"],
        ["bash", "-lc", "head Cargo.toml"],
        ["bash", "-lc", "cat tui/Cargo.toml | sed -n '1,200p'"],
        ["bash", "-lc", "tail -n +522 README.md"],
        ["bash", "-lc", "tail -n 30 README.md"],
        ["grep", "-R", "CODEX_SANDBOX_ENV_VAR", "-n", "core/src/spawn.rs"],
        ["grep", "-R", "src/main.rs", "-n", "."],
        ["fd", "-Hd", "2", "main", "src/app"],
        ["fd", "./src"],
        ["find", "src", "-name", "*.rs"],
        ["awk", "{print $1}", "Cargo.toml"],
        ["nl", "-s", "  ", "Cargo.toml"],
        ["sed", "-n", "1,50p", "Cargo.toml"],
        ["sed", "-i", "s/a/b/", "Cargo.toml"],
        ["bash", "-lc", 'python3 -c "import os; print(os.listdir(\'.\'))"'],
        ["bash", "-lc", 'python -c "print(\'hello\')"'],
        ["powershell.exe", "-NoProfile", "-Command", "Get-Content -Raw Cargo.toml"],
        ["powershell.exe", "-Command", "Get-ChildItem"],
    ]:
        yield "parse_command", cmd

    yield "parse_shell_script", "cd /repo && rg -n \"codex\" src -S | head -n 50"

    # 8. Dangerous command detection (POSIX + Windows)
    for plat, cmd in [
        ("Posix", ["rm", "-rf", "/"]),
        ("Posix", ["/bin/rm", "-fr", "/tmp/example"]),
        ("Posix", ["rm", "--force", "/tmp/example"]),
        ("Posix", ["sudo", "rm", "-rf", "/tmp/example"]),
        ("Posix", ["env", "TARGET=/tmp/x", "rm", "-rf", "/tmp/x"]),
        ("Posix", ["env"] * 8 + ["rm", "-rf", "/tmp/x"]),
        ("Posix", ["env"] * 9 + ["rm", "-rf", "/tmp/x"]),
        ("Posix", ["bash", "-lc", "printf x | rm -rf /tmp/example"]),
        ("Posix", ["bash", "-lc", "if test -d /tmp/x; then rm --force /tmp/x; fi"]),
        ("Posix", ["bash", "-lc", 'rm -rf "$TARGET" >/dev/null']),
        ("Posix", ["bash", "-lc", 'for target in /tmp/a /tmp/b; do rm -r -f "$target"; done']),
        ("Posix", ["bash", "-lc", 'echo "$(rm -rf /tmp/example)"']),
        ("Posix", ["bash", "-lc", "bash -c 'rm -rf /tmp/example'"]),
        ("Posix", ["bash", "-lc", "trap 'rm -rf /tmp/example' EXIT"]),
        ("Posix", ["rm", "-r", "/tmp/example"]),
        ("Posix", ["rm", "--", "-f"]),
        ("Posix", ["bash", "-lc", "echo 'rm -rf /tmp/example'"]),
        ("Posix", ["bash", "-lc", "cmd=rm; $cmd -rf /tmp/example"]),
        ("Posix", ["bash", "-lc", "if then rm -rf /tmp/example"]),
        ("Posix", ["bash", "-lc", "trap 'echo rm -rf /tmp/example' EXIT"]),
        ("Windows", ["powershell", "-NoLogo", "-Command", "Start-Process 'https://example.com'"]),
        ("Windows", ["powershell", "-Command", "Start-Process('https://example.com');"]),
        ("Windows", ["powershell", "-Command", "Start-Process('hTtPs://example.com');"]),
        ("Windows", ["powershell", "-Command", "Start-Process notepad.exe"]),
        ("Windows", ["powershell", "-Command", "Remove-Item test -Force"]),
        ("Windows", ["powershell", "-Command", "Remove-Item test -Recurse -Force"]),
        ("Windows", ["pwsh", "-Command", "ri test -Force"]),
        ("Windows", ["powershell", "-Command", "Remove-Item test"]),
        ("Windows", ["powershell", "-Command", "if ($true) { Remove-Item test -Force}"]),
        ("Windows", ["powershell", "-Command", "Write-Host hi;Remove-Item -Force C:\\tmp"]),
        ("Windows", ["cmd", "/c", "start", "https://example.com"]),
        ("Windows", ["cmd", "/c", "del", "/f", "test.txt"]),
        ("Windows", ["cmd", "/c", "del", "test.txt"]),
        ("Windows", ["cmd", "/c", "rd", "/s", "/q", "test"]),
        ("Windows", ["cmd", "/c", "rd", "/s", "test"]),
        ("Windows", ["cmd", "/c", "echo hi&&del /f file.txt"]),
        ("Windows", ["cmd", "/c", "echo hi&rmdir /s /q testdir"]),
        ("Windows", ["cmd", "/c", "echo", "del", "/f"]),
        ("Windows", ["msedge.exe", "https://example.com"]),
        ("Windows", ["explorer.exe", "."]),
        ("Windows", ["explorer.exe", "https://example.com"]),
        ("Windows", ["rundll32.exe", "url.dll,FileProtocolHandler", "https://example.com"]),
    ]:
        yield "dangerous", {"platform": plat, "command": cmd}

    for sc, cmds in [
        ("echo hi && Remove-Item foo", [["echo", "hi"], ["Remove-Item", "foo"]]),
        ("echo hi | Remove-Item foo", [["echo", "hi"], ["Remove-Item", "foo"]]),
        ("Set-Alias x Start-Process; x https://example.com", [["Set-Alias", "x", "Start-Process"], ["x", "https://example.com"]]),
    ]:
        yield "ps_independent", {"script": sc, "commands": cmds}

    # 9. Shell snapshots: capture scripts, posix expand fn, brokered restore, parse, credential prep
    for st in ["Bash", "Zsh", "Sh", "PowerShell"]:
        for interactive in (True, False):
            for source_mode in (False, True):
                yield "snapshot_script", {
                    "shell_type": st,
                    "interactive": interactive,
                    "declarations": True,
                    "environment": True,
                    "source_mode": source_mode,
                }

    yield "posix_expand_fn", {}

    for env, remove in [
        ({}, True),
        ({"CODEX_NETWORK_PROXY_SNAPSHOT_BROKERED_VALUE_API_KEY": "d", "CODEX_NETWORK_PROXY_SNAPSHOT_BROKERED_UNSET_OLD": "1", "CODEX_NETWORK_PROXY_SNAPSHOT_BROKERED_VALUE_1BAD": "x"}, True),
        ({"CODEX_NETWORK_PROXY_SNAPSHOT_BROKERED_VALUE_A": "1", "CODEX_NETWORK_PROXY_SNAPSHOT_BROKERED_VALUE_B": "2"}, False),
    ]:
        yield "broker_exports", {"env": env, "remove_copies": remove}

    for st, payload in [
        ("Bash", "# Snapshot file\n# Functions\n\n\x00# aliases 0\n\n\x00FOO\x00declare -x FOO=\"bar\"\n\x00CODEX_THREAD_ID\x00declare -x CODEX_THREAD_ID=\"t1\"\n\x00\x00FOO=bar\x00"),
        ("Sh", "\x00CODEX_SNAPSHOT_POSIX_STARTUP\x00/tmp/env.sh\x00A=1\x00\x00# Snapshot file\n\x00# aliases 0\n\x00\x00BAR=baz\x00\x00BAR=baz\x00"),
        ("PowerShell", "# Snapshot file\x00"),
        ("Bash", "no marker here\x00\x00\x00"),
    ]:
        yield "snapshot_parse", {"shell_type": st, "payload": payload}

    yield "prepare_creds", {
        "shell_type": "Bash",
        "payload": "# Snapshot file\n# Functions\n\n\x00# aliases 0\n\n\x00MY_ALIAS\x00declare -x MY_ALIAS=\"prefix-REAL_SECRET_VALUE_1234-suffix\"\n\x00PLAIN\x00declare -x PLAIN=\"hello\"\n\x00\x00",
        "original": {"API_KEY": "DUMMY_TOKEN_VALUE_9999", "MY_ALIAS": "prefix-DUMMY_TOKEN_VALUE_9999-suffix", "PLAIN": "hello"},
        "restored": {"API_KEY": "REAL_SECRET_VALUE_1234"},
        "configured": {},
        "discovered": {"API_KEY": "DUMMY_TOKEN_VALUE_9999", "MY_ALIAS": "prefix-DUMMY_TOKEN_VALUE_9999-suffix"},
        "allowed": {"API_KEY": "DUMMY_TOKEN_VALUE_9999", "MY_ALIAS": "prefix-DUMMY_TOKEN_VALUE_9999-suffix", "PLAIN": "hello"},
        "brokered_keys": ["API_KEY"],
        "brokered_alias_keys": [],
        "allowed_brokered_keys": ["API_KEY"],
        "secret": "REAL_SECRET_VALUE_1234",
        "dummy": "DUMMY_TOKEN_VALUE_9999",
    }


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_shell_command").exists() and caps_for("codex_shell_command") != "[]":
        return build_consumer(
            stage,
            compiler,
            "shell_command_consumer.blood.in",
            "codex_shell_command",
            "codex_protocol",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_shell_cmp"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace('members: [', 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_shell_command", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '] }\n'
    )
    shutil.copyfile(Path(__file__).parent / "shell_command_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases(root)))
    with tempfile.TemporaryDirectory(prefix="shell-command-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-shell-command"],
            Path(__file__).resolve().with_name("shell_command_oracle.rs"),
            oracle,
            extra=("codex-protocol", "serde_json"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"shell_command: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"shell_command: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
