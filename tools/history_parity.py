"""Compare codex-history wire formats, retained context, reconciliation, heartbeats and ordinals against Rust."""

from native_parity import verify


def cases():
    hb1 = "<heartbeat>\n  <automation_id>nightly_check-1</automation_id>\n  <current_time_iso>2027-01-02T00:00:00Z</current_time_iso>\n  <instructions>\nCheck builds\n  </instructions>\n</heartbeat>\n"
    hb2 = "<heartbeat>\n  <automation_id>nightly_check-1</automation_id>\n  <current_time_iso>2027-01-02T01:00:00Z</current_time_iso>\n  <instructions>\nCheck builds\n  </instructions>\n</heartbeat>"
    hb_bad_id = "<heartbeat>\n  <automation_id>bad id!</automation_id>\n  <current_time_iso>2027-01-02T00:00:00Z</current_time_iso>\n  <instructions>\nCheck\n  </instructions>\n</heartbeat>"
    hb_big = "<heartbeat>\n  <automation_id>big</automation_id>\n  <current_time_iso>2027-01-02T00:00:00Z</current_time_iso>\n  <instructions>\n" + ("x" * 3600) + "\n  </instructions>\n</heartbeat>"
    for text in [hb1, hb2, hb_bad_id, hb_big, "plain user prompt"]:
        yield "heartbeat_parse", text

    for trig in [None, "automation_heartbeat_scheduled", "manual", ""]:
        yield "trigger_origin", trig

    yield "sender_bound", {"receiver_turn_id": "t1", "receiver_message_id": "m1", "text": "hello"}
    yield "sender_bound", {"receiver_turn_id": "é" * 80, "receiver_message_id": "a" * 200, "text": "keep"}

    yield "metadata", {}
    yield "metadata", {
        "client_authored": True,
        "history_sequence": 5,
        "sampled_through_sequence": 4,
        "file_audio_transcripts": {"f2": "two", "f1": "one"},
        "inline_audio_transcripts": ["hi", None],
        "omitted_tool_audio_transcripts": ["z", "a"],
        "guardian_sources": [{
            "id": {"message_id": "m1", "turn_id": "t1", "role": "user"},
            "revision": "rev1",
            "complete": True,
        }],
        "guardian_sender_source": {
            "id": {"message_id": "s1", "turn_id": "t0", "role": "sender"},
            "revision": "rev0",
            "complete": True,
        },
        "guardian_review_ids": ["r1"],
        "guardian_source_order_guidance": True,
        "guardian_retained_omissions": {"user_instructions": True, "assistant_context": False},
        "retained_source": {
            "id": {"message_id": "m2", "turn_id": "t2", "role": "assistant"},
            "revision": "rev2",
            "complete": True,
        },
        "retain_across_windows": True,
        "fallback_token_limit_override": 2048,
        "delivered_assistant_message": "done",
        "user_input_order": 9,
    }
    yield "metadata", {"delivered_assistant_message_incomplete": True}
    yield "metadata", {"delivered_assistant_message": ""}

    for retention in ["unspecified", "default", "always", "alwaysInThread", "alwaysInChildren"]:
        yield "injected", {
            "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]},
            "retention": retention,
        }
        yield "injected", {
            "item": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "dev"}]},
            "retention": retention,
        }

    yield "compaction_checkpoint", [
        {"type": "compaction", "id": "cmp_1", "encrypted_content": "abc"},
        "hash-a",
        "hash-a",
    ]
    yield "compaction_checkpoint", [
        {"type": "compaction", "id": "cmp_1", "encrypted_content": ""},
        "hash-a",
        "hash-b",
    ]
    yield "compaction_checkpoint", [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]},
        "hash-a",
        "hash-a",
    ]

    yield "retained_event", {
        "type": "accepted_file_audio",
        "evidence": {"turn_id": "t1", "model": "m", "provider": "p", "file_ids": ["b", "a"]},
    }
    yield "retained_event", {
        "type": "verified_answer",
        "turn_id": "t1",
        "call_id": "c1",
        "questions": [{"question": "ok?", "answer": "yes"}],
        "acceptance_order": 3,
    }
    yield "retained_event", {
        "type": "delivered_assistant_message",
        "turn_id": "t1",
        "message_id": "m1",
        "text": "delivered",
        "complete": True,
        "acceptance_order": 4,
    }

    rc_full = {
        "verified_answers": [{
            "order": 2,
            "turn_id": "t2",
            "call_id": "c2",
            "questions": [{"question": "deploy?", "answer": "yes"}],
        }],
        "incomplete": False,
        "user_messages": [
            {"inherited": True, "order": 0, "turn_id": "t0", "message_id": "m0", "text": "parent rule", "complete": True},
            {"order": 1, "turn_id": "t1", "message_id": "m1", "text": hb1, "complete": True, "origin": "heartbeat"},
            {"order": 3, "turn_id": "t3", "message_id": "m3", "text": hb2, "complete": True, "origin": "heartbeat"},
        ],
        "user_messages_incomplete": False,
        "assistant_messages": [
            {"order": 4, "turn_id": "t4", "message_id": "a1", "text": "status update", "complete": True},
        ],
        "assistant_messages_incomplete": False,
        "next_order": 5,
    }
    yield "retained_context", rc_full
    yield "retained_context", {"verified_answers": [], "incomplete": False}

    yield "reconcile", [
        {**rc_full, "user_messages_incomplete": True},
        [
            [1, {"turn_id": "t1", "message_id": "m1", "text": hb1, "complete": True, "origin": "heartbeat"}],
            [5, {"turn_id": "t5", "message_id": "m5", "text": "recovered steer", "complete": True}],
            [None, {"turn_id": "t6", "message_id": "m6", "text": "unsequenced", "complete": True}],
        ],
    ]
    yield "reconcile", [None, [[0, {"turn_id": "t0", "message_id": None, "text": "first", "complete": True}]]]

    yield "compacted_item", {
        "message": "summary",
        "replacement_history": [
            {"type": "message", "role": "user", "id": "msg_1", "content": [{"type": "input_text", "text": "hi"}]},
        ],
        "replacement_history_metadata": [{"client_authored": True, "history_sequence": 1}],
        "window_id": 7,
    }
    yield "compacted_item", {
        "message": "bad mismatch",
        "replacement_history": [],
        "replacement_history_metadata": [{"client_authored": False}],
    }
    yield "compacted_item", {
        "message": "missing history",
        "replacement_history_metadata": [],
    }

    alloc = {"salt": "item", "ordinal": 4, "value": 12345}
    yield "rollout_item", {
        "type": "response_item",
        "payload": {
            "type": "message",
            "id": "msg_item12345",
            "role": "user",
            "content": [{"type": "input_text", "text": "hello"}],
            "id_allocation": {"prefix": "msg", **alloc},
            "internal_chat_message_metadata_passthrough": {"turn_id": "t1"},
        },
        "metadata": {
            "realtime_handoff": {
                "event_id": "ev1",
                "realtime_session_id": "rs1",
                "observed_at_ms": 123456,
                "handoff_id": "h1",
                "mode": "voice",
                "source_event_ids": ["s1"],
            },
        },
    }
    yield "rollout_item", {
        "type": "response_item",
        "payload": {
            "type": "message",
            "id": "a_1",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "confirmed body"}],
            "internal_chat_message_metadata_passthrough": {"turn_id": "t2"},
        },
        "metadata": {
            "delivered_assistant_message": "codex:code-mode-delivery:v1:complete",
            "user_input_order": 7,
        },
    }
    yield "rollout_item", {
        "type": "inter_agent_communication_metadata",
        "payload": {"trigger_turn": True},
    }
    yield "rollout_line", {
        "timestamp": "2027-01-02T03:04:05Z",
        "ordinal": 12,
        "type": "inter_agent_communication_metadata",
        "payload": {"trigger_turn": True},
    }
    yield "rollout_line", {
        "timestamp": "2027-01-02T03:04:06Z",
        "type": "response_item",
        "payload": {
            "type": "message",
            "id": "msg_item12345",
            "role": "user",
            "content": [{"type": "input_text", "text": "line body"}],
            "id_allocation": {"prefix": "msg", **alloc},
            "internal_chat_message_metadata_passthrough": {"turn_id": "t1"},
        },
    }
    yield "rollout_line", {
        "timestamp": "2027-01-02T03:04:07Z",
        "ordinal": 0,
        "type": "compacted",
        "payload": {
            "message": "compact line",
            "window_id": {"salt": "window", "ordinal": 2, "value": 999},
        },
    }
    yield "rollout_line", {
        "timestamp": "2027-01-02T03:04:08Z",
        "ordinal": 99,
        "type": "retained_context",
        "payload": {
            "type": "delivered_assistant_message",
            "turn_id": "t1",
            "message_id": "m1",
            "text": "delivered line",
            "complete": True,
            "acceptance_order": 4,
        },
    }
    yield "rollout_line", {
        "timestamp": "2027-01-02T03:04:09Z",
        "type": "response_item",
        "payload": {
            "type": "message",
            "id": "a_1",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "confirmed body"}],
            "internal_chat_message_metadata_passthrough": {"turn_id": "t2"},
        },
        "metadata": {
            "delivered_assistant_message": "codex:code-mode-delivery:v1:complete",
            "user_input_order": 7,
        },
    }
    # Malformed RolloutLine cases (must be rejected by both Rust and Blood)
    yield "rollout_line", {
        "type": "inter_agent_communication_metadata",
        "payload": {"trigger_turn": True},
    }
    yield "rollout_line", {
        "timestamp": "2027-01-02T03:04:10Z",
        "ordinal": -1,
        "type": "inter_agent_communication_metadata",
        "payload": {"trigger_turn": True},
    }
    yield "rollout_line", {
        "timestamp": "2027-01-02T03:04:11Z",
        "type": "unknown_rollout_variant",
        "payload": {},
    }
    yield "rollout_line", {
        "timestamp": 12345,
        "type": "inter_agent_communication_metadata",
        "payload": {"trigger_turn": True},
    }
    yield "rollout_line", ["not", "an", "object"]
    yield "ordinals", [
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "id": "msg_item12345",
                "role": "user",
                "content": [{"type": "input_text", "text": "hello"}],
                "id_allocation": {"prefix": "msg", "salt": "item", "ordinal": 4, "value": 12345},
            },
        },
        {
            "type": "compacted",
            "payload": {
                "message": "compact",
                "window_id": {"salt": "window", "ordinal": 2, "value": 999},
                "resume_metadata": {
                    "multi_agent_version": None,
                    "last_started_turn_id": None,
                    "previous_turn_settings": None,
                },
            },
        },
    ]


if __name__ == "__main__":
    verify(
        "history",
        "codex-history",
        cases(),
        direct=("codex_protocol", "codex_thread_context_ids", "codex_utils_absolute_path", "codex_utils_model_facing_id"),
        extra=("codex-protocol",),
    )
