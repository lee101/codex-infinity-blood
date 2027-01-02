"""Compare codex-prompts templates, model messages, guardian/multi-agent/permissions instructions, realtime prompts, review requests, and update_plan filtering against Rust."""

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


def init_git_repo(repo: Path):
    repo.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (repo / "a.txt").write_text("hello\n")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "checkout", "-b", "feature"], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (repo / "b.txt").write_text("world\n")
    subprocess.run(["git", "add", "b.txt"], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "commit", "-m", "feat"], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cases(git_repo: Path):
    # 1. All embedded constants
    yield "constants", {}

    # 2. Review exit rendering
    for res in ["", "No issues found.", "Finding 1\nFinding 2\n{{ literal }}"]:
        yield "review_exit", res

    # 3. Review request hints, prompts, and git merge-base resolution
    repo_s = str(git_repo)
    for req in [
        {"target": {"type": "uncommittedChanges"}},
        {"target": {"type": "uncommittedChanges"}, "user_facing_hint": "custom hint"},
        {"target": {"type": "commit", "sha": "1234567890abcdef", "title": "Fix bug"}},
        {"target": {"type": "commit", "sha": "1234567890abcdef", "title": None}},
        {"target": {"type": "commit", "sha": "abc", "title": "Short"}},
        {"target": {"type": "custom", "instructions": "  Audit auth flow  "}},
        {"target": {"type": "custom", "instructions": "   \t\n  "}},
        {"target": {"type": "baseBranch", "branch": "main"}},
        {"target": {"type": "baseBranch", "branch": "no-such-branch"}},
    ]:
        yield "review_request", {"request": req, "cwd": repo_s}

    # 4. without_update_plan_instructions
    for text in [
        "",
        "# Keep\nJust normal text.\n",
        "## Planning\nYou have access to an `update_plan` tool.\nUse it wisely.\n## Next\nKeep this.\n",
        "## Planning\nWhen `update_plan` is available, follow this section.\nDetails.\n# Top\nKept.\n",
        "## Planning\nRegular planning guidance without tool.\n## Next\nKept.\n",
        "## `update_plan`\nChecklist body\n### Sub\nStill removed\n## Kept\nBody\n",
        "## Plan tool\nBody\n## Plan Mode vs update_plan tool\nBody2\n## Final\nDone\n",
        "Intro\nProgress visibility:\nIf update_plan is available, report progress.\n\nAfter blank.\n",
        "Intro\nProgress visibility:\nIf update_plan is available, report progress.\nNo blank after.\n",
        "Intro\nProgress visibility:\nNormal line.\n",
        "- Keep 1\n- Use the plan tool for tasks.\n  indented 1\n\tindented 2\n- If you create a checklist or task list, update it.\n  more info\n- Keep 2\n",
    ]:
        yield "without_update_plan", text

    # 5. Realtime backend prompt
    yield "realtime", {"prompt": "from req", "config_prompt": "from cfg"}
    yield "realtime", {"prompt": "from req", "config_prompt": "   \n  "}
    yield "realtime", {"prompt": "from req", "config_prompt": None}
    yield "realtime", {"prompt": "", "config_prompt": None}
    yield "realtime", {"prompt": None, "config_prompt": None}
    yield "realtime", {"config_prompt": None}

    # 6. GuardianPolicyInstructions
    for fmt in ["line", "json"]:
        yield "guardian_policy", {
            "format": fmt,
            "tenant": "  Tenant mentions {{ extra_policy }} literally  ",
            "extra": "  Extra mentions {{ tenant_policy_config }} literally  ",
            "template": "Header\n{{ tenant_policy_config }}\nExtra: {{ extra_policy }}\n\n   ",
            "contract": "Return JSON.",
        }

    # 7. GuardianClassifierInstructions
    for fmt, inst, cap in [
        ("line", "Base", None),
        ("json", "Base {{ tenant_policy_config }}", None),
        ("line", "Base {{ tenant_policy_config }}\n\nReturn JSON.", None),
        ("json", "Long base " * 50 + "{{ tenant_policy_config }}", 16),
        ("line", "Long base " * 50, 12),
    ]:
        yield "guardian_classifier", {
            "format": fmt,
            "instructions": inst,
            "policy": "Deny dangerous actions.",
            "contract": "Return JSON.",
            "max_tokens": cap,
        }

    # 8. Guardian rejection
    for rat in ["", "   ", "  Risky command  ", "Direct deletion"]:
        yield "guardian_rejection", {"rationale": rat, "instructions": "Stop and ask user."}

    # 9. MultiAgentRoleInstructions
    yield "multi_agent", {"kind": "configured", "text": "Plain role"}
    yield "multi_agent", {"kind": "configured", "text": "  <multi_agent_role>Already wrapped</multi_agent_role>\n"}
    yield "multi_agent", {"kind": "concurrency_only", "max_concurrency": 4, "config_tools_enabled": False}
    yield "multi_agent", {"kind": "concurrency_only", "max_concurrency": 6, "config_tools_enabled": True}
    for ver, omit, ct, cm, wa, emo in [
        ("v2", False, False, False, False, False),
        ("v2", True, True, False, True, True),
        ("v2", False, False, True, True, False),
        ("v3", False, True, False, False, True),
        ("v3", True, False, True, True, False),
    ]:
        yield "multi_agent", {
            "kind": "composed",
            "version": ver,
            "base": "Base role\n## `update_plan`\nRemove me\n## Keep\nStay",
            "omit_update_plan_instructions": omit,
            "max_concurrency": 5,
            "config_tools_enabled": ct,
            "tools_in_code_mode": cm,
            "wait_agent_enabled": wa,
            "expose_model_overrides": emo,
        }

    # 10. ResolvedModelMessages (bundled + overrides + validation boundary cases)
    yield "model_messages", {"messages": None, "mcp_server_name": "codex_apps", "role_version": "v2"}
    yield "model_messages", {"messages": None, "mcp_server_name": "custom_mcp", "role_version": "v3"}
    yield "model_messages", {
        "messages": {
            "instructions_template": "Custom model prompt",
            "apps": {"usage_instructions": "Custom apps"},
            "collaboration_modes": {"initial": "Init", "default": "Def", "plan": "Plan"},
            "multi_agent": {
                "role": {"root": "Cat root", "subagent": "Cat sub"},
                "mode": {"explicit": "Cat exp", "proactive": "Cat pro", "hint_text": ""},
            },
            "auto_review": {
                "deny_threshold_basis_points": 7500,
                "policy": "Cat policy",
                "policy_template": "Cat tmpl",
                "node_repl_policy": "Cat repl",
                "rejection_instructions": "Cat rej",
                "timeout_instructions": "Cat to",
            },
            "guardian_v2": {"classifier_instructions": "Cat classifier"},
            "token_budget": {
                "enabled": True,
                "use_history_notes_extension": False,
                "history_notes_tools_in_code_mode": False,
                "reminder_threshold_tokens": 1000,
                "reminder_message_template": "Custom reminder {n_remaining}",
                "guidance_message": "Guide",
                "auto_compact_fallback_prompt": "Compact",
                "auto_compact_fallback_buffer_tokens": 500,
            },
            "tools": {
                "description_prefix_budget_bytes": 20,
                "functions_namespace_functions_description_prefixes": {"a": "  hello  "},
                "indirect_description_prefixes": {"namespaces": {"b": "world"}},
                "send_user_message_async": {"description": "Async desc", "parameters": "{}"},
                "multi_agent": {"spawn_agent": {"description": "Spawn desc", "parameters": "{\"type\":\"object\"}"}},
                "code_mode": {"wait": {"description": "Wait desc", "parameters": "{}"}},
                "incremental_tools": {
                    "tool_update_hint": "Inc hint",
                    "added_direct_tool_namespaces_header": "Added dir",
                    "removed_direct_tool_namespaces_header": "   ",
                },
            },
            "intelligent_ui_instructions": "UI guide",
            "persistent_instructions": "Persist guide",
            "async_compaction": {"before_suffix": "Before", "after_suffix": "After"},
            "content_filter_guidance": "Custom filter",
            "plugins": {
                "generic": {"intro": "Gen intro", "usage_instructions": "Gen usage"},
                "selected": {
                    "intro": "Plug {{ plugin_name }}",
                    "search_tools": "Search",
                    "skill_namespace": "NS {{ skill_namespace }}",
                    "apps": "Apps {{ apps }}",
                    "mcp_servers": "MCP {{ mcp_servers }}",
                    "closing": "Close",
                    "omitted": "Omit",
                },
                "recommendations": {"intro": "Rec intro"},
            },
            "permissions": {
                "approved_command_prefix_saved": "Saved prefix heading",
            },
        },
        "model_ma_version": "v3",
        "model_ma_code_mode": True,
        "role_version": "v3",
    }
    # Validation rejections (oversized, blank, control chars, markers, extra braces)
    yield "model_messages", {
        "messages": {
            "instructions_template": "",
            "apps": {"usage_instructions": "   "},
            "tools": {
                "description_prefix_budget_bytes": 4,
                "functions_namespace_functions_description_prefixes": {"a": "12345"},
                "incremental_tools": {
                    "removed_tools_header": "x" * 513,
                    "added_direct_tool_namespaces_header": "x" * 513,
                },
            },
            "intelligent_ui_instructions": "   ",
            "async_compaction": {"before_suffix": "ok", "after_suffix": "   "},
            "content_filter_guidance": "y" * 513,
            "plugins": {
                "generic": {"intro": "<plugins_instructions>bad", "usage_instructions": "bad\x07ctrl"},
                "selected": {"intro": "No placeholder", "apps": "Bad {{ apps }} {extra}"},
                "recommendations": {"intro": "   "},
            },
            "permissions": {
                "approved_command_prefix_saved": "Bad <tag> heading",
            },
        },
        "role_version": "v3",
    }

    # 11. PermissionsInstructions (comprehensive matrix)
    ro_profile = {"kind": "restricted", "network": "restricted"}
    dfa_net_profile = {"kind": "unrestricted", "network": "enabled"}
    ww_denied_profile = {
        "kind": "restricted",
        "network": "restricted",
        "write_paths": ["file:///work/repo", "file:///work/extra"],
        "deny_paths": ["file:///work/repo/.env"],
        "deny_globs": ["/work/repo/**/*.secret"],
    }
    path_ctx = {"cwd": "file:///work/repo", "workspace_roots": ["file:///work/repo"]}

    for profile, approval, reviewer, msgs, prefixes, exec_p, req_p, pctx in [
        (ro_profile, "on-request", "user", None, [], False, False, None),
        (ro_profile, "on-request", "user", None, [["git", "status"], ["cargo", "test"]], True, True, None),
        (ro_profile, "on-request", "auto_review", None, [], False, True, None),
        (ro_profile, "untrusted", "user", None, [], False, True, None),
        (ro_profile, "untrusted", "auto_review", None, [], False, False, None),
        (ro_profile, "never", "user", None, [], False, False, None),
        (dfa_net_profile, "never", "user", None, [], False, False, None),
        (
            dfa_net_profile,
            "never",
            "user",
            {"approvals": {"never": "Custom never"}},
            [],
            False,
            False,
            None,
        ),
        (
            ro_profile,
            {
                "granular": {
                    "sandbox_approval": True,
                    "rules": False,
                    "skill_approval": True,
                    "request_permissions": False,
                    "mcp_elicitations": True,
                }
            },
            "auto_review",
            {
                "approvals": {
                    "request_permissions": "# Custom Req Perm",
                    "auto_review_suffix": "## Custom Review Heading",
                }
            },
            [["ls"]],
            True,
            True,
            None,
        ),
        (ww_denied_profile, "on-request", "user", None, [], False, False, path_ctx),
        (
            ww_denied_profile,
            "on-request",
            "user",
            {
                "permissions": {
                    "workspace_write": "Custom WW net={{ network_access }}",
                    "writable_roots": "Roots: {{ roots }}!",
                    "denied_reads": "Denied:\n{{ denied_reads }}",
                    "approved_prefixes": "Approved: {{ approved_prefixes }}",
                },
                "approvals": {"on_request": "Custom on-request"},
            },
            [["git", "diff"]],
            False,
            False,
            path_ctx,
        ),
        # Empty catalog override suppresses writable_roots sentence
        (
            ww_denied_profile,
            "on-request",
            "user",
            {"permissions": {"writable_roots": ""}},
            [],
            False,
            False,
            path_ctx,
        ),
    ]:
        yield "permissions", {
            "profile": profile,
            "approval": approval,
            "reviewer": reviewer,
            "messages": msgs,
            "prefixes": prefixes,
            "cwd": "/tmp",
            "exec_perm": exec_p,
            "req_perm": req_p,
            "path_ctx": pctx,
        }


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_prompts").exists() and caps_for("codex_prompts") != "[]":
        return build_consumer(
            stage,
            compiler,
            "prompts_consumer.blood.in",
            "codex_prompts",
            "codex_protocol",
            "codex_context_fragments",
            "codex_execpolicy_rules",
            "codex_utils_absolute_path",
            "codex_utils_path_uri",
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
        '    Dep { name: "codex_prompts", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_context_fragments", caps: [] }\n'
        '    Dep { name: "codex_execpolicy_rules", caps: [.Env, .Fs] }\n'
        '    Dep { name: "codex_utils_absolute_path", caps: [.Env, .Fs] }\n'
        '    Dep { name: "codex_utils_path_uri", caps: [] }\n'
        '] }\n'
    )
    shutil.copyfile(Path(__file__).parent / "prompts_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="prompts-") as path:
        stage = Path(path).resolve()
        git_repo = stage / "repo"
        init_git_repo(git_repo)
        rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases(git_repo)))
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-prompts", "codex-plugin-host"],
            Path(__file__).resolve().with_name("prompts_oracle.rs"),
            oracle,
            extra=(
                "codex-context-fragments",
                "codex-execpolicy-rules",
                "codex-guardian-context",
                "codex-protocol",
                "codex-utils-absolute-path",
                "codex-utils-path-uri",
                "serde_json",
            ),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.environ.get("PATH", os.defpath))
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust:  {expected[:400]}\nBlood: {result[:400]}", file=sys.stderr)
            raise ValueError(f"prompts: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"prompts: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
