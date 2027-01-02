BLOOD ?= blood
CODEX_RS ?= ../codex-infinity/codex-rs
RUST2BLOOD ?= ../rust2blood/target/release/rust2blood
R2B_BOOTSTRAP ?= ../rust2blood/bootstrap
R2B_REPO ?= ../rust2blood

.PHONY: all release dev generate check ci test unit integration consumers bench clean
all: cib
dev:
	@mkdir -p .blood
	$(BLOOD) build --dev -o .blood/cib-dev

release:
	$(BLOOD) build --release --opt 3 --lto thin -o cib

cib: package.lock $(wildcard native/*.c native/*.h *.blood crates/*/*.blood)
	$(BLOOD) build -o cib

.PHONY: generate-core check-core
generate-core check-core generate: export BLOOD := $(BLOOD)
generate-core check-core generate: export R2B_BOOTSTRAP := $(R2B_BOOTSTRAP)
generate-core:
	python3 tools/generate_core.py "$(CODEX_RS)"

check-core:
	python3 tools/generate_core.py "$(CODEX_RS)" --check

generate:
	python3 tools/outcome_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" --write
	python3 tools/generate.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/hook_names.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/account_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/plugin_identity.py "$(CODEX_RS)"
	python3 tools/template_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/redacted_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/json_toml_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/parity.py "$(CODEX_RS)"
	python3 tools/truncate_parity.py "$(CODEX_RS)"
	python3 tools/elapsed_parity.py "$(CODEX_RS)"
	python3 tools/layout_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/routes_parity.py "$(CODEX_RS)"
	python3 tools/seek_parity.py "$(CODEX_RS)"
	python3 tools/citation_parity.py "$(CODEX_RS)"
	python3 tools/utf8_parity.py "$(CODEX_RS)"
	python3 tools/prompt_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/plan_parity.py "$(CODEX_RS)"
	python3 tools/tagged_parity.py "$(CODEX_RS)"
	python3 tools/assistant_parity.py "$(CODEX_RS)" "$(BLOOD)"
	python3 tools/buffer_parity.py "$(CODEX_RS)"
	python3 tools/fuzzy_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
check:
	$(BLOOD) check
.PHONY: native-library-parity client-parity http-probe-parity websocket-parity file-search-parity bwrap-parity pty-parity plugin-host-parity voice-parity
.PHONY: provider-info-parity
provider-info-parity:
	python3 tools/provider_info_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: features-parity file-system-parity history-parity audio-parity aws-auth-parity git-utils-parity agent-identity-parity workload-identity-parity codex-execpolicy-parity v8-poc-parity tcp-tunnel-parity responses-api-proxy-parity state-parity guardian-context-parity code-mode-protocol-parity shell-command-parity network-proxy-parity codex-api-parity secrets-parity worktree-parity skills-parity otel-parity prompts-parity utils-cli-parity exec-server-protocol-parity voice-host-parity config-parity code-mode-parity plugin-archive-verification-parity
code-mode-parity:
	python3 tools/code_mode_parity.py "$(CODEX_RS)" "$(BLOOD)"

plugin-archive-verification-parity:
	python3 tools/plugin_archive_verification_parity.py "$(CODEX_RS)" "$(BLOOD)"

config-parity:
	python3 tools/config_parity.py "$(CODEX_RS)" "$(BLOOD)"

exec-server-protocol-parity:
	python3 tools/exec_server_protocol_parity.py "$(CODEX_RS)" "$(BLOOD)"

voice-host-parity:
	python3 tools/voice_host_parity.py "$(CODEX_RS)" "$(BLOOD)"

prompts-parity:
	python3 tools/prompts_parity.py "$(CODEX_RS)" "$(BLOOD)"

utils-cli-parity:
	python3 tools/utils_cli_parity.py "$(CODEX_RS)" "$(BLOOD)"

otel-parity:
	python3 tools/otel_parity.py "$(CODEX_RS)" "$(BLOOD)"

secrets-parity:
	python3 tools/secrets_parity.py "$(CODEX_RS)" "$(BLOOD)"

worktree-parity:
	python3 tools/worktree_parity.py "$(CODEX_RS)" "$(BLOOD)"

skills-parity:
	python3 tools/skills_parity.py "$(CODEX_RS)" "$(BLOOD)"

codex-api-parity:
	python3 tools/codex_api_parity.py "$(CODEX_RS)" "$(BLOOD)"

network-proxy-parity:
	python3 tools/network_proxy_parity.py "$(CODEX_RS)" "$(BLOOD)"

code-mode-protocol-parity:
	python3 tools/code_mode_protocol_parity.py "$(CODEX_RS)" "$(BLOOD)"

shell-command-parity:
	python3 tools/shell_command_parity.py "$(CODEX_RS)" "$(BLOOD)"

guardian-context-parity:
	python3 tools/guardian_context_parity.py "$(CODEX_RS)" "$(BLOOD)"

state-parity:
	python3 tools/state_parity.py "$(CODEX_RS)" "$(BLOOD)"

features-parity:
	python3 tools/features_parity.py "$(CODEX_RS)" "$(BLOOD)"

file-system-parity:
	python3 tools/file_system_parity.py "$(CODEX_RS)" "$(BLOOD)"

history-parity:
	python3 tools/history_parity.py "$(CODEX_RS)" "$(BLOOD)"

audio-parity:
	python3 tools/audio_parity.py "$(CODEX_RS)" "$(BLOOD)"

aws-auth-parity:
	python3 tools/aws_auth_parity.py "$(CODEX_RS)" "$(BLOOD)"

git-utils-parity:
	python3 tools/git_utils_parity.py "$(CODEX_RS)" "$(BLOOD)"

agent-identity-parity:
	python3 tools/agent_identity_parity.py "$(CODEX_RS)" "$(BLOOD)"

workload-identity-parity:
	python3 tools/workload_identity_parity.py "$(CODEX_RS)" "$(BLOOD)"

codex-execpolicy-parity:
	python3 tools/codex_execpolicy_parity.py "$(CODEX_RS)" "$(BLOOD)"

v8-poc-parity:
	python3 tools/v8_poc_parity.py "$(CODEX_RS)" "$(BLOOD)"

tcp-tunnel-parity:
	python3 tools/tcp_tunnel_parity.py "$(CODEX_RS)" "$(BLOOD)"

responses-api-proxy-parity:
	python3 tools/responses_api_proxy_parity.py "$(CODEX_RS)" "$(BLOOD)"

voice-parity:
	python3 tools/voice_consumer.py "$(BLOOD)" "$(CODEX_RS)"

plugin-host-parity:
	python3 tools/plugin_host_consumer.py "$(BLOOD)" "$(CODEX_RS)"

pty-parity:
	python3 tools/pty_consumer.py "$(BLOOD)" "$(CODEX_RS)"

bwrap-parity:
	python3 tools/bwrap_consumer.py "$(BLOOD)" "$(CODEX_RS)" "$(RUST2BLOOD)"

file-search-parity:
	python3 tools/search_consumer.py "$(BLOOD)" "$(CODEX_RS)"

websocket-parity:
	python3 tools/websocket_consumer.py "$(BLOOD)" "$(CODEX_RS)"

http-probe-parity:
	python3 tools/http_probe.py "$(CODEX_RS)" "$(BLOOD)" $(if $(RUST_HTTP_PROBE),--rust-probe "$(RUST_HTTP_PROBE)")

client-parity:
	python3 tools/client_parity.py "$(CODEX_RS)" "$(BLOOD)"
native-library-parity:
	python3 tools/native_library_parity.py "$(CODEX_RS)" "$(BLOOD)"
ci: check test
test: unit consumers integration

unit:
	$(BLOOD) test $(TEST_ARGS)
	PYTHONPATH=. python3 tests/library_units.py

CONSUMERS := http_consumer live_transport client_consumer websocket_consumer filesystem_consumer search_consumer bwrap_consumer pty_consumer plugin_host_consumer voice_consumer uds_consumer cargo_bin_consumer headers_consumer
.PHONY: $(CONSUMERS)
consumers: $(CONSUMERS)
$(CONSUMERS):
	python3 tools/$@.py "$(BLOOD)"

integration: cib
	python3 tests/cli.py
	python3 tests/catalog.py
	python3 tests/mcp.py
	python3 tests/path.py
	python3 tests/extension_item.py
	python3 tests/home.py
	python3 tests/config_toml.py
	python3 tests/native.py
	python3 tests/coding.py
	python3 tests/review.py
	python3 tests/network_live.py
	python3 tools/native_transport.py ./cib
	python3 tests/preview.py
	python3 tests/apply_patch.py
	python3 tests/server.py
	python3 tests/unix_server.py
clean:
	rm -f cib .blood/cib-dev

bench:
	@BLOOD="$(BLOOD)" python3 tools/bench.py

.PHONY: coverage
coverage:
	python3 tools/coverage.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: differential
differential:
	python3 tools/differential.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: check-fold
check-fold:
	python3 tools/fuzzy_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"
	python3 tools/check_fold.py "$(BLOOD)"

.PHONY: wire-parity
wire-parity:
	python3 tools/wire_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: wire-packages wire-check
wire-packages wire-check: wire-parity
	PYTHONPATH=. python3 tests/wire_packages.py
	python3 tools/wire_packages.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" $(if $(filter wire-packages,$@),--write)

.PHONY: method-parity
method-parity:
	python3 tools/differential.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" methods

.PHONY: target-modules
target-modules:
	python3 tools/target_modules.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" aarch64-apple-darwin x86_64-unknown-linux-gnu

.PHONY: workspace-standalone port-status
port-status: workspace-standalone
	python3 tools/port_status.py "$(CODEX_RS)" "$(R2B_REPO)"

workspace-standalone:
	python3 tools/workspace.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" --standalone

.PHONY: workspace
workspace:
	python3 tools/workspace.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: async-parity
async-parity:
	python3 tools/async_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: migration-check
migration-check: check test native-roots http-probe-parity client-parity native-library-parity board-host-parity attribution-parity protocol-identity-parity wire-check
	python3 tools/workspace.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" --complete

.PHONY: dependencies
dependencies:
	python3 tools/dependencies.py "$(CODEX_RS)" codex-cli

.PHONY: openssl-check
openssl-check:
	@test -n "$(OPENSSL_PREFIX)" || (echo "Set OPENSSL_PREFIX to a trusted OpenSSL 3 installation" >&2; exit 1)
	python3 ../rust2blood/runtime/openssl/check.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(OPENSSL_PREFIX)"

.PHONY: provider-parity
provider-parity:
	python3 ../rust2blood/runtime/rustls/check.py "$(CODEX_RS)/utils/rustls-provider/src/lib.rs" "$(RUST2BLOOD)"

.PHONY: host-parity
host-parity:
	python3 tools/differential.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" --host
	python3 tools/differential.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" --host methods

.PHONY: idea-parity
idea-parity:
	python3 tools/outcome_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"
	python3 tools/ideas_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: apple-release linux-release
apple-release:
	@test "$$(uname -sm)" = "Darwin arm64"
	python3 tools/host_release.py "$(BLOOD)"

linux-release:
	@test "$$(uname -sm)" = "Linux x86_64"
	python3 tools/host_release.py "$(BLOOD)"

.PHONY: prefix-bench
prefix-bench:
	@python3 tools/prefix_bench.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: prompt-tokens
prompt-tokens: cib idea-parity
	uv run --script tools/prompt_tokens.py "$(CODEX_RS)" --check
	uv run --script tools/generator_tokens.py "$(CODEX_RS)" "$(BLOOD)" --check

.PHONY: domain-parity
domain-parity:
	python3 tools/domain_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: json-equality-parity
json-equality-parity:
	python3 tools/json_equality_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: response-limit-parity
response-limit-parity:
	python3 tools/response_limit_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: retry-parity
retry-parity:
	python3 tools/retry_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: header-parity
header-parity: cib
	python3 tools/header_parity.py "$(CODEX_RS)" "$(BLOOD)"
	python3 tools/header_transport.py ./cib
	python3 tools/header_transport.py ./cib --native

.PHONY: string-parity
string-parity:
	python3 tools/string_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: path-parity
path-parity:
	python3 tools/path_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: home-parity
home-parity: cib
	python3 tools/home_parity.py "$(CODEX_RS)" ./cib

.PHONY: library-bench
library-bench:
	python3 tools/library_bench.py "$(CODEX_RS)" "$(RUST2BLOOD)"

.PHONY: install-parity
install-parity: cib
	python3 tools/install_parity.py "$(CODEX_RS)" ./cib

.PHONY: build-info-parity
build-info-parity: cib
	python3 tools/build_info_parity.py "$(CODEX_RS)" ./cib

.PHONY: endpoint-parity
endpoint-parity:
	python3 tools/endpoint_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: ca-parity
ca-parity: cib
	python3 tools/ca_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"
	python3 tools/ca_transport.py ./cib

.PHONY: ca-bench
ca-bench:
	python3 tools/ca_bench.py "$(BLOOD)"

.PHONY: request-body-parity
request-body-parity:
	python3 tools/request_body_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: critical-path-parity
critical-path-parity:
	python3 tools/critical_path_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: tool-timing-parity
tool-timing-parity:
	python3 tools/tool_timing_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: path-utils-parity
path-utils-parity:
	python3 tools/path_utils_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: openapi-parity
openapi-parity:
	python3 tools/openapi_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: redirect-parity
redirect-parity:
	python3 tools/redirect_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: model-id-parity
model-id-parity:
	python3 tools/model_id_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: model-id-tokens
model-id-tokens:
	uv run --with tiktoken==0.14.0 python tools/model_id_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)" --tokens

.PHONY: path-links-parity
path-links-parity:
	python3 tools/path_links_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: extension-parity
extension-parity:
	python3 tools/extension_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: network-parity
network-parity:
	python3 tools/network_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: attachment-parity
attachment-parity:
	python3 tools/attachment_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: cache-parity
cache-parity:
	python3 tools/cache_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: cached-str-parity model-tokens
cached-str-parity: cib
	python3 tools/cached_str_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"
model-tokens: cib
	uv run --script tools/model_tokens.py "$(CODEX_RS)"

.PHONY: fragment-parity fragment-tokens
fragment-parity: cib
	python3 tools/fragment_parity.py "$(CODEX_RS)" ./cib "$(BLOOD)"
	python3 tools/content_support_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"
fragment-tokens: cib
	uv run --script tools/fragment_tokens.py

.PHONY: output-parity output-tokens
output-tokens: cib
	uv run --script tools/output_tokens.py

output-parity: cib
	python3 tools/output_parity.py "$(CODEX_RS)" ./cib

.PHONY: approval-parity
approval-parity: cib
	python3 tools/approval_parity.py "$(CODEX_RS)" ./cib

.PHONY: context-id-parity
context-id-parity: cib
	python3 tools/context_id_parity.py "$(CODEX_RS)" ./cib

.PHONY: execpolicy-parity
execpolicy-parity:
	python3 tools/execpolicy_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: headers-helper-parity
headers-helper-parity:
	python3 tools/headers_consumer.py "$(BLOOD)" "$(CODEX_RS)"

.PHONY: experimental-parity
experimental-parity:
	python3 tools/experimental_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: trace-bridge-parity
trace-bridge-parity:
	python3 tools/trace_bridge_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: plugin-load-parity
plugin-load-parity:
	python3 tools/plugin_load_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: protocol-error-parity
protocol-error-parity:
	python3 tools/protocol_error_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: attribution-parity
attribution-parity:
	python3 tools/attribution_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: board-host-parity
board-host-parity:
	python3 tools/board_host_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: message-history-parity
message-history-parity:
	python3 tools/message_history_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: keyring-parity
keyring-parity:
	python3 tools/keyring_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: ollama-parity
ollama-parity:
	python3 tools/ollama_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: lmstudio-parity
lmstudio-parity:
	python3 tools/lmstudio_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: user-input-parity
user-input-parity:
	python3 tools/user_input_oracle.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: git-discovery-parity
git-discovery-parity:
	python3 tools/git_discovery_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: response-id-parity
response-id-parity:
	python3 tools/response_id_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: protocol-retry-parity
protocol-retry-parity:
	python3 tools/protocol_retry_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: protocol-wire-parity
protocol-wire-parity:
	python3 tools/protocol_wire_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: protocol-behavior-parity
protocol-behavior-parity:
	python3 tools/protocol_behavior_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: protocol-identity-parity
protocol-identity-parity:
	python3 tools/protocol_identity_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: verification-parity
verification-parity:
	python3 tools/verification_parity.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: agent-graph-parity mermaid-parity image-parity websocket-auth-parity request-draft-parity
agent-graph-parity:
	python3 tools/agent_graph_parity.py "$(CODEX_RS)" "$(BLOOD)"

mermaid-parity:
	python3 tools/mermaid_parity.py "$(CODEX_RS)" "$(BLOOD)"

image-parity:
	python3 tools/image_parity.py "$(CODEX_RS)" "$(BLOOD)"

websocket-auth-parity:
	python3 tools/websocket_auth_parity.py "$(CODEX_RS)" "$(BLOOD)"

request-draft-parity:
	python3 tools/request_draft_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: cargo-bin-parity tls-parity
cargo-bin-parity:
	python3 tools/cargo_bin_consumer.py "$(BLOOD)" "$(CODEX_RS)"

tls-parity:
	python3 tools/tls_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: preview-parity
preview-parity: cib
	python3 tools/preview_parity.py "$(CODEX_RS)" ./cib

.PHONY: plugin-parity
plugin-parity: cib
	python3 tools/plugin_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"
	python3 tools/plugin_discovery_parity.py "$(CODEX_RS)" ./cib

.PHONY: terminal-parity
terminal-parity: cib
	python3 tools/terminal_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" ./cib

.PHONY: async-utils-parity
async-utils-parity:
	python3 tools/async_utils_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: workspace-bench
workspace-bench:
	@python3 tools/workspace_bench.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: ansi-parity
ansi-parity:
	python3 tools/ansi_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: native-roots
native-roots:
	python3 tools/native_roots.py "$(CODEX_RS)" "$(BLOOD)"

.PHONY: cookie-parity
cookie-parity:
	python3 tools/cookie_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: http-link-parity
http-link-parity:
	python3 tools/http_link_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)"

.PHONY: diagnostics-parity
diagnostics-parity:
	python3 tools/diagnostics_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: proxy-parity
proxy-parity:
	python3 tools/proxy_parity.py "$(CODEX_RS)" "$(RUST2BLOOD)" "$(BLOOD)"

.PHONY: system-proxy
system-proxy:
	python3 tools/system_proxy.py "$(BLOOD)"

.PHONY: winhttp-proxy
winhttp-proxy:
	python3 tools/system_proxy.py "$(BLOOD)" --winhttp
