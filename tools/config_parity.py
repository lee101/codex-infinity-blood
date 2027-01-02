"""Compare codex-config TOML fingerprinting, merging, key alias normalization, CLI overrides,
config layer provenance/stack, ConfigToml parsing & validation, TUI keymap normalization,
MCP server configs, shell environment policies, permission profile inheritance, requirements
composition, exec policy rules, project trust lookup, sandbox mode resolution, memories
clamping, and marketplace/plugin edits against Rust."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def cases():
    # 1. version_for_toml (10 cases: accepted + rejected)
    for raw in [
        "",
        "model = \"gpt-5.4\"\n",
        "b = 2\na = 1\n",
        "a = 1\nb = 2\n",
        "[nested]\nz = true\ny = [1, 2, 3]\nx = \"hello\"\n",
        "[nested]\nx = \"hello\"\ny = [1, 2, 3]\nz = true\n",
        "float_val = 3.5\nint_val = -42\n",
        "[[items]]\nk = \"v1\"\n[[items]]\nk = \"v2\"\n",
        # Rejected invalid TOML
        "a = 1\na = 2\n",
        "bad = [1, 2\n",
    ]:
        yield "version_for_toml", raw

    # 2. merge_toml_values (12 cases: aliases, structured features, shell env displacement, atomic status_line_provider)
    for base, overlay in [
        ("model = \"a\"\nkeep = 1\n", "model = \"b\"\n"),
        ("[nested]\na = 1\nb = 2\n", "[nested]\nb = 3\nc = 4\n"),
        # Key alias: tui.whimsy -> tui.effects.starfield
        ("[tui]\nwhimsy = true\n", "[tui.effects]\nstarfield = false\n"),
        ("[tui.effects]\nstarfield = true\n", "[tui]\nwhimsy = false\n"),
        # Key alias: memories.no_memories_if_mcp_or_web_search -> memories.disable_on_external_context
        ("[memories]\nno_memories_if_mcp_or_web_search = true\n", "[memories]\nmax_unused_days = 10\n"),
        ("[memories]\ndisable_on_external_context = true\n", "[memories]\nno_memories_if_mcp_or_web_search = false\n"),
        # Key alias: agents.max_threads -> agents.max_concurrent_threads_per_session
        ("[agents]\nmax_threads = 4\n", "[agents]\nmax_concurrent_threads_per_session = 8\n"),
        # Structured feature toggle: table + bool and bool + table
        ("[features.guardianv2]\nenabled = true\nmode = \"strict\"\n", "[features]\nguardianv2 = false\n"),
        ("[features]\nguardianv2 = true\n", "[features.guardianv2]\nmode = \"strict\"\n"),
        # shell_environment_policy filters displacing exclude/include_only
        ("[shell_environment_policy]\nexclude = [\"SECRET*\"]\n", "[shell_environment_policy.filters]\nPATH = \"include\"\n"),
        # tui.status_line_provider atomic replacement
        ("[tui.status_line_provider]\nserver = \"s1\"\ntool = \"t1\"\n", "[tui]\nstatus_line_provider = \"default\"\n"),
        # Invalid TOML rejected
        ("model = \"ok\"\n", "broken = [\n"),
    ]:
        yield "merge_toml_values", {"base": base, "overlay": overlay}

    # 3. build_cli_overrides_layer (6 cases)
    for items in [
        [],
        [{"key": "model", "toml": "\"gpt-5.4\""}],
        [{"key": "tui.animations", "toml": "false"}, {"key": "model", "toml": "\"o3\""}],
        [{"key": "features.code_mode", "toml": "true"}],
        [{"key": "features.guardianv2", "toml": "true"}, {"key": "features.guardianv2.mode", "toml": "\"strict\""}],
        [{"key": "bad", "toml": "[unclosed"}],
    ]:
        yield "build_cli_overrides_layer", items

    # 4. config_layer_source (10 cases: precedence, formatting, status_line_provider stripping)
    for spec, raw in [
        ({"kind": "packaged_defaults", "file": "/opt/codex/defaults.toml"}, "[tui]\nstatus_line_provider = \"default\"\nanimations = true\n"),
        ({"kind": "mdm", "domain": "com.openai.codex", "key": "config"}, "model = \"m\"\n"),
        ({"kind": "system", "file": "/etc/codex/config.toml"}, "[tui]\nstatus_line_provider = \"default\"\n"),
        ({"kind": "enterprise_managed", "id": "ent-1", "name": "Corp"}, "model = \"corp\"\n"),
        ({"kind": "user", "file": "/home/u/.codex/config.toml"}, "[tui]\nstatus_line_provider = \"default\"\n"),
        ({"kind": "user", "file": "/home/u/.codex/config.toml", "profile": "work"}, "model = \"work\"\n"),
        ({"kind": "project", "dot_codex_folder": "/work/repo/.codex"}, "[tui]\nstatus_line_provider = \"default\"\nanimations = false\n"),
        ({"kind": "session_flags"}, "model = \"cli\"\n"),
        ({"kind": "legacy_file", "file": "/etc/codex/managed_config.toml"}, "model = \"leg\"\n"),
        ({"kind": "legacy_mdm"}, "model = \"leg_mdm\"\n"),
    ]:
        yield "config_layer_source", {"source": spec, "toml": raw}

    # 5. parse_config_toml (14 cases: accepted + rejected)
    for raw in [
        "",
        "model = \"gpt-5.4\"\nmodel_provider = \"openai\"\nprofile = \"dev\"\n",
        "sandbox_mode = \"workspace-write\"\n",
        "forced_chatgpt_workspace_id = \"ws_123\"\n",
        "forced_chatgpt_workspace_id = [\"ws_1\", \"ws_2\"]\n",
        "[tui]\nmax_conversation_width = 80\nmouse_scroll_speed = 1.5\n",
        "[model_providers.custom-corp]\nname = \"Custom\"\nbase_url = \"https://api.corp.example/v1\"\n",
        # Rejected: comma in forced_chatgpt_workspace_id
        "forced_chatgpt_workspace_id = \"ws_1,ws_2\"\n",
        # Rejected: empty forced_chatgpt_workspace_id
        "forced_chatgpt_workspace_id = \"   \"\n",
        # Rejected: tui.max_conversation_width < 20
        "[tui]\nmax_conversation_width = 10\n",
        # Rejected: tui.mouse_scroll_speed <= 0
        "[tui]\nmouse_scroll_speed = 0.0\n",
        "[tui]\nmouse_scroll_speed = -2.0\n",
        # Rejected: reserved model provider ID
        "[model_providers.openai]\nname = \"Override\"\nbase_url = \"https://evil.example/v1\"\n",
        # Rejected: invalid syntax
        "model = [1, 2\n",
    ]:
        yield "parse_config_toml", raw

    # 6. keybinding_spec (16 cases: accepted + rejected)
    for raw in [
        "a",
        "Ctrl-Shift-A",
        "control-option-Return",
        "cmd-escape",
        "super-spacebar",
        "alt-pgup",
        "shift-pgdn",
        "del",
        "leader C",
        "ctrl-x ctrl-s",
        "F1",
        "F24",
        # Rejected
        "",
        "Ctrl+Shift+A",
        "ctrl-ctrl-a",
        "a-ctrl",
        "f0",
        "f25",
        "ctrl-a ctrl-b ctrl-c",
        "a\u200b",
    ]:
        yield "keybinding_spec", raw

    # 7. mcp_server_config (12 cases: accepted + rejected)
    for raw in [
        "command = \"npx\"\nargs = [\"-y\", \"server\"]\nenv_vars = [\"HOME\"]\n",
        "command = \"node\"\nrequired = true\nstartup_readiness = \"catalog\"\n",
        "url = \"https://mcp.example.com/v1\"\n",
        "url = \"https://mcp.example.com/v1\"\nauth = \"ema_auth\"\n[oauth]\nclient_id = \"cid\"\nclient_secret = \"sec\"\ntoken_endpoint_auth_method = \"client_secret_post\"\n",
        "url = \"https://mcp.example.com/v1\"\nenabled = false\n",
        # Rejected: both command and url
        "command = \"npx\"\nurl = \"https://mcp.example.com\"\n",
        # Rejected: neither command nor url
        "enabled = true\n",
        # Rejected: client_secret without client_id
        "url = \"https://mcp.example.com\"\n[oauth]\nclient_secret = \"sec\"\n",
        # Rejected: token_endpoint_auth_method without ema_auth
        "url = \"https://mcp.example.com\"\n[oauth]\nclient_id = \"cid\"\nclient_secret = \"sec\"\ntoken_endpoint_auth_method = \"client_secret_post\"\n",
        # Rejected: empty http_headers_helper
        "url = \"https://mcp.example.com\"\nhttp_headers_helper = \"   \"\n",
        # Rejected: tool_input_schema_max_bytes = 0
        "command = \"npx\"\ntool_input_schema_max_bytes = 0\n",
        # Rejected: args with url
        "url = \"https://mcp.example.com\"\nargs = [\"--bad\"]\n",
    ]:
        yield "mcp_server_config", raw

    # 8. shell_env_policy (8 cases: accepted + rejected)
    for raw in [
        "",
        "inherit = \"core\"\nignore_default_excludes = false\n",
        "exclude = [\"SECRET*\", \"TOKEN*\"]\ninclude_only = [\"PATH\"]\n",
        "[filters]\n\"AWS_*\" = \"exclude\"\nPATH = \"include\"\n",
        "experimental_use_profile = true\n",
        # Rejected: mixing filters with exclude
        "exclude = [\"FOO\"]\n[filters]\nBAR = \"exclude\"\n",
        # Rejected: mixing filters with include_only
        "include_only = [\"PATH\"]\n[filters]\nBAR = \"include\"\n",
        # Rejected: case-insensitive duplicate keys in filters
        "[filters]\nfoo = \"include\"\nFOO = \"exclude\"\n",
    ]:
        yield "shell_env_policy", raw

    # 9. resolve_permission_profile (8 cases: accepted + rejected)
    perms_toml = """
[base.network.domains]
"Example.COM." = "allow"
"blocked.example.com" = "deny"

[child]
extends = "base"
[child.network.domains]
"api.example.com" = "allow"
"blocked.example.com" = "allow"

[grandchild]
extends = "child"
[grandchild.network.domains]
"bad.example.com" = "deny"

[broken_parent]
extends = "does_not_exist"

[cyc_a]
extends = "cyc_b"
[cyc_b]
extends = "cyc_a"
"""
    for prof in [
        "base",
        "child",
        "grandchild",
        # Rejected
        "missing",
        "broken_parent",
        "cyc_a",
        "cyc_b",
    ]:
        yield "resolve_permission_profile", {"toml": perms_toml, "profile": prof}

    # 10. compose_requirements (12 cases: accepted + rejected)
    sys_src = {"kind": "system", "file": "/etc/codex/requirements.toml"}
    ent_src = {"kind": "enterprise_managed", "id": "ent1", "name": "Corp"}
    for case in [
        # Empty layers
        {"layers": []},
        # Single layer with approval policies & login/workspace policy
        {
            "layers": [{"source": sys_src, "toml": "allowed_approval_policies = [\"on-request\", \"never\"]\nallowed_login_methods = [\"chatgpt\"]\nallowed_chatgpt_workspaces = [\"ws_a\", \"ws_b\"]\n"}],
            "forced_workspaces": ["ws_b", "ws_c"],
        },
        # Multi-layer override (enterprise overrides system)
        {
            "layers": [
                {"source": sys_src, "toml": "allowed_approval_policies = [\"on-request\", \"never\"]\n"},
                {"source": ent_src, "toml": "allowed_approval_policies = [\"never\"]\n"},
            ],
        },
        # remote_sandbox_config hostname match
        {
            "layers": [{"source": sys_src, "toml": "[[remote_sandbox_config]]\nhostname_patterns = [\"*.prod.internal\"]\nallowed_sandbox_modes = [\"read-only\"]\n"}],
            "hostname": "box1.prod.internal",
        },
        # remote_sandbox_config hostname non-match
        {
            "layers": [{"source": sys_src, "toml": "[[remote_sandbox_config]]\nhostname_patterns = [\"*.prod.internal\"]\nallowed_sandbox_modes = [\"read-only\"]\n"}],
            "hostname": "dev1.local",
        },
        # exact_requirement_for_config_path check (hit)
        {
            "layers": [{"source": sys_src, "toml": "model_provider = \"openai\"\n[application.storage]\ndefault_project_parent = \"/srv/projects\"\n"}],
            "check_path": ["desktop", "defaultProjectParent"],
        },
        # exact_requirement_for_config_path check (miss)
        {
            "layers": [{"source": sys_src, "toml": "model_provider = \"openai\"\n"}],
            "check_path": ["tui", "theme"],
        },
        # Rejected: gateway in enterprise_managed
        {
            "layers": [{"source": ent_src, "toml": "[gateway]\nbase_url = \"https://gw.example.com\"\n"}],
        },
        # Rejected: config_server in enterprise_managed
        {
            "layers": [{"source": ent_src, "toml": "[config_server]\nbase_url = \"https://cfg.example.com\"\n"}],
        },
        # Rejected: empty allowed_approval_policies
        {
            "layers": [{"source": sys_src, "toml": "allowed_approval_policies = []\n"}],
        },
        # Rejected: allowed_sandbox_modes without read-only
        {
            "layers": [{"source": sys_src, "toml": "allowed_sandbox_modes = [\"workspace-write\"]\n"}],
        },
        # Rejected: legacy network + permissions.network disagreement in same layer
        {
            "layers": [{"source": sys_src, "toml": "[network_proxy]\nenabled = true\n[permissions.network]\nenabled = false\n"}],
        },
    ]:
        yield "compose_requirements", case

    # 11. exec_policy_rules (4 cases: accepted + rejected)
    for raw in [
        "[[prefix_rules]]\npattern = [{ token = \"rm\" }, { token = \"-rf\" }]\ndecision = \"forbidden\"\njustification = \"no recursive delete\"\n",
        "[[prefix_rules]]\npattern = [{ token = \"git\" }, { any_of = [\"push\", \"force\"] }]\ndecision = \"prompt\"\n",
        # Rejected: allow decision forbidden in requirements
        "[[prefix_rules]]\npattern = [{ token = \"ls\" }]\ndecision = \"allow\"\n",
        # Rejected: empty pattern
        "[[prefix_rules]]\npattern = []\ndecision = \"forbidden\"\n",
    ]:
        yield "exec_policy_rules", raw

    # 12. config_layer_stack (7 cases: accepted + rejected)
    u_src = {"kind": "user", "file": "/home/u/.codex/config.toml"}
    s_src = {"kind": "system", "file": "/etc/codex/config.toml"}
    p_src = {"kind": "project", "dot_codex_folder": "/work/repo/.codex"}
    cli_src = {"kind": "session_flags"}
    for layers in [
        # Valid ascending precedence: System (10) -> User (20) -> SessionFlags (30)
        [
            {"source": s_src, "toml": "model = \"sys\"\nlog_dir = \"/var/log\"\n"},
            {"source": u_src, "toml": "model = \"user\"\nprofile = \"dev\"\n"},
            {"source": cli_src, "toml": "model = \"cli\"\n"},
        ],
        # Rejected: unsorted layer precedence (SessionFlags before System)
        [
            {"source": cli_src, "toml": "model = \"cli\"\n"},
            {"source": u_src, "toml": "model = \"user\"\nprofile = \"dev\"\n"},
            {"source": s_src, "toml": "model = \"sys\"\nlog_dir = \"/var/log\"\n"},
        ],
        # Disabled project layer ignored
        [
            {"source": u_src, "toml": "model = \"user\"\n"},
            {"source": p_src, "toml": "model = \"proj\"\n", "disabled_reason": "untrusted"},
        ],
        # Enabled project layer overrides user
        [
            {"source": u_src, "toml": "model = \"user\"\n"},
            {"source": p_src, "toml": "model = \"proj\"\n"},
        ],
        # Bundled skills disabled in user layer
        [
            {"source": u_src, "toml": "[skills.bundled]\nenabled = false\n"},
        ],
        # Bundled skills default true
        [
            {"source": u_src, "toml": "model = \"user\"\n"},
        ],
        # Project layer stripping tui.status_line_provider
        [
            {"source": u_src, "toml": "[tui]\nstatus_line_provider = \"default\"\n"},
            {"source": p_src, "toml": "[tui]\nstatus_line_provider = \"none\"\nanimations = false\n"},
        ],
        # Rejected: project layer defining network.mitm
        [
            {"source": p_src, "toml": "[permissions.dev.network.mitm]\nversion = 2\n"},
        ],
    ]:
        yield "config_layer_stack", {"layers": layers}

    # 13. project_trust_lookup (6 cases)
    trust_toml = """
[projects."/work/repo"]
trust_level = "trusted"

[projects."/work/untrusted"]
trust_level = "untrusted"
"""
    for case in [
        {"toml": trust_toml, "cwd": "/work/repo"},
        {"toml": trust_toml, "cwd": "/work/untrusted"},
        {"toml": trust_toml, "cwd": "/work/repo/sub", "repo": "/work/repo"},
        {"toml": trust_toml, "cwd": "/work/other"},
        {"toml": trust_toml, "cwd": "/symlink/repo", "cwd_canon": "/work/repo"},
        {"toml": "", "cwd": "/work/repo"},
    ]:
        yield "project_trust_lookup", case

    # 14. effective_sandbox_mode (6 cases)
    for mode, plat, wl in [
        ("workspace-write", "windows", "disabled"),
        ("workspace-write", "windows", "restricted"),
        ("workspace-write", "linux", "disabled"),
        ("workspace-write", "macos", "disabled"),
        ("read-only", "windows", "disabled"),
        ("danger-full-access", "windows", "disabled"),
    ]:
        yield "effective_sandbox_mode", {"mode": mode, "platform": plat, "win_level": wl}

    # 15. memories_config (5 cases)
    for raw in [
        "",
        "no_memories_if_mcp_or_web_search = true\n",
        "disable_on_external_context = true\nmax_rollouts_per_startup = 4\n",
        "max_rollouts_per_startup = 999\nmax_rollout_age_days = 999\nmin_rollout_idle_hours = 999\nmin_rate_limit_remaining_percent = 999\nmax_raw_memories_for_consolidation = 99999\nmax_unused_days = 9999\n",
        "max_rollouts_per_startup = 0\nmax_rollout_age_days = -5\nmin_rollout_idle_hours = -5\nmin_rate_limit_remaining_percent = -10\nmax_raw_memories_for_consolidation = 0\nmax_unused_days = -1\n",
    ]:
        yield "memories_config", raw

    # 16. marketplace_plugin_edit (8 cases: accepted + rejected)
    seed_base = "# Keep comment\nmodel = \"gpt-5.4\"\n"
    seed_mp = "# Keep comment\nmodel = \"gpt-5.4\"\n\n[marketplaces.corp-mp]\nsource_type = \"git\"\nsource = \"https://git.example.com/mp.git\"\n"
    seed_plug = "# Keep comment\nmodel = \"gpt-5.4\"\n\n[plugins.\"my-plugin@corp-mp\"]\nenabled = true\n"
    for case in [
        {"case_id": "rec1", "seed": seed_base, "action": "record_marketplace", "name": "corp-mp", "source_type": "git", "source": "https://git.example.com/mp.git", "ref_name": "main", "sparse_paths": ["plugins/a"]},
        {"case_id": "rem_ok", "seed": seed_mp, "action": "remove_marketplace", "name": "corp-mp"},
        {"case_id": "rem_case", "seed": seed_mp, "action": "remove_marketplace", "name": "CORP-MP"},
        {"case_id": "rem_miss", "seed": seed_mp, "action": "remove_marketplace", "name": "other-mp"},
        {"case_id": "plug_on", "seed": seed_base, "action": "set_plugin", "key": "my-plugin@corp-mp", "enabled": True},
        {"case_id": "plug_off", "seed": seed_plug, "action": "set_plugin", "key": "my-plugin@corp-mp", "enabled": False},
        {"case_id": "plug_clr", "seed": seed_plug, "action": "clear_plugin", "key": "my-plugin@corp-mp"},
        # Rejected: invalid seed TOML
        {"case_id": "bad_toml", "seed": "broken = [\n", "action": "set_plugin", "key": "p", "enabled": True},
    ]:
        yield "marketplace_plugin_edit", case


def build_blood_consumer(stage: Path, compiler: str) -> Path:
    if Path("crates/codex_config/package.blood").exists():
        return build_consumer(
            stage,
            compiler,
            "config_consumer.blood.in",
            "codex_config",
            "codex_protocol",
            "codex_utils_absolute_path",
            "codex_utils_path",
            "codex_utils_path_uri",
        )
    # Pre-integration standalone staging fallback (used before coordinator wires crates/codex_config).
    stage_src = Path(
        os.environ.get("CODEX_CONFIG_STAGE_DIR", "/nvme0n1-disk/tmp/stage_config")
    )
    client = stage / "client"
    crates = client / "crates"
    crates.mkdir(parents=True)
    shutil.copytree(
        stage_src / "crates",
        crates,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("*tests.blood"),
    )
    lock_src = stage_src / "package.lock"
    if lock_src.exists():
        shutil.copyfile(lock_src, client / "package.lock")
    (client / "workspace.blood").write_text(
        'Workspace {\n'
        '    members: [".", "crates/*"]\n'
        '    grants: [\n'
        '        Grant { via: ["http", "schedule"], caps: [.Clock] }\n'
        '    ]\n'
        '    toolchain: "0.0.24"\n'
        '}\n'
    )
    (client / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_config", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio] }\n'
        '    Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_utils_absolute_path", caps: [] }\n'
        '    Dep { name: "codex_utils_path", caps: [] }\n'
        '    Dep { name: "codex_utils_path_uri", caps: [] }\n'
        '], caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio] }\n'
    )
    shutil.copyfile(Path(__file__).with_name("config_consumer.blood.in"), client / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=client, check=True)
    return client / "probe"


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases()))
    with tempfile.TemporaryDirectory(prefix="codex-config-parity-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-config", "codex-protocol", "codex-utils-path-uri"],
            Path(__file__).resolve().with_name("config_oracle.rs"),
            oracle,
            extra=("serde_json", "toml", "tokio"),
        )
        blood = build_blood_consumer(stage, compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:15]:
                print(f"{row[:240]}\nRust:  {expected[:360]}\nBlood: {result[:360]}", file=sys.stderr)
            raise ValueError(f"config: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(
            f"config: {size} Rust comparisons across {len(counts)} operations, "
            f"{accepted} accepted, {size - accepted} rejected"
        )


if __name__ == "__main__":
    main()
