# Cargo workspace port status

**102 of 182** packages passed the standalone translation and link audit. **80** still need work. A passing translation does not prove runtime equivalence.

Source: [Codex Infinity d4f8414efa](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) · [rust2blood ef48991f46](https://github.com/lee101/rust2blood/tree/ef48991f46c2abea838849bf755c9dcd7fc036dd)

Rebuild this snapshot with `make port-status`. The audit uses the OpenSSL adapter. It checks Cargo membership, portable sources, linking and a TLS runtime probe.

## Native components outside the translated set

These packages expose selected behavior in Blood. They are still listed as pending below.


Run [`make protocol-retry-parity`](tools/protocol_retry_parity.py) separately to compare HTTP error classification, retry advice and WebSocket fallback with Rust. Use [`make protocol-error-parity`](tools/protocol_error_parity.py) for provider message extraction and display. Neither implements request replay or a complete client.

## Most frequent unresolved workspace dependencies

Counts show how many package reports name each dependency, not how many will pass once it is ported.

- `codex-login`: 32
- `codex-config`: 31
- `codex-otel`: 27
- `codex-model-provider`: 23
- `codex-core`: 21
- `codex-exec-server`: 21
- `codex-extension-api`: 18
- `codex-app-server-protocol`: 17
- `codex-tools`: 14
- `codex-analytics`: 12

## Passing translations

- [`codex-agent-graph-store`](crates/codex_agent_graph_store/)
- [`codex-agent-identity`](crates/codex_agent_identity/)
- [`codex-agent-message-board-host`](crates/codex_agent_message_board_host/)
- [`codex-ansi-escape`](crates/codex_ansi_escape/)
- [`codex-api`](crates/codex_api/)
- [`codex-app-server-protocol-noop-macros`](crates/codex_app_server_protocol_noop_macros/)
- [`codex-async-utils`](crates/codex_async_utils/)
- [`codex-attachment-store`](crates/codex_attachment_store/)
- [`codex-aws-auth`](crates/codex_aws_auth/)
- [`codex-backend-openapi-models`](crates/codex_backend_openapi_models/)
- [`codex-build-info`](crates/codex_build_info/)
- [`codex-bwrap`](bindings/codex_bwrap/)
- [`codex-client`](crates/codex_client/)
- [`codex-code-mode-protocol`](crates/codex_code_mode_protocol/)
- [`codex-collaboration-mode-templates`](crates/codex_collaboration_mode_templates/)
- [`codex-connectors-extension`](crates/codex_connectors_extension/)
- [`codex-context-fragments`](crates/codex_context_fragments/)
- [`codex-core-plugin-common`](crates/codex_core_plugin_common/)
- [`codex-diagnostics`](crates/codex_diagnostics/)
- [`codex-direct-tool-timing`](crates/codex_direct_tool_timing/)
- [`codex-environment-id`](crates/codex_environment_id/)
- [`codex-execpolicy`](crates/codex_execpolicy/)
- [`codex-execpolicy-rules`](crates/codex_execpolicy_rules/)
- [`codex-experimental-api-macros`](crates/codex_experimental_api_macros/)
- [`codex-extension-items`](crates/codex_extension_items/)
- [`codex-features`](crates/codex_features/)
- [`codex-file-search`](crates/codex_file_search/)
- [`codex-file-system`](crates/codex_file_system/)
- [`codex-file-watcher`](crates/codex_file_watcher/)
- [`codex-git-attribution`](crates/codex_git_attribution/)
- [`codex-git-utils`](crates/codex_git_utils/)
- [`codex-guardian-context`](crates/codex_guardian_context/)
- [`codex-history`](crates/codex_history/)
- [`codex-home`](crates/codex_home/)
- [`codex-http-client`](crates/codex_http_client/)
- [`codex-http-headers-helper`](crates/codex_http_headers_helper/)
- [`codex-install-context`](crates/codex_install_context/)
- [`codex-keyring-store`](crates/codex_keyring_store/)
- [`codex-lmstudio`](crates/codex_lmstudio/)
- [`codex-memories-read`](crates/codex_memories_read/)
- [`codex-mermaid`](crates/codex_mermaid/)
- [`codex-message-history`](crates/codex_message_history/)
- [`codex-model-provider-info`](crates/codex_model_provider_info/)
- [`codex-multi-env-copy-file`](crates/codex_multi_env_copy_file/)
- [`codex-network-policy-types`](crates/codex_network_policy_types/)
- [`codex-network-proxy`](crates/codex_network_proxy/)
- [`codex-ollama`](crates/codex_ollama/)
- [`codex-otel-trace-websocket`](crates/codex_otel_trace_websocket/)
- [`codex-plugin`](crates/codex_plugin/)
- [`codex-plugin-host`](crates/codex_plugin_host/)
- [`codex-process-hardening`](crates/codex_process_hardening/)
- [`codex-protocol`](crates/codex_protocol/)
- [`codex-protocol-test-support`](crates/codex_protocol_test_support/)
- [`codex-realtime-webrtc`](crates/codex_realtime_webrtc/)
- [`codex-response-debug-context`](crates/codex_response_debug_context/)
- [`codex-responses-api-proxy`](crates/codex_responses_api_proxy/)
- [`codex-shell-command`](crates/codex_shell_command/)
- [`codex-state`](crates/codex_state/)
- [`codex-tcp-tunnel`](crates/codex_tcp_tunnel/)
- [`codex-terminal-detection`](crates/codex_terminal_detection/)
- [`codex-thread-context-ids`](crates/codex_thread_context_ids/)
- [`codex-thread-context-ids-test-support`](crates/codex_thread_context_ids_test_support/)
- [`codex-tool-call-id`](crates/codex_tool_call_id/)
- [`codex-turn-milestones`](crates/codex_turn_milestones/)
- [`codex-uds`](crates/codex_uds/)
- [`codex-user-input`](crates/codex_user_input/)
- [`codex-user-verification`](crates/codex_user_verification/)
- [`codex-utils-absolute-path`](crates/codex_utils_absolute_path/)
- [`codex-utils-approval-presets`](crates/codex_utils_approval_presets/)
- [`codex-utils-audio`](crates/codex_utils_audio/)
- [`codex-utils-cache`](crates/codex_utils_cache/)
- [`codex-utils-cached-str`](crates/codex_utils_cached_str/)
- [`codex-utils-cargo-bin`](crates/codex_utils_cargo_bin/)
- [`codex-utils-critical-path`](crates/codex_utils_critical_path/)
- [`codex-utils-elapsed`](crates/codex_utils_elapsed/)
- [`codex-utils-fuzzy-match`](crates/codex_utils_fuzzy_match/)
- [`codex-utils-git-discovery`](crates/codex_utils_git_discovery/)
- [`codex-utils-head-tail-buffer`](crates/codex_utils_head_tail_buffer/)
- [`codex-utils-home-dir`](crates/codex_utils_home_dir/)
- [`codex-utils-image`](crates/codex_utils_image/)
- [`codex-utils-json-equality`](crates/codex_utils_json_equality/)
- [`codex-utils-json-to-toml`](crates/codex_utils_json_to_toml/)
- [`codex-utils-model-facing-id`](crates/codex_utils_model_facing_id/)
- [`codex-utils-oss`](crates/codex_utils_oss/)
- [`codex-utils-output-truncation`](crates/codex_utils_output_truncation/)
- [`codex-utils-path`](crates/codex_utils_path/)
- [`codex-utils-path-uri`](crates/codex_utils_path_uri/)
- [`codex-utils-plugins`](crates/codex_utils_plugins/)
- [`codex-utils-process`](crates/codex_utils_process/)
- [`codex-utils-pty`](crates/codex_utils_pty/)
- [`codex-utils-redacted-string`](crates/codex_utils_redacted_string/)
- [`codex-utils-rustls-provider`](bindings/codex_utils_rustls_provider/)
- [`codex-utils-sandbox-summary`](crates/codex_utils_sandbox_summary/)
- [`codex-utils-sleep-inhibitor`](crates/codex_utils_sleep_inhibitor/)
- [`codex-utils-stream-parser`](crates/codex_utils_stream_parser/)
- [`codex-utils-string`](crates/codex_utils_string/)
- [`codex-utils-template`](crates/codex_utils_template/)
- [`codex-v8-poc`](crates/codex_v8_poc/)
- [`codex-websocket-auth`](crates/codex_websocket_auth/)
- [`codex-websocket-client`](crates/codex_websocket_client/)
- [`codex-windows-sandbox-test-support`](crates/codex_windows_sandbox_test_support/)
- [`codex-workload-identity`](crates/codex_workload_identity/)

## Remaining packages

The table lists direct workspace blockers where available. External dependencies are omitted when workspace blockers exist.

| Cargo package | Blocker |
| --- | --- |
| `app_test_support` | codex-app-server-protocol, codex-config, codex-core, codex-exec-server, codex-login, codex-model-provider, core_test_support |
| `codex-agent-message-board-client` | codex-extension-api, codex-message-board |
| `codex-agent-message-board-extension` | codex-agent-message-board-client, codex-config, codex-extension-api, codex-message-board, codex-message-board-mcp, codex-tools |
| `codex-agent-roles` | codex-config |
| `codex-analytics` | codex-app-server-protocol, codex-login, codex-model-provider, codex-plugin-archive-verification, codex-runtime-agent-instance |
| `codex-app-server` | codex-analytics, codex-app-server-daemon, codex-app-server-protocol, codex-app-server-remote-client, codex-app-server-transport, codex-arg0, codex-backend-client, codex-chatgpt, codex-cloud-config, codex-code-mode, codex-config, codex-connectors, codex-core, codex-core-plugins, codex-exec-server, codex-extension-api, codex-external-agent-migration, codex-feedback, codex-goal-extension, codex-guardian-v2, codex-guardian-v3, codex-history-notes-extension, codex-hooks, codex-image-generation-extension, codex-login, codex-mcp, codex-mcp-extension, codex-memories-extension, codex-memories-write, codex-model-provider, codex-models-manager, codex-otel, codex-prompts, codex-queue-extension, codex-rmcp-client, codex-rollout, codex-runtime-agent-instance, codex-sandboxing, codex-skills, codex-skills-extension, codex-thread-store, codex-tools, codex-utils-cli, codex-web-search-extension |
| `codex-app-server-client` | codex-app-server, codex-app-server-protocol, codex-app-server-remote-client, codex-arg0, codex-backend-client, codex-cloud-client, codex-config, codex-core, codex-core-plugins, codex-exec-server, codex-feedback, codex-login, codex-model-provider |
| `codex-app-server-daemon` | codex-app-server-protocol, codex-app-server-transport, codex-config, codex-exec-server |
| `codex-app-server-protocol` | codex-rollout, codex-secrets |
| `codex-app-server-remote-client` | codex-app-server-protocol |
| `codex-app-server-test-client` | codex-app-server-protocol, codex-core, codex-otel, codex-utils-cli |
| `codex-app-server-transport` | codex-app-server-protocol, codex-app-server-remote-client, codex-login, codex-model-provider, codex-runtime-agent-instance |
| `codex-apply-patch` | codex-exec-server |
| `codex-arg0` | codex-apply-patch, codex-exec-server, codex-linux-sandbox, codex-sandboxing |
| `codex-backend-client` | codex-login, codex-model-provider, codex-runtime-agent-instance |
| `codex-chatgpt` | codex-connectors, codex-core, codex-login, codex-model-provider, codex-runtime-agent-instance |
| `codex-cli` | codex-app-server, codex-app-server-daemon, codex-app-server-protocol, codex-app-server-test-client, codex-arg0, codex-cloud-config, codex-config, codex-core, codex-core-plugins, codex-exec, codex-exec-server, codex-exec-server-cli, codex-extension-api, codex-login, codex-mcp, codex-memories-write, codex-model-provider, codex-models-manager, codex-rmcp-client, codex-rollout, codex-rollout-trace, codex-sandboxing, codex-skills-extension, codex-thread-store, codex-tui, codex-utils-cli |
| `codex-cloud-client` | External dependencies |
| `codex-cloud-config` | codex-backend-client, codex-config, codex-exec-server, codex-login, codex-otel, codex-rmcp-client |
| `codex-code-mode` | codex-otel |
| `codex-code-mode-host` | codex-code-mode-runtime, codex-otel |
| `codex-code-mode-runtime` | External dependencies |
| `codex-config` | External dependencies |
| `codex-config-schema` | codex-config |
| `codex-connectors` | codex-config, codex-login, codex-otel |
| `codex-core` | codex-agent-roles, codex-analytics, codex-app-server-protocol, codex-apply-patch, codex-code-mode, codex-config, codex-connectors, codex-core-plugins, codex-exec-server, codex-extension-api, codex-feedback, codex-guardian-reviewer, codex-hooks, codex-login, codex-mcp, codex-model-provider, codex-models-manager, codex-otel, codex-prompts, codex-rmcp-client, codex-rollout, codex-rollout-trace, codex-runtime-agent-instance, codex-sandboxing, codex-secrets, codex-skills, codex-skills-extension, codex-statsig, codex-thread-store, codex-tools, codex-windows-sandbox |
| `codex-core-api` | codex-analytics, codex-app-server-protocol, codex-arg0, codex-config, codex-core, codex-exec-server, codex-extension-api, codex-image-generation-extension, codex-login, codex-model-provider, codex-models-manager |
| `codex-core-plugins` | codex-analytics, codex-app-server-protocol, codex-config, codex-connectors, codex-exec-server, codex-hooks, codex-login, codex-mcp, codex-model-provider, codex-otel, codex-plugin-archive-verification, codex-plugin-materialization, codex-runtime-agent-instance, codex-skills, codex-tools |
| `codex-exec` | codex-app-server-client, codex-app-server-protocol, codex-arg0, codex-cloud-config, codex-config, codex-core, codex-exec-server, codex-feedback, codex-login, codex-otel, codex-rollout, codex-utils-cli, codex-worktree |
| `codex-exec-server` | codex-config, codex-exec-server-protocol, codex-linux-sandbox, codex-login, codex-model-provider, codex-otel, codex-plugin-materialization, codex-sandboxing, codex-skills |
| `codex-exec-server-cli` | codex-app-server, codex-arg0, codex-cloud-config, codex-config, codex-core, codex-exec-server, codex-login, codex-model-provider, codex-sandboxing, codex-utils-cli |
| `codex-exec-server-protocol` | codex-skills |
| `codex-exec-server-test-support` | codex-exec-server |
| `codex-extension-api` | codex-config, codex-exec-server-protocol, codex-mcp, codex-tools |
| `codex-external-agent-migration` | codex-analytics, codex-config, codex-core, codex-core-plugins, codex-hooks, codex-login, codex-memories-write, codex-otel, codex-rollout, codex-thread-store |
| `codex-feedback` | codex-login, codex-rollout |
| `codex-goal-extension` | codex-analytics, codex-core, codex-extension-api, codex-otel, codex-prompts, codex-rollout, codex-tools |
| `codex-guardian-reviewer` | codex-analytics, codex-extension-api, codex-feedback, codex-mcp, codex-otel, codex-prompts, codex-rmcp-client |
| `codex-guardian-v2` | codex-analytics, codex-config, codex-core, codex-extension-api, codex-guardian-reviewer, codex-login, codex-model-provider, codex-prompts, codex-runtime-agent-instance |
| `codex-guardian-v3` | codex-analytics, codex-core, codex-extension-api, codex-guardian-reviewer, codex-login, codex-message-board, codex-model-provider, codex-thread-store, codex-tools |
| `codex-history-notes-extension` | codex-analytics, codex-core, codex-extension-api, codex-login, codex-model-provider, codex-tools |
| `codex-hooks` | codex-config |
| `codex-image-generation-extension` | codex-config, codex-exec-server, codex-extension-api, codex-login, codex-model-provider, codex-tools |
| `codex-linux-sandbox` | unsupported custom build script |
| `codex-login` | codex-config, codex-otel, codex-secrets |
| `codex-mcp` | codex-config, codex-connectors, codex-exec-server, codex-login, codex-model-provider, codex-otel, codex-rmcp-client, codex-runtime-agent-instance |
| `codex-mcp-extension` | codex-config, codex-connectors, codex-core, codex-core-plugins, codex-exec-server, codex-extension-api, codex-mcp |
| `codex-memories-extension` | codex-core, codex-extension-api, codex-otel, codex-tools |
| `codex-memories-write` | codex-backend-client, codex-config, codex-core, codex-login, codex-model-provider, codex-otel, codex-rollout, codex-rollout-trace, codex-secrets |
| `codex-message-board` | codex-tools |
| `codex-message-board-mcp` | codex-app-server-protocol, codex-app-server-remote-client, codex-message-board, codex-tools |
| `codex-model-provider` | codex-feedback, codex-login, codex-models-manager, codex-otel, codex-runtime-agent-instance, codex-secrets |
| `codex-models-manager` | codex-login, codex-otel, codex-prompts |
| `codex-mxc-sandbox` | codex-windows-sandbox |
| `codex-otel` | External dependencies |
| `codex-plugin-archive-verification` | codex-otel |
| `codex-plugin-materialization` | codex-app-server-protocol, codex-config, codex-login, codex-model-provider, codex-plugin-archive-verification, codex-runtime-agent-instance |
| `codex-prompts` | External dependencies |
| `codex-queue-extension` | codex-core, codex-extension-api, codex-thread-store |
| `codex-rmcp-client` | codex-config, codex-exec-server, codex-otel, codex-secrets |
| `codex-rollout` | codex-otel |
| `codex-rollout-trace` | codex-code-mode |
| `codex-runtime-agent-instance` | codex-login |
| `codex-sandboxing` | codex-mxc-sandbox, codex-otel, codex-statsig, codex-windows-sandbox |
| `codex-secrets` | External dependencies |
| `codex-skills` | unsupported custom build script |
| `codex-skills-extension` | codex-analytics, codex-config, codex-exec-server, codex-extension-api, codex-mcp, codex-otel, codex-skills, codex-tools |
| `codex-statsig` | codex-backend-client, codex-login, codex-model-provider, codex-otel, codex-runtime-agent-instance |
| `codex-test-binary-support` | codex-arg0 |
| `codex-thread-manager-sample` | codex-core-api |
| `codex-thread-store` | codex-app-server-protocol, codex-otel, codex-rollout |
| `codex-tools` | codex-code-mode |
| `codex-tui` | codex-app-server-client, codex-app-server-daemon, codex-app-server-protocol, codex-arg0, codex-backend-client, codex-cloud-config, codex-config, codex-connectors, codex-core-plugins, codex-exec-server, codex-feedback, codex-login, codex-model-provider, codex-models-manager, codex-otel, codex-prompts, codex-rollout, codex-sandboxing, codex-skills, codex-statsig, codex-thread-store, codex-utils-cli, codex-windows-sandbox, codex-worktree |
| `codex-utils-cli` | External dependencies |
| `codex-voice-host` | External dependencies |
| `codex-web-search-extension` | codex-core, codex-extension-api, codex-login, codex-model-provider, codex-tools |
| `codex-windows-sandbox` | unsupported custom build script |
| `codex-windows-sandbox-service` | codex-cloud-config, codex-config, codex-core, codex-windows-sandbox |
| `codex-worktree` | External dependencies |
| `core_test_support` | codex-analytics, codex-arg0, codex-config, codex-core, codex-exec-server, codex-extension-api, codex-guardian-v2, codex-guardian-v3, codex-hooks, codex-login, codex-models-manager, codex-thread-store |
