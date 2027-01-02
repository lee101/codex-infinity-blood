"""Compare codex-utils-cli overrides, legacy keys, migration hints, cloud/shared/server options, resume hints, and terminal sanitization against Rust."""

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


def cases():
    # 1. ApprovalModeCliArg
    for s in ["on-request", "never", "untrusted", "ON-REQUEST", ""]:
        yield "approval_mode", s

    # 2. SandboxModeCliArg
    for s in ["read-only", "workspace-write", "danger-full-access", "readonly", ""]:
        yield "sandbox_mode", s

    # 3. format_env_display
    yield "format_env", {"env": None, "vars": []}
    yield "format_env", {"env": {}, "vars": []}
    yield "format_env", {"env": {"Z": "1", "A": "2", "M": "3"}, "vars": []}
    yield "format_env", {"env": None, "vars": ["TOKEN", "PATH"]}
    yield "format_env", {"env": {"HOME": "/tmp", "API": "x"}, "vars": ["TOKEN", "AWS_KEY"]}

    # 4. resume_command & resume_hint
    tid = "123e4567-e89b-12d3-a456-426614174000"
    for name, i in [
        ("my-thread", tid),
        (None, tid),
        ("", tid),
        (None, None),
        ("", None),
        ("-starts-with-dash", None),
        ("two words", None),
        ("quote'case", None),
        ("both 'and' \"q\"", tid),
        ("my-thread", None),
    ]:
        yield "resume", {"name": name, "id": i}

    # 5. sanitize_terminal_text
    for s in [
        "",
        "plain text",
        "keep\ttabs\nand\nnewlines",
        "\x1b[31mred\x1b[0m",
        "\x1b[1;38;5;196mbold\x1b[m plain",
        "\u009b32mgreen\u009b0m",
        "\x1b]8;;https://example.com\x07click\x1b]8;;\x07",
        "\x1b]8;id=42;https://example.com\x1b\\link text\x1b]8;;\x1b\\",
        "\u009d8;;https://x.test\u009cvisible\u009d8;;\u009c",
        "a\x00b\x01c\x07d\x08e\x0bf\x0cg\x0dh\x1fi\x7fj",
        "utf8 café \u0080\u0085\u009f日本語\x1b[2Jdone",
        "unterminated\x1b[31;1",
        "unterminated-osc\x1b]8;;https://a.b",
        "\x1b]8;;https://a\x1bxstill-in-osc\x1b\\after",
    ]:
        yield "sanitize", s

    # 6. parse_overrides
    for raw in [
        ["model=o3"],
        ["model=\"gpt-5.2\""],
        ["model='gpt-5.1'"],
        ["use_legacy_landlock=true"],
        ["a=42", "b=-17", "c=true", "d=false", "e=3.5"],
        ["arr=[1, 2, 3]", "tbl={a = 1, b = 'two'}"],
        ["nested={a.b = 1, c = [true, false]}"],
        ["raw_str=\"quoted fallback"],
        ["bare_eq=foo=bar=baz"],
        ["hex=0x2a", "oct=0o17", "bin=0b1010"],
        ["dt=2025-05-01"],
        ["features.guardianv3=[512,true,true,true,['route',100],{retrieval_instructions='read'},1]"],
        ["features.guardianv3.housekeeper=['route',250]"],
        ["profiles.dev.features.guardianv3.housekeeper=['r',50]"],
        ["missing-equals"],
        ["=empty-key"],
        ["   =spaces-key"],
    ]:
        yield "parse_overrides", raw

    # 7. legacy_keys
    for raw in [
        [
            "mcp_servers.dev.env.SECRET='example'",
            "mcp_servers.dev.http_headers_helper_env_vars=[]",
            "mcp_servers = { 'example.org' = { env = { OTHER = 'value' } } }",
            "use_legacy_landlock=true",
            "tui.whimsy=false",
            "hooks.Stop=[{hooks=[{command_windows='example'}]}]",
            "permissions.local.filesystem = { '/tmp/example' = 'read' }",
            "skills.config = [{path='example', enabled=true}]",
            "features = {'guardianv3.shadow_enabled'=true, 'guardianv2.thread_context'=false}",
            "profiles.dev.features = {'guardianv3.shadow_enabled'=true}",
        ],
        ["agents={max_threads=4}", "agents.max_concurrent_threads_per_session=4"],
        ["memories.no_memories_if_mcp_or_web_search=true"],
        ["ghost_snapshot.ignore_untracked_files_over_bytes=1024"],
        ["ghost_snapshot.large_untracked_dir_warning_threshold=50"],
        ["desktop={anything={deep=123}}"],
        ["features.guardianv3=[512,true,true,true,['route',100],{retrieval_instructions='read'},1]"],
        ["profiles.dev.features.guardianv3.reviewer=['read',true]"],
        ["missing-equals", "future_setting=true"],
        ["unknown_root=1"],
        ["tui.unknown_sub=1"],
    ]:
        yield "legacy_keys", raw

    # 8. override_usage (capture + record + tui_migration_hint)
    for raw, analytics in [
        (["model=m1", "model=m2", "mcp_servers.srv.env.TOK=x"], None),
        (["model=m1", "mcp_servers.srv.env.TOK=x"], False),
        (["model=m1"], True),
        (["personality=pragmatic"], None),
        (["agents={enabled=true}", "log_dir=/tmp/x", "memories={use_memories=true,generate_memories=false}"], None),
        (["model=o3", "log_dir=/a", "model_catalog_json=/b", "web_search=live"], None),
        (["bad_key=1"], None),
    ]:
        yield "override_usage", {"raw": raw, "analytics": analytics}

    # 9. cloud_validate
    base_shared = {}
    for enabled, env, shared, ov, saved in [
        (False, None, base_shared, [], False),
        (False, "env-1", base_shared, [], False),
        (True, None, base_shared, [], False),
        (True, "env-1", base_shared, [], False),
        (True, "   ", base_shared, [], False),
        (True, None, {"oss": True}, [], False),
        (True, None, {"worktree": True}, [], False),
        (True, None, {"sandbox_mode": "read-only"}, [], False),
        (True, None, {"auto_review": True}, [], False),
        (True, None, {"yolo": True}, [], False),
        (True, None, {"bypass_hook_trust": True}, [], False),
        (True, None, {"add_dir": ["/tmp"]}, [], False),
        (True, None, {"config_profile_v2": "dev"}, [], False),
        (True, "env-1", base_shared, [], True),
        (True, None, {"model": "o3"}, [], True),
        (True, None, base_shared, ["model=o3"], True),
        (True, None, base_shared, ["model=o3", "tui.theme=dark", "forced_login_method=api", "features.tui_multi_backend=true"], False),
        (True, None, base_shared, ["sandbox_mode=read-only"], False),
    ]:
        yield "cloud_validate", {
            "enabled": enabled,
            "environment": env,
            "shared": shared,
            "overrides": ov,
            "use_saved_settings": saved,
        }

    # 10. shared_merge (inherit, subcommand, auto_review)
    yield "shared_merge", {
        "mode": "inherit",
        "base": {"images": ["b.png"], "add_dir": ["/b"]},
        "other": {
            "model": "gpt-5",
            "oss": True,
            "oss_provider": "ollama",
            "config_profile_v2": "work",
            "sandbox_mode": "workspace-write",
            "bypass_hook_trust": True,
            "cwd": "/repo",
            "worktree": True,
            "images": ["r.png"],
            "add_dir": ["/r"],
        },
    }
    yield "shared_merge", {
        "mode": "inherit",
        "base": {"yolo2": True, "model": "sub-m"},
        "other": {"yolo4": True, "model": "root-m", "sandbox_mode": "read-only"},
    }
    yield "shared_merge", {
        "mode": "subcommand",
        "base": {"model": "root-m", "yolo": True, "images": ["r.png"], "add_dir": ["/r"], "worktree": True},
        "other": {"model": "sub-m", "yolo3": True, "images": ["s.png"], "add_dir": ["/s"]},
    }
    yield "shared_merge", {
        "mode": "subcommand",
        "base": {"yolo4": True, "worktree": True},
        "other": {},
    }
    yield "shared_merge", {
        "mode": "auto_review",
        "base": {"auto_review": True},
        "other": {},
    }

    # 11. server_startup
    for args, ov in [
        (["--auth-credentials-store", "keyring", "--model-provider=openai", "--forced-login-method", "api", "--log-dir", "~/logs", "--model-catalog-file=/etc/codex/./models.json"], ["log_dir=/old", "model_provider=old"]),
        (["--auth-credentials-store=file"], ["cli_auth_credentials_store=auto", "model_catalog_json=/x"]),
        (["--forced-login-method=bad"], []),
        (["--model-provider="], []),
        (["--auth-credentials-store=invalid"], []),
    ]:
        yield "server_startup", {"args": args, "overrides": ov}

    # 12. collect_overrides
    for args in [
        ["codex", "-c", "model=a", "exec", "--config", "tui.theme=dark", "-cweb_search=live"],
        ["codex", "-c", "a=1", "exec", "-c", "b=2", "--", "-c", "c=3"],
        ["codex", "resume", "--config=model=x"],
        ["codex", "-c"],
    ]:
        yield "collect_overrides", args


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_utils_cli").exists() and caps_for("codex_utils_cli") != "[]":
        return build_consumer(
            stage,
            compiler,
            "utils_cli_consumer.blood.in",
            "codex_utils_cli",
            "codex_protocol",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_prompts_cli"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace('members: [', 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_utils_cli", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '] }\n'
    )
    shutil.copyfile(Path(__file__).parent / "utils_cli_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="utils-cli-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-utils-cli"],
            Path(__file__).resolve().with_name("utils_cli_oracle.rs"),
            oracle,
            extra=("codex-protocol", "clap", "serde_json", "toml"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust:  {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"utils_cli: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"utils_cli: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
