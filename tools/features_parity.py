"""Test every feature key, legacy alias and layered toggles, including invalid limits."""

import itertools
import random
import re
from pathlib import Path

from native_parity import verify


def configs():
    yield {}
    for key in (
        "tool_registry code_mode code_mode_host non_prefixed_mcp_tool_names guardianv2 guardianv3 "
        "multi_agent_v2 token_budget async_compaction context_management rollout_budget "
        "current_time_reminder send_message_to_user_async sleep_tool runtime_agent_instances "
        "apps_mcp_path_override network_proxy daemon_updates undocumented"
    ).split():
        for value in [None, True, False, {}, {"enabled": True}, {"enabled": False}, {"typo": False}, 3]:
            yield {key: value}
    for a, b in itertools.product([0, 1, 99, 100, 101, 255], repeat=2):
        yield {"guardianv3": {"shadow_variant_split": {"dedicated_turn": a, "persistent": b}}}
    for limit in [0, 1, 100, 2**32 - 1, 2**32]:
        for mode in ["tokens", "messages", "size"]:
            yield {"guardianv3": {"housekeeper": {"batch_limit": {"mode": mode, "limit": limit}}}}
    for mode in ["model_driven", "always_on", "system", "external", "dual_header", "assertion_only", "other"]:
        yield {"sleep_tool": {"mode": mode}}
        yield {"runtime_agent_instances": {"mode": mode}}
        yield {"current_time_reminder": {"clock_source": mode}}
    for n in [-1, 0, 1, 99, 100, 2000, 100000, 100001]:
        for field in ["max_action_tokens", "max_classifier_instruction_tokens",
                      "max_parent_compaction_tokens", "async_classifier_conversation_token_limit"]:
            yield {"guardianv2": {field: n}}
        for field in ["max_message_entry_tokens", "max_message_transcript_tokens", "max_tool_entry_tokens",
                      "max_tool_transcript_tokens", "max_recent_non_user_entries"]:
            yield {"guardianv2": {"transcript": {field: n}}}
        yield {"code_mode": {"tool_input_schema_max_bytes": n}}
    for threshold in [-0.01, 0, 0.5, 1, 1.01, "bad"]:
        yield {"guardianv2": {"review_threshold": threshold}}
    for entry, total in itertools.product([100, 2000, 100000], repeat=2):
        yield {"guardianv2": {"transcript": {"max_tool_entry_tokens": entry, "max_tool_transcript_tokens": total}}}
    yield {"guardianv2": {"thread_context": True}, "guardianv3": {"shadow_enabled": True}}
    yield {"network_proxy": {"domains": {"example.org": "allow", "*.invalid": "deny"}, "mode": "limited"}}
    yield {"network_proxy": {"credentials": {"example": {"header": "X-Test", "patterns": ["*.invalid"]}}}}
    yield {"send_message_to_user_async": {"subagents": True, "root_agent": False, "direct_only": False}}


def cases():
    text = Path("crates/codex_features/catalog.blood").read_text()
    keys = re.findall(r'FeatureSpec \{ id:\.\w+, key:"([^"]+)"', text)
    if len(keys) != 266:
        raise ValueError("feature catalog size changed")
    keys.extend("connectors enable_experimental_windows_sandbox experimental_use_unified_exec_tool "
                "request_permissions web_search imagegenext collab memory_tool telepathy codex_hooks "
                "tool_registry unknown".split())
    yield "catalog", None
    for key in keys:
        yield "lookup", key
        for enabled in [True, False]:
            yield "map", {key: enabled}
        yield "warning", [{key: True}, False, {key: True}]
    for config in configs():
        yield "config", config
    rng = random.Random(711)
    for _ in range(250):
        yield "map", {k: rng.choice([True, False]) for k in rng.sample(keys, 30)}
    layers = [
        None, {}, {"imagegenext": True, "image_generation": False},
        {"codex_hooks": False, "unified_exec": True, "connectors": True},
        {"code_mode_only": True, "code_mode": {"enabled": False}},
        {"guardianv3": {"shadow_enabled": True}}, {"guardianv2": {"thread_context": False}},
        {"send_message_to_user_async": {"subagents": True, "direct_only": False, "root_agent": False}},
        {"send_message_to_user_async": {"direct_only": True}},
        {"web_search": True, "web_search_request": False},
    ]
    for a, b, web in itertools.product(layers, layers, [None, False, True]):
        yield "sources", [a, b, False, True, web]
    for suppress, enabled in itertools.product([False, True], repeat=2):
        yield "warning", [{"code_mode_only": {"enabled": enabled}, "cli_resume_account_check": True,
                           "send_message_to_user_async": {"root_agent": True}}, suppress, {
                               "code_mode_only": True, "cli_resume_account_check": True,
                               "send_message_to_user_async": True,
                           }]


if __name__ == "__main__":
    verify("features", "codex-features", cases(), extra=("toml",))
