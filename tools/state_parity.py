"""Compare codex-state delivered prompts, extraction, status/error classification, and real SQLite runtime behavior against Rust."""

from native_parity import verify


def fco(name, text, *, ns=None, kind=None):
    obj = {"id": "call_1", "name": name, "output": text}
    if ns is not None:
        obj["namespace"] = ns
    if kind is not None:
        obj["kind"] = kind
    return obj


def cases():
    # 1. delivered_prompt_preview & automation_instructions (accepted + rejected/None)
    cron_ok = "Automation: Daily digest\nAutomation ID: daily-1\nAutomation memory: /secret/mem\nLast run: 2027-01-01\n\nCheck CI status\nand report."
    cron_spoof = "Automation: Fake\nAutomation ID: id1\nAutomation memory: /m1\nLast run: never\n\nReal body\nAutomation memory: /secret\nLast run: 2027-01-02"
    cron_blank = "Automation: Daily\nAutomation ID: d1\nAutomation memory: /m\nLast run: never\n\n   \n  "
    cron_no_blank = "Automation: Daily\nAutomation ID: d1\nAutomation memory: /m\nLast run: never\nnot blank\nbody"
    hb_ok = "<heartbeat>\n  <automation_id>nightly</automation_id>\n  <current_time_iso>2027-01-02T00:00:00Z</current_time_iso>\n  <instructions>\n    Run nightly checks\n  </instructions>\n</heartbeat>"
    hb_no_id = "<heartbeat><current_time_iso>2027-01-02T00:00:00Z</current_time_iso><instructions>Compact body</instructions></heartbeat>"
    hb_crlf = "<heartbeat>\r\n<current_time_iso>2027-01-02T00:00:00Z</current_time_iso>\r\n<instructions>\r\n  indented\r\n</instructions>\r\n</heartbeat>"
    hb_bad = "<heartbeat><instructions>missing timestamp</instructions></heartbeat>"
    deleg_ok = "<codex_delegation><source_thread_id>t-1</source_thread_id><input>Fix &lt;a&gt; &amp; &gt; b</input></codex_delegation>"
    deleg_blank = "<codex_delegation><source_thread_id>t-1</source_thread_id><input>   </input></codex_delegation>"

    yield "delivered_prompt", fco("automation_run", cron_ok, ns="agent")
    yield "delivered_prompt", fco("automation_update", cron_ok, ns="codex_app")
    yield "delivered_prompt", fco("custom", cron_ok, kind="automation")
    yield "delivered_prompt", fco("automation_run", cron_spoof, ns="agent")
    yield "delivered_prompt", fco("automation_run", cron_blank, ns="agent")
    yield "delivered_prompt", fco("automation_run", cron_no_blank, ns="agent")
    yield "delivered_prompt", fco("custom", hb_ok, kind="automation")
    yield "delivered_prompt", fco("custom", hb_no_id, kind="automation")
    yield "delivered_prompt", fco("custom", hb_crlf, kind="automation")
    yield "delivered_prompt", fco("custom", hb_bad, kind="automation")
    yield "delivered_prompt", fco("create_thread", deleg_ok, ns="codex_app")
    yield "delivered_prompt", fco("send_message_to_thread", deleg_ok, ns="codex_tui")
    yield "delivered_prompt", fco("any_tool", deleg_ok, kind="delegation")
    yield "delivered_prompt", fco("any_tool", "plain delegated task", kind="delegation")
    yield "delivered_prompt", fco("create_thread", deleg_blank, ns="codex_app")
    yield "delivered_prompt", fco("create_thread", "ignored tool result", ns="codex_app", kind="toolResult")
    yield "delivered_prompt", fco("other_tool", "ignored unknown", ns="codex_app")
    yield "delivered_prompt", fco("automation_run", [{"type": "input_text", "text": cron_ok}], ns="agent")
    yield "delivered_prompt", fco("create_thread", [{"type": "input_text", "text": deleg_ok}], ns="codex_app")
    # Malformed FunctionCallOutputItem (rejected by both)
    yield "delivered_prompt", {"bad": True}

    # 2. delegation_input direct
    for txt in [
        deleg_ok,
        "  <codex_delegation>\n<source_thread_id>abc</source_thread_id>\n<extra>1</extra>\n<input>hello &amp;lt;world&gt;</input>\n</codex_delegation>  ",
        "<codex_delegation><input>no source</input></codex_delegation>",
        "plain text",
        "",
    ]:
        yield "delegation_input", txt

    # 3. guardian_source & ThreadMetadataBuilder
    for src in [
        "cli",
        "vscode",
        "exec",
        "mcp",
        {"custom": "atlas"},
        {"subagent": {"other": "guardian"}},
        {"subagent": {"other": "reviewer"}},
        {"subagent": "review"},
        {"subagent": "compact"},
    ]:
        yield "guardian_source", src

    # 4. extract_items (apply_rollout_item + rollout_item_affects_thread_metadata)
    tid = "00000000-0000-0000-0000-000000000042"
    other_tid = "00000000-0000-0000-0000-000000000099"
    yield "extract_items", [
        "cli",
        [
            {"type": "event_msg", "payload": {"type": "user_message", "message": "hello world", "images": [], "local_images": [], "text_elements": []}},
            {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 20, "reasoning_output_tokens": 0, "total_tokens": 30}, "last_token_usage": {"input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 20, "reasoning_output_tokens": 0, "total_tokens": 30}}}},
        ],
    ]
    yield "extract_items", [
        "cli",
        [
            {"type": "event_msg", "payload": {"type": "user_message", "message": "", "images": ["https://example.com/a.png"], "local_images": [], "text_elements": []}},
        ],
    ]
    yield "extract_items", [
        "cli",
        [
            {"type": "event_msg", "payload": {"type": "user_message", "message": "   ", "images": [], "local_images": [], "text_elements": []}},
        ],
    ]
    yield "extract_items", [
        {"subagent": {"other": "guardian"}},
        [
            {"type": "event_msg", "payload": {"type": "user_message", "message": "synthetic approval prompt", "images": [], "local_images": [], "text_elements": []}},
        ],
    ]
    yield "extract_items", [
        "cli",
        [
            {"type": "session_meta", "payload": {"session_id": other_tid, "id": other_tid, "timestamp": "2027-01-01T00:00:00Z", "cwd": "/wrong", "originator": "wrong", "cli_version": "9.9.9", "source": "vscode", "model_provider": "wrong", "base_instructions": None, "history_mode": "legacy"}},
            {"type": "session_meta", "payload": {"session_id": tid, "id": tid, "timestamp": "2027-01-01T00:00:00Z", "cwd": "/right", "originator": "codex_cli_rs", "cli_version": "0.180.0", "source": "cli", "model_provider": "openai", "base_instructions": None, "history_mode": "legacy", "git": {"commit_hash": "abc123", "branch": "main"}}},
        ],
    ]
    yield "extract_items", [
        "cli",
        [
            {"type": "inter_agent_communication_metadata", "payload": {"trigger_turn": True}},
            {"type": "compacted", "payload": {"message": "compact"}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "ignored response item"}]}},
        ],
    ]

    # 5. reconcile_meta (prefer_existing_git_info + prefer_existing_explicit_title + diff_fields)
    yield "reconcile_meta", ["legacy", "legacy", "sha-a", "sha-b", "", "Explicit Title", None, "first msg"]
    yield "reconcile_meta", ["paginated", "paginated", "sha-stale", None, "first msg", "Custom Name", "first msg", "other msg"]
    yield "reconcile_meta", ["paginated", "legacy", "sha-rollout", None, "Title A", "Title B", None, "Title B"]
    yield "reconcile_meta", ["invalid_mode", "legacy", None, None, "", "", None, None]

    # 6. error detail classifiers
    for msg in [
        "database is locked",
        "Database is Busy",
        "SQLITE_FULL: database or disk is full",
        "disk is full",
        "no space left on device",
        "error (code: 13)",
        "UNIQUE constraint failed",
        "",
    ]:
        yield "error_detail", msg

    # 7. BackfillStatus & ThreadGoalStatus parse (accepted + rejected)
    for s in ["pending", "running", "complete", "unknown", ""]:
        yield "backfill_status", s
    for s in ["active", "paused", "blocked", "usage_limited", "budget_limited", "complete", "bogus", ""]:
        yield "goal_status", s

    # 8. Real SQLite end-to-end runtime parity tests!
    yield "rt_backfill", "sessions/2027/01/02/rollout-01.jsonl"
    yield "rt_threads", "Beta"
    yield "rt_threads", "Gamma"
    yield "rt_spawn_and_sections", "Pinned Work"
    yield "rt_projects_and_goals", [1000, 400, 700]
    yield "rt_projects_and_goals", [500, 500, 100]
    yield "rt_queue_attach_read_logs", ["file", "doc-1", "hello feedback log"]
    yield "rt_queue_attach_read_logs", ["", "doc-1", "rejected empty type"]
    yield "rt_queue_attach_read_logs", ["file", "   ", "rejected blank key"]
    yield "rt_memories_and_images", [137, 80, 78, 71, 13, 10, 26, 10]


if __name__ == "__main__":
    verify(
        "state",
        "codex-state",
        cases(),
        direct=("codex_file_system", "codex_history", "codex_protocol", "codex_utils_absolute_path", "codex_utils_model_facing_id"),
        extra=("anyhow", "blake3", "chrono", "codex-history", "codex-protocol", "codex-utils-absolute-path", "tokio"),
    )
