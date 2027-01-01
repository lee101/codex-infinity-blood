<img src="assets/icon.png" width="96" alt="Red Codex Infinity logo">

# Codex Infinity Blood (cib)

A native Blood CLI and an incremental port of [Codex Infinity](https://github.com/lee101/codex-infinity). This partial port runs text and image requests, chat, selected-file coding and offline helpers in Blood. The full agent, shell execution, sandboxing, account login and autonomous coding still require Rust Codex Infinity.

## Build and verify

Install Blood and the libcurl development files (`libcurl4-openssl-dev` on Debian/Ubuntu).
From the repository root:

```sh
blood pkg fetch
make ci
make release
./cib provider default-model ollama
./cib
```

The model lookup works offline. Use `./cib` to bypass any shell aliases or
functions that launch the Rust agent instead.

See [the package inventory](PORTS.md) for the pinned Rust source, translated
libraries and outstanding dependencies. With the reference repositories
checked out beside this one, run `make port-status` to refresh the audit.
`make native-library-parity` runs the upstream header, response context and
plugin parser tests in an isolated Rust crate. It compares 19 response
header cases, telemetry labels, 19 plugin configurations, 38 copy argument cases, model defaults and
12 offline readiness cases against Blood. It uses projected error types
and fixture clients, not live model servers. These checks do not certify the
full agent or replace the workspace completion gate.

To regenerate the libraries, use [rust2blood eb105ea](https://github.com/lee101/rust2blood/commit/eb105eac18d35746a5ccfe125723be0c6f073975)
or a later version containing it. Build it with `cargo build --release --locked`
in the rust2blood checkout. The generated libraries use Blood services:
`PluginFiles` reads a resolved plugin path, and `ProviderSetup` connects to
model servers and prepares models. Applications must supply these layers;
translating the orchestration code does not translate its network clients.

The standalone response diagnostics library embeds its generated HTTP
header types. The CLI shares the HTTP client's types instead. Generation
checks the two implementations for an exact match before sharing them.

## Feature flags

The [feature library](crates/codex_features/) has 266 flags and ten legacy
aliases. It stores enabled flags in five 64-bit words. Use
`Features.with_defaults()` for Linux defaults (no bundled Statsig key),
not `Features.default()`, which starts empty. `Features.from_sources`
applies the base config, profile and explicit overrides in that order,
then normalizes dependencies such as code-mode-only requiring code mode.

Decode a feature table's JSON representation into `FeaturesToml`; this
library validates the structured settings, not raw TOML syntax. Check
`legacy_feature_usages()` for migration notices or use
`unstable_features_warning_event` for the typed protocol warning.
`make features-parity` compares the catalog, individual toggles, mixed
layers, warnings and invalid input against the Rust package.

## Provider configuration

Use [`codex_model_provider_info`](crates/codex_model_provider_info/) for
the nine built-in providers (including OpenPaths), custom provider settings,
gateway credential delivery and transport defaults. Decode configuration
with `ModelProviderInfo.decode(json)?`, then call `provider.validate()?`
before building a client. The decoder resolves command working directories;
it never runs the command. Host-only capabilities cannot be enabled in JSON.

Use `merge_configured_model_providers` to apply the built-in override rules.
Hosts can share a `ManagedResidency` handle and pass its current requirement
to `to_api_provider`. Close each handle after use. This keeps policies scoped
to the host rather than a process-global variable.

`make provider-info-parity` compares configuration, validation errors, merge
rules, header routing, retry limits and environment overrides against Rust
using synthetic values, with no live credentials or API requests.

## Local processes and terminals

The [process library](crates/codex_utils_pty/) targets x86-64 and AArch64
GNU/Linux with glibc 2.36 or later and Linux 5.11+ for explicit descriptor
isolation. Only grant `allow_ffi` and provide `codex_utils_pty.Linux` to a
trusted host. Running a command **does not** sandbox it.

* `Command` starts with an empty environment. Configure the child PATH,
  working directory, process group and descriptor policy explicitly. File
  descriptors are borrowed until spawn returns. Use `preserve_fds` for
  inheritable files or `inherit_fds` for explicit CLOEXEC attachments.
* Consume a linear child with `Child.communicate` for bounded stdout/stderr,
  a timeout and automatic cleanup. For interactive use, call
  `spawn_pipe_process` or `spawn_pty_process`, run `p.drive()` on a scoped
  worker, then call `SpawnedProcess.close(move p)` after joining. Consume
  or close both receivers. A full output queue does not block termination.
* The optional self-exec path requires calling `init_spawn_helper` at
  startup and returning its exit code when present. Only then use
  `Command.spawn_with_helper`. The control socket carries the environment
  separately from argv. See the [consumer](tools/pty_exchange.blood.in).

`make pty-parity` compares 22 command launches with the Rust crate and
exercises two real terminal paths. The regular tests cover pipe pressure,
signals, descriptor inheritance, resize, cancellation deadlines and cleanup.

## Voice host control on Linux

[codex_realtime_webrtc](crates/codex_realtime_webrtc/) speaks the bounded
same-build voice protocol. It does **not** bundle the native WebRTC helper
or GStreamer, open microphones itself, or require a live call for tests.
The install must contain `codex-resources/voice/bin/codex-voice-host` and
`codex-resources/voice/lib/libgstreamer-1.0.so.0`. The host rejects symlinked
helpers and passes only selected audio, network and OS settings.

* For discovery, use `VoiceHost.connect` and `list_devices`, then consume
  the host with `VoiceHost.close` (or `release` if negotiation failed).
* Keep a `VoiceCall` across attempts. Pass a fresh `Abort` per session to
  `RealtimeWebrtcSession.start_in` with the installed package and build
  commit. Run `s.driver.drive()` on a scoped worker before submitting the
  SDP answer. Read peaks and any classified error through `s.handle`.
  Close the handle, join the worker, then release the session, call and
  abort token. See [the driver](tools/voice_exchange.blood.in).
* `make voice-parity` runs the Blood driver against both a local scripted
  peer and the Rust integration-test helper. It checks call lock takeover,
  device discovery, startup, control ordering, meters, error handling,
  cancellation and child reaping. This tests signaling, not audio quality.

## Plugin IPC on Linux

[codex_plugin_host](crates/codex_plugin_host/) includes typed JSON packets,
little-endian framing (1 MiB limit) and a process-group owner. Use
`PluginProcess.spawn` with a **trusted absolute executable** and a
`Stop.new(timeout_ms)` token (zero disables the timeout). Immediately
register `defer PluginProcess.release(move p)`. Use `send` and `recv` for
request/reply, or `queue_frame`, `step` and `try_recv` to drive both pipes;
keep polling during long operations so diagnostics drain. Call `close` to
obtain the stable exit report. Never print the raw stderr or script errors
without sanitizing them. This is IPC, not a JS engine or sandbox.

`make plugin-host-parity` runs [one Blood consumer](tools/plugin_exchange.blood.in)
against the Blood and Rust fixtures: startup and runtime failures, bounded
stderr, cancellation, descendant cleanup, full-size binary frames and a
stalled startup deadline. It also checks malformed handshakes.

## Linux sandbox launcher

`make bwrap-parity` builds the [Blood launcher](bindings/codex_bwrap/lib.blood)
and Rust launcher against the same vendored bubblewrap C code. It checks
argument bytes (including non-UTF-8), the trailing NULL pointer, exit status,
help, version and option errors. It does **not** run a shell or certify sandbox
isolation. The launcher does not replace the higher-level Linux sandbox policy.

On 64-bit Linux the link audit requires libcap headers (`libcap-dev` on
Debian/Ubuntu), GNU sha256sum and the pinned Codex vendor directory. The
upstream [bubblewrap implementation](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs/vendor/bubblewrap)
retains its own LGPL-2.0-or-later license. No vendored C code or prebuilt
sandbox binary is copied into this repository.

## Fuzzy file search on Linux

The [file search package](crates/codex_file_search/) provides a one-shot
`run`, incremental `create_session` and scoped `serve` worker. The CLI below
is its own native Blood executable; it does not shell out to Rust or `rg`.

```sh
make file-search-parity
../rust2blood/target/release/rust2blood build "$CODEX_RS" codex-file-search ./search --release --no-tls
./search --json --compute-indices -C crates -e '*tests.blood' 'ws cli'
```

One-shot ranking keeps a bounded batch, the best K paths and one exact
directory candidate. Sessions retain the walked paths to rescore queries.
Call `update_query` then `step` with a visit budget or `finish` to drain;
close the session to release the shared cancellation flag. For an interactive
search, run `serve` in a scoped task with query and event channels. Closing
the query channel drains the final query. A cancelled scope stops the worker.

`make file-search-parity` uses the pinned Rust CLI and matcher data. It
compares scores, JSON rows, grapheme expansion to scalar indices, truncation,
git and explicit excludes, symlinks and mixed Unicode names. Tied results
can follow different filesystem traversal orders. Ignore files must be
regular, UTF-8 and at most 8 MiB; nested brace expansion and Git config
includes are not supported. These limits are not a sandbox.

## Git attribution

The [attribution extension](crates/codex_git_attribution/) contributes
instructions when a workspace's commit and pull-request preference changes.
It does not edit commits or pull requests. Register the lifecycle and prompt
hooks with `install`. The runtime must scope credentials to the current
thread, bind the captured account's network policy before building a client,
and enforce the resolver's single five-second deadline across all I/O.

Thread startup can prefetch the preference. The first turn or thread shutdown
takes exclusive ownership of that task. Ordinary failures disable attribution
for one turn. A timeout disables it for 30 seconds, without replacing a
resolved preference for the same account generation. Use an atomic compare
and exchange for the thread cache and a separate store for each turn.

`make attribution-parity` tests the pinned Rust renderer, legacy markers
and cache replacement rules against Blood. Lifecycle tests use an offline
runtime, not a live account or settings server.

## Agent message-board host

The [Blood board host](crates/codex_agent_message_board_host/) selects the
backend, checks agent membership and path ownership, and routes notifications
without starting a turn. A connected agent must match both the board ID and
the canonical database path captured when the connection opened. Remote
notices have a 1,024-byte limit including author and recipient paths.

Bind `BoardRegistry` to the configured namespace and manager. Bind
`BoardRuntime` per operation, keeping the existing thread alive from lookup
through delivery. Lookup must never start or restore a thread. The runtime
still supplies the clock, storage cleanup and actual message delivery.

`make board-host-parity` compares 128 configurations, 16 connection
membership cases, five formatted previews and 160 delivery decisions with
the pinned Rust code. The fixtures record dispatch without sending messages
or opening live boards.

## Copying between environments

The [copy extension](crates/codex_multi_env_copy_file/) registers
`multi_env_copy_file` through the host's `Registry` after the host enables
the feature. Bind a fresh `CopyEndpoints` layer per call. Its
`resolve_absolute_paths` must match both IDs to the selected environments,
check permissions and resolve each absolute path using that endpoint's
path convention. The library does not grant filesystem access.

The tool reads one chunk at a time, waits for each write and returns only
`{"bytes_copied":N}` after the target finishes. An interrupted write can
leave a partial file. The tests use in-memory endpoints; the CLI does not
yet provide a live multi-environment executor.

## Native protocol and WebSocket helpers

The native [protocol library](crates/codex_protocol/) includes the typed
request, response, event, model, permission and configuration records. For a
plain response item, use `std.json.decode<codex_protocol.ResponseItem>(json)`.
For a saved session or an event stream, use the filesystem-aware decoders:

```blood
let event = codex_protocol.Event.decode(line)?
let output = event.encode_checked()?
```

The caller provides `std.sys.Fs` and handles `std.json.Bad`. Use
`TurnContextItem.decode` and `SessionConfiguredEvent.decode` when upgrading
legacy sandbox policies: materializing writable roots can require reading
Git metadata. Pure JSON decoding rejects that case rather than guessing.
`ModelProviderAuthInfo.decode` also resolves a missing working directory
and can return `std.sys.IoError`. Use `encode_checked` at event and permission
boundaries to reject internal messages and unrepresentable paths.

`make protocol-wire-parity` compiles two external consumers and compares
typed JSON output and rejection behavior using the [same inputs](tools/fixtures/protocol_wire.jsonl)
across 459 types. It uses the pinned Rust checkout offline. This is wire
coverage, **not** evidence that every protocol operation or the agent loop
is equivalent. The standalone audit also links `codex-protocol` and its
dependencies, verifies each checked-in module against the pinned translation,
and rejects a changed upstream source tree, including embedded prompts.

For example, `ResponseItem.from_input(move item)` projects typed request
items into the conversation history, including MCP tool results.
`ModelPreset.from_info(move info)` produces picker metadata. Retain individual
prompts across catalog refreshes with `ModelMessages.cached_prompt(kind,pool)`
and close each shared handle after use. `FinalOutput.render_local()` formats
the usage summary with the caller's environment; use `render(fmt)` to
supply a specific locale instead.

`make protocol-behavior-parity` compares the [Rust reference](tools/protocol_behavior_oracle.rs)
with a [Blood consumer](tools/protocol_behavior_consumer.blood.in) on the
same inputs. It covers environment filtering, model and approval settings,
session and agent messages, token accounting, MCP conversion and tool-call
budgets. The budget cases compare the actual serialized calls and byte
counts, including how truncating one call affects other items in its cell.
It also checks hook prompt XML, typed error categories and UI messages,
and projects turn items to legacy begin/end events with the original IDs.
Integer formatting is compared in fresh processes with different locale
settings. Byte-decoding cases include common Windows code pages, CJK
multibyte input, UTF-16 byte-order marks and malformed command output.

* Use `format_with_separators(n)` to follow the process environment, or
  reuse `NumberFormat.for_locale("en-IN")` for repeated formatting with
  an explicit locale. The [integer profiles](crates/codex_protocol/decimal_data.blood)
  include script-specific digits and minimum grouping lengths.
* `StreamOutput<Vec<u8>>.from_utf8_lossy()` preserves the truncation marker.
  Valid UTF-8 takes the direct path. For other input the native detector
  ranks encodings without a domain hint, as the Rust shell decoder does.
  This is a best-effort display conversion, not a lossless binary codec.

* For executor-reported paths use `FileSystemSandboxPolicy.read_path_matcher(context)`
  and check each URI with `can_read_path` on the returned matcher. Unlike
  `resolve_access`, the matcher also enforces deny globs. Validate managed
  restrictions with `validate_managed_deny_read` before using a selected
  profile. The policy helpers evaluate rules; they do not install an OS sandbox.
* Use `resolve_for_enforcement(cwd, projection)` to build local root plans,
  or `resolve_for_linux_mounts` to also collect unassigned reads. The
  [host comparison](tools/protocol_behavior_parity.py) creates temporary
  worktrees, gitdir pointers, dangling links and cycles; it checks the
  resulting plans, legacy fallbacks and effective profile intersections.
  A failed or unsupported intersection is not permission to use either
  input unchanged. These tests run on Linux, not on macOS Seatbelt.
* Use `CallToolResult.as_function_call_output_payload(.PreserveBoth)` for
  structured and unstructured output together. Encrypted text blocks take
  precedence; raw authentication challenges are not for model input.
* Use `ResponseItem.media_slots()` and `audio_at(index)` to inspect audio
  without copying inline data. Use `file_audio_ids()` for file references.
* Consume channel-bearing requests with `TurnInputRequest.release(move request)`
  and queued operations with `Op.release(move op)` when discarding them.
  Replacing the start options with `TurnInputRequest.on_start` releases the
  previous fallback channel.
* Use `CodexErr.kind()` for payload-free telemetry, not the diagnostic
  string. Error events use UTC by default. For local usage-limit reset
  times, `to_error_event_at` takes a timestamp and the UTC offsets in
  seconds at reset and now; these can differ across daylight saving.

[`codex_protocol`](crates/codex_protocol/) implements compensated rollout
budget sums, request country normalization and tool name ordering and display.
Check `is_omitted()` before emitting a country field: omitted and explicitly
unknown countries both encode as JSON null when serialized on their own.
The same library validates `AgentPath` during construction and JSON decoding.
Use `join` for one agent name and `resolve` for a relative or absolute reference.
`/morpheus` is a valid destination but cannot have children.
`ThreadId.from_string` reads hyphenated, simple, braced and UUID URN forms;
new IDs use UUIDv7. Use `ThreadId.as_uuid()` with the graph store and
`ThreadId.from_u128(hi,lo)` for a split 128-bit value.
`SessionId.from_thread` and `SessionId.to_thread` preserve the UUID bits.
`ContextWindowId` preserves the original rollout text or generated allocation
when decoding. Call `validated()` before restoring it: only UUIDv7 strings
and allocations with the `window` salt pass. This keeps the ordinal intact
even when the displayed ID omits it.

`make protocol-identity-parity` checks all three consumers against the upstream
Rust modules. These helpers do not implement the full protocol.

`ResponseItemId` accepts legacy strings and preserves generator allocations
in stored JSON. Equality, ordering and hashing use only the displayed ID.
Use `OptionalWireItemId` for raw Responses IDs: it accepts strings or null,
never a stored object. The generated `codex_context_fragments.Message.id`
field now takes `Option<str>` rather than `Option<std.json.Value>`. For an
allocated ID, pass `.Some(id.as_str().to_owned())` so the allocation stays
out of the outgoing message. Run `make response-id-parity` to compare
IDs, allocation recovery and message serialization with upstream Rust's
ID module and wire adapter in a minimal message envelope.

The generated [`codex_websocket_auth`](crates/codex_websocket_auth/) library
resolves credential paths using `codex_utils_absolute_path`, loads credentials
once per policy and checks capability tokens or HS256 bearer tokens. Supply
parsed arguments, the first Authorization header, socket loopback classification
and environment, filesystem and clock capabilities. This does not open a
listener or enable authentication in the CLI. The Blood decoder rejects
duplicate top-level JWT keys and requires canonical unpadded base64url.

On Linux, `make websocket-auth-parity` runs 70 comparisons against the
upstream Rust library with cached Cargo dependencies, memfd and /proc/self/fd.
The standalone OpenSSL probe also exercises both accepted and rejected
capability tokens. Neither check certifies every JWT input or server integration.

## File notifications and staged test helpers

The [file watcher](crates/codex_file_watcher/) uses the Linux kernel
notification queue. Subscribers have independent exclusions and get sorted,
deduplicated batches. Register missing paths before they exist, and keep
the returned registration open. A receiver can poll, wait until a monotonic
deadline, throttle or debounce. Filesystem events are drained on demand;
there is no background Tokio task.

The [sandbox test guard](crates/codex_windows_sandbox_test_support/) locks
the same file as the Rust test runner and installs changed helper binaries
by staging and renaming them. Both Windows source modules are checked even
when translating on Linux. The portable lock and copy code is tested on
Linux, not yet on a Windows runner.

`make filesystem_consumer` tests both libraries in a fresh temporary directory
with real kernel events, symlinks and two competing processes.

## WebSocket client

The Linux [WebSocket library](crates/codex_websocket_client/) connects
directly, through HTTP or HTTPS CONNECT, or through SOCKS5. It validates
the upgrade, handles fragmented messages and ping/pong, and checks network
policy while dialing and during reads and writes. The direct loopback API
requires both a loopback URI and a loopback address. It never dials the
non-loopback addresses in a mixed DNS response.

See the [standalone consumer](tools/websocket_exchange.blood.in) for a
complete example. Supply a host lookup and proxy resolver, set deadlines
in nanoseconds, and release the connection and connector. The API uses an
owned connection with `send` and `next`, not Rust's split sink and stream.
The public Blood TLS implementation is pre-alpha, TLS 1.3 only. This
library is not a switch of the production transport.

- `make websocket_consumer` exercises local connections, nested TLS, proxy
  authentication, revocation during a blocked read, and cookie refresh
  after a rejected handshake. It generates temporary test certificates.
- `make websocket-parity` also builds the original client from `CODEX_RS`
  with offline Cargo and runs the common scenarios against both clients.

## Client and streaming

The [Blood client](crates/codex_client/lib.blood) builds provider requests,
converts HTTP endpoints to WebSocket URLs and implements the retry loop.
The CLI now uses its SSE decoder. It handles a split UTF-8 byte-order mark,
CRLF across reads and multiple data lines without buffering the full stream.
The CLI still enforces its response budget, network policy and cancellation
checks. Streaming a response does not automatically retry a user request.

Use [`ProtocolRetry.from_transport`](crates/codex_client/protocol_retry.blood)
**after** the transport retry loop, or `ProtocolRetry.new` for an already
classified [protocol error](crates/codex_protocol/retry.blood). For example,
a bare HTTP 429 maps to `RetryLimit`, which needs server advice, while
`UnexpectedStatus(429)` permits local backoff. Runtime authentication
denials remain terminal even with advice. An expired deadline means zero
delay, not fresh backoff. The caller owns retry budgets, switching transports
and waiting for the original deadline on WebSocket fallback.

Retry classification rejects JSON with unpaired UTF-16 surrogate escapes
before considering an error code, including in base64 `x-error-json`.
The body and header are independent: rejection of one does not discard a
valid code in the other.

`make protocol-retry-parity` builds the upstream `codex-api` and
`codex-protocol` offline. It compares terminal, zero, server-directed and
jittered backoff decisions, advice presence and fallback flags. It checks
jitter ranges, not identical random samples. This does not translate the
entire API error payload or run a live session.

`make protocol-error-parity` compares [unexpected HTTP response errors](crates/codex_protocol/unexpected_response.blood)
with the original Rust methods and tests. The extractor returns the provider
message independently of a display override. The 1,000-byte UTF-8 cutoff
applies to unstructured fallback text, not the structured message.

`make client-parity` compiles the upstream Rust provider, retry, SSE and
telemetry modules against an offline HTTP fixture. It checks seven endpoint
cases, 432 retry decisions, ten event streams and 52 byte streams against
a separate Blood consumer. It requires cached Cargo dependencies from the
reference checkout. The Linux translation links the same HTTP types in
both packages. The separate `ProtocolRetry` adapter remains a partial
binding to the larger Codex protocol.

Provider requests go directly to the [Blood HTTP transport](crates/codex_http_client/transport.blood).
`make client_consumer` tests this path on loopback: the server returns 429
with `Retry-After: 0`, then checks that a fresh GET reaches the same path
with the new attempt header. The same test runs `execute_with_retry`,
checks dispatch and request telemetry, and consumes UTF-8 events with
`SseStream`. Heartbeats alone must not keep a stream alive. No API key
or external server is required.

Supply a `RetryDriver` that creates a new request per attempt, provides a
jitter factor in `[0.9, 1.1)` and reads `now_ns` from the same monotonic
clock as the transport. `sleep_until` takes an absolute deadline, not a
delay. For network and clock effects, use `run_attempts` with send and wait
callbacks. Returning false from the wait callback preserves the original
error without sending another request. `max_attempts` counts retries after
the initial call.

`EventChannel` supplies incrementally decoded UTF-8
text and enforces the receive deadline. Its `send` method returns false
when the receiver disconnects. Keep transport errors out of untrusted logs.

## Reuse the Blood JSON codecs

The [wire package index](wire/README.md) lists 61 standalone Blood libraries.
They cover 1,177 JSON records and enums, including 562 from the app-server
protocol and 223 from the core protocol. You can use them without Rust,
the CLI or a model provider. For example, copy
[`codex_wire_protocol`](wire/crates/codex_wire_protocol) into your Blood
workspace's `crates/` folder and add this entry to your package's `deps`:

```blood
Dep { name: "codex_wire_protocol", caps: [] }
```

These packages handle data on the wire, not the services behind it.
They are **not** added to the [whole-package migration count](PORTS.md).

## Start the interactive interface

Run `cib` in a terminal for the native Blood TUI. No Rust executable is
needed, even if `CIB_CODEX` is set. Use `cib agent [ARGS...]` explicitly
for the separately installed Rust agent. Redirected stdin
or stdout keeps the no-argument help behavior. On POSIX the launcher
replaces its own process with the agent, so terminal signals and exit
status go directly to the calling shell. Windows uses a child process.

`make release` builds an optimised `cib` with thin link-time optimisation.
Compare two builds on macOS with
`python3 tools/startup_bench.py /path/to/old/cib ./cib`. This offline
benchmark alternates warm launches and compares output. It measures
version and stub-agent time to exit, plus time to the first interactive
prompt for an empty session and a 2 MiB synthetic transcript. It does
not time shell functions, account login or the Rust TUI.

A quoted prompt such as `cib -m MODEL "Explain this"` runs once like
`cib exec`. Use `cib -- "login"` to send a reserved command name as text.
For interactive coding, use `cib --file PATH` without a prompt. Start a
persistent chat with `cib --session DIR` in a terminal, then run
`cib resume DIR` to continue it. Resume requires an existing private
Blood transcript, not a Rust session ID. To branch it, run
`./cib fork DIR --session NEW_DIR`. The destination must not exist. Blood
validates the source under its session lock and saves an independent copy
before the first turn, preserving the model unless you pass `-m MODEL`.
The original is not updated. Rust session IDs and the Rust session picker
still require `cib agent fork`.

`cib tui` accepts `chat` options, uses the alternate screen on
supported terminals and shows the model and mode. You can open it
offline; set `OPENAI_API_KEY` before launch to send messages. This
interface does not run shell commands. On POSIX, use Left/Right to
edit by grapheme, Up/Down to recall prompts and Ctrl-C to clear a
draft. Paste inserts text without submitting. Type `/quit` to exit.

## Development loop

Run `blood pkg fetch` first. Use `make dev` and `.blood/cib-dev --help` to
try changes without replacing the optimised `./cib`. To compare clean,
unchanged and edited builds, run `python3 tools/bench.py --runs 3` with
and without `--dev`. Each trial uses an isolated cache and checks that
the edited help text reaches the executable.

* `make unit` runs Blood tests without building the CLI. Use
  `make unit TEST_ARGS='-k viewport'` to focus on one area.
* `make -j2 ci` runs the type check, unit tests, consumer builds and CLI
  integration tests. Integration uses `./cib`, building it if needed.
  Use `make release` first to test an optimised build.

Keep C adapters and their local headers under `native/`. Blood scans the
directories containing FFI sources for test cache inputs. Placing a C
file at the package root can pull unrelated Rust build outputs into
that scan and disable verdict caching for the package.

## Global user instructions

`./cib home --instructions` previews the selected text without migrating
the home directory. `./cib exec --global-instructions PROMPT` sends it as a
separate user message before the prompt, including with `--file`. Native
exec does not send these files by default. Native `chat` and `tui` also
accept `--global-instructions`. They refresh the text before each request,
including compaction and automatic follow-ups. The injected message is
not added to session history. Opt in again when resuming. Repository
instructions are not discovered by this option.

The Blood provider checks `AGENTS.override.md` before `AGENTS.md`, skips
blank files and directories, and decodes invalid UTF-8 with replacement.
Shared handles retain the last successful snapshot on read errors and
suppress recurring warnings until recovery. Confirmed absence clears the
snapshot. Reads are synchronous; warning details use Blood I/O errors.

To compare two builds offline, run
`python3 tools/trim_bench.py /path/to/old/cib ./cib --samples 31`.
This alternates the binaries, validates each output and reports median
wall time including startup. It uses a disposable home and checks a patch
without applying it. On macOS add `--chat-rss` to measure peak resident
memory when resuming and saving an 8 MiB synthetic chat without a request.

## Inspect files and review tracked changes

On a POSIX alternate screen, enter `/files` or `/add PATH` from the default
TUI. Use `/add PATH`, `/drop NUMBER`, `/view NUMBER`, and `/find TEXT` to
manage and inspect a selection locally, even offline. `/next`, `/back` and
`/close` control the preview. Changing the selection clears file chat.
`/chat` closes the workspace and restores the original chat. File chat and
local previews are separate from the saved chat transcript.

Use `/diff` for tracked changes against HEAD, or `/diff --staged` for the
index. Only `/review` sends that preview to the model. Closing the preview
discards the snapshot. For noninteractive use:

```sh
cib diff                    # offline
cib review --uncommitted    # tracked changes only
cib review --staged
cib review --base main      # working tree vs merge base
cib review --commit HEAD
```

Use trusted checkouts only. These commands run Git directly and exclude
untracked files and submodules. They require UTF-8 patches up to 1 MiB
and stop Git after 10 seconds. Inspect changes for secrets before review.
Neither Git review nor local inspection applies edits.

## Review edits in Blood

Run `./cib tui --file src/app.ts --file tests/app.test.ts` in a POSIX
terminal. Set `OPENAI_API_KEY` for model requests. This mode does not launch Codex or
run shell commands. Choose up to eight distinct existing UTF-8 files
under the working directory, at most 1 MiB combined. Paths must be
relative and cannot traverse symlinks, hard-linked files or `.git`.

- Ask a question. The model can read bounded line ranges by file number.
  `/files` lists the labels. `/back` and `/next` scroll through answers.
  Use the arrow keys to edit and recall questions. `/clear` forgets them.
- Type `/edit INSTRUCTION` to send the complete selected contents with
  that instruction, independent of the question history. Do not select
  sensitive files. Model requests may incur charges.
- Review the computed changes, shown as quoted lines. Use `/next` and
  `/back` to page through them. Type the `/apply` command with the
  confirmation number shown on the final page, or use `/discard`.
  `/quit` never applies pending edits. A resize invalidates the review.

The CLI rechecks all selected inputs before writing and each changed
file before replacing it. Multi-file writes are not a single transaction:
a later write failure can leave earlier replacements in place. The
selection and history are in memory only. Run `python3 tests/coding.py`
after building to exercise the workflow with a fake transport.

## Render context offline

```sh
printf 'User: Check the build.\nAssistant: Tests passed.' | ./cib context-fragment recap
printf 'yes' | ./cib context-fragment answer q1 'Continue?'
printf 'First line\nSecond line' | ./cib context-fragment quote
./cib context-fragment side temporary
make fragment-parity
make fragment-tokens
```

These commands do not call a model or read session history. Supply only
user-visible history for a recap. The result is a JSON message containing
the prompt, not a generated recap. The answer command takes the answer
from stdin. Quote emits plain text. Side emits the developer policy and
the user-role boundary as a JSON array for `attached` or `temporary`.
Stdin is limited to 8 MiB.

The generated recap budget is 32,768 UTF-8 bytes, including 1,790 bytes
of instructions. It is **not** an 8,192-token ceiling. With tiktoken
0.14.0 and `o200k_base`, the [synthetic samples](benchmarks/fragment-tokens.json)
measured 7,442 tokens for ASCII history and 18,927 for repeated multibyte
text near that byte cap. Counts exclude request framing and other messages.

`make fragment-parity` compares 53 rendered outputs and 294 mixed-media
history edits against Rust. The latter run in a separate Blood consumer.
Truncation counts only text bytes and moves media without joining the
entire transcript. Shortened output text loses invalid annotations and
log probabilities; retained slices keep their source and classification.

The same target checks `codex_protocol_test_support.ContentItemTestExt`
against Rust in an isolated consumer. Input and output text are moved
out of the context library's shared content type. Image and audio inputs
must fail with `expected text content`, without printing the media ID.
Blood identifies the failing test and helper, not Rust's precise caller
location. The CLI does not depend on the assertion package.

## Inspect approval presets offline

`cib approval-presets` prints the three built-in presets as JSON, including
their approval policies, active profile IDs and symbolic filesystem entries.
It does not select a preset, resolve paths, or change sandbox permissions.
`make approval-parity` compares every field against the Rust library.
The Blood lookup returns no profile for unknown IDs or inherited profiles,
including profiles with an explicitly empty parent.

## Inspect model instructions offline

```sh
git -C ../codex-infinity show HEAD:codex-rs/models-manager/models.json |
  ./cib model-instructions --stats gpt-6.3-astra
make cached-str-parity
make model-tokens
```

The command reads a UTF-8 catalog from stdin (16 MiB limit). It writes the
literal template to stdout and optional storage counts to stderr. An empty
canonical template wins over legacy `base_instructions`. A missing or null
template falls back to the legacy value. Every row needs a slug and a
template. Unrelated model fields are ignored. Exit 1 means no matching slug,
and exit 2 indicates invalid arguments or catalog data. This command neither
sends a request nor changes the instructions used by the agent.

The [pinned catalog measurements](benchmarks/model-tokens.json) use
tiktoken 0.14.0 with `o200k_base`. Counting one copy of each of the 16
models' templates gives 13,997 tokens. Opting out with `--no-personality`
reduces three templates from 3,552 to 3,169 tokens each, for 12,848 total.
Astra 6.3 stays at 257 tokens. `--without-update-plan` has no effect on
this catalog. These totals exclude request framing and conversation history.
Removing sections changes the instructions a model receives.

Three distinct long strings retain 36,706 UTF-8 bytes in the pool versus
68,572 bytes summed over the individual templates. This measures text
payload only. It excludes table overhead, input buffers and temporary copies.
The Rust reference already interns these strings.

## Configuration directory

`cib home` prints the configuration path without creating it. It checks
nonempty `CODEX_INFINITY_HOME`, then `CODEX_HOME`, then defaults to
`$HOME/.codexinfinity`. An override must be an existing directory. Run
`cib home --legacy` to see the legacy directory.

**`cib home --migrate` changes files.** With no override, if the new
directory is absent and `$HOME/.codex` exists as a directory, it copies
`config.toml` and links existing `auth.json` and `.credentials.json` files.
Those links share credential changes with the legacy installation.
Existing destinations skip migration. File copy or linking failures are
reported as warnings. Check stderr on first use. This POSIX adapter
requires HOME for default paths.

`make home-parity` compares 192 calls with the original Rust library in
temporary homes, including invalid overrides, dangling links, repeated
use, config permissions and exact link targets. It uses synthetic data.

## Build identity

`cib build-info` prints JSON with the package version, build commit, target,
display strings and optional build ID. The ID identifies a commit and target
pair. It cannot verify executable contents. Source builds use version
`0.0.0` unless the executable is inside a package with a valid manifest.
Reading the metadata does not create a configuration directory.

* `cib build-info --from-version VERSION` interprets historical version text.
* `cib build-info --from-json JSON` reads persisted build metadata. Invalid
  records return JSON null. Missing historical targets remain absent.
* `cib build-info --id COMMIT TARGET` computes the same ID as Rust. Supply
  the full 40-character hexadecimal commit and a nonempty target triple.

`make apple-release` or `make linux-release` stamps the binary with the CIB commit from a
clean checkout. Dirty or unversioned trees and direct Blood builds use
`dev`. CI may set `STABLE_GIT_COMMIT` to a full commit or `dev` at build
time. The release script validates the stamp and ID before replacing
`cib`. It leaves checked-in Blood sources unchanged.

Run `blood pkg fetch` first. The release targets set the generated build
target only in a private staging directory. Linux requires x86_64 glibc
and libcurl development files. For a non-system installation, set
`CIB_CURL_PREFIX` to a trusted directory containing `include/curl/` and
`lib/libcurl.so` matching the runtime library. Direct Blood builds retain
the translation host's metadata. `make build-info-parity`
compares 250 cases with Rust, including executable layouts, legacy metadata,
prerelease versions and IDs for multiple targets.

## Thread context IDs

`printf example | cib context-id 01937c2b-3d16-78e1-a46d-a1a0c83e4139 msg`
prints `msg_1eda3a1c-05ee-56d5-b8f6-7c0532f0caf8` offline. The native
allocator uses the exact input bytes (up to 8 MiB), including newlines,
and a namespace derived from the canonical thread UUID. This is a
deterministic item identifier, not a secret or authorization token.
`make context-id-parity` builds the real Rust allocator and protocol
offline and compares 132 inputs. The test-support package also checks
UUIDv7 item and window allocation with a fixed clock and random source.

## Inspect an installation

`cib install-info [EXECUTABLE]` reports the installation method, package
layout, manifest version, executable size and modification time, and paths
chosen for ripgrep and the code mode host. It defaults to the running CIB
binary. The diagnostic reads local metadata without running the supplied
executable or migrating a home directory. Launcher overrides come from the
current environment. A missing or invalid manifest version appears as null.

The generated POSIX adapter uses UTF-8 paths, Unix timestamps in signed
nanoseconds and a startup snapshot passed to consumers. It recognizes
standalone releases, macOS bundles, Homebrew and package-manager shims.
`make install-parity` compares 154 reports with the original Rust source
using temporary packages, including symlinks and malformed manifests.

## Inspect paths locally

`cib path` runs offline without an API key or agent backend. Native
filesystem operations use the generated POSIX path library.

| Command | Behavior |
| --- | --- |
| `cib path resolve PATH [BASE]` | Expand a leading tilde and normalize against an absolute base or the working directory. |
| `cib path literal PATH BASE` | Join without tilde expansion. |
| `cib path checked PATH` | Reject relative paths after home expansion. |
| `cib path canonical PATH` | Follow symlinks in the normalized path and require an existing target. |
| `cib path logical PATH` | Preserve user symlinks and allow missing leaves. |
| `cib path existing PATH` | Preserve user symlinks and require an existing target. |
| `cib path aliases PATH` | Resolve only a top-level alias such as macOS /tmp. |
| `cib path link ENV_URI` | Inspect an environment file reference and report its owner kind, owner and canonical file URI as JSON. |
| `cib path join-uri BASE_URI NATIVE_PATH` | Resolve a path using the base file URI’s POSIX or Windows grammar. |
| `cib path descendant BASE_URI NATIVE_PATH` | Require relative input and check lexical containment after normalization. |

For example, `cib path link 'env://ENV731/d:/code'` returns
`{"kind":"alias","owner":"env731","path":"file:///D:/code"}`.
Only the originating session can resolve the alias. Inspection opens no
file, contacts no host and grants no access. The reader applies the target's
path grammar, including Windows device and UNC share restrictions. Saved
registered links can preserve Unix bytes such as `%FF`. Chat aliases
require a UTF-8 path.

`make path-links-parity` compares 10,313 cases with the Rust crate, including
every escaped byte in four contexts, native joins, config paths and legacy
rendering. The generated package checks saved links separately from file
reader acceptance. For example, `cib path join-uri file://server/share/d ../../x`
returns `file://server/share/x`. The share is the root. Lexical containment
does not check symlinks.

These commands report paths. They do not authorize file access. The file
tool continues to reject symlinks at the selected file. The adapter uses
UTF-8 POSIX paths, HOME for tilde expansion and explicit JSON decoding
guards. Windows filesystem behavior, raw non-UTF-8 names and the account
database fallback when HOME is missing are outside this implementation.

`make path-parity` compares 7,882 results with Rust, including real files,
missing children, symlink cycles and dangling links. It also compares the
JSON schema and TypeScript declaration. `make test` checks the CLI with
the backend unavailable and a deleted working directory.

The generated POSIX path library handles bounded reads for file tools,
plugin metadata and saved chats. Session writes replace the transcript
atomically through a sibling file created with mode 0600 inside the
existing private session directory. The session path still rejects final
symlinks. The separate symlink-chain resolver tracks visited paths and
falls back to the original write path on cycles.

`make path-utils-parity` compares 38 cases, the trusted executable search
path and nine write attempts with Codex. It uses temporary fixtures,
including a writerless FIFO, 64 linked symlinks, a fake executable on
PATH and an existing destination directory. The write-only replacement
probe explicitly declares the libc `open` symbol. The CLI uses the
filesystem service for bounded reads and atomic writes.

## Replay a saved extension item

`cib extension-item` reads one JSON envelope from stdin (up to 16 MiB) and
writes its persisted form. This runs offline. It never executes the event,
opens an image or resolves a saved path against the current directory.

```sh
echo '{"kind":"clock.sleep","id":"timer","durationMs":500}' | cib extension-item
```

The generated library accepts `clock.sleep`, `web.search` and
`image_gen.generation`. It keeps opaque search results and image metadata,
omits internal request IDs and rejects unknown extension kinds. For an image
with both a valid file ID and inline data the file ID wins.

`make extension-parity` compares 1,640 replay cases with the Rust crate.
It checks event IDs, JSON values, rejected inputs and eight TypeScript
and JSON Schema contracts. The compiler embeds the derive output for the
checked declarations. This command handles individual events. Full session
replay still depends on the Rust agent.

## Remove duplicate MCP output

Pipe one serialized UTF-8 MCP tool result (up to 8 MiB) into
`cib mcp-compact`. It removes `content` only for a single plain text block
that duplicates non-null `structuredContent`. Errors, extra annotations,
ambiguous envelope keys and unequal JSON pass through unchanged. This
offline filter runs separately from the agent.

`make prompt-tokens` measures a synthetic 100-file result with tiktoken
0.14.0 and o200k_base. Removing its duplicate text reduces the serialized
result from 2,524 to 1,208 tokens (52%). This excludes API framing.
`make json-equality-parity` replays the Rust package tests and boundary cases
in both directions, including signed zero, large decimals and deep arrays.

## Native requests

CIB uses the system libcurl library in-process by default. A C adapter
drives the multi interface in polls of up to 50 ms. Blood owns the request
bytes, authorization checks, body limits and streaming parser. Each
transfer gets fresh headers and a new easy handle. After a fully consumed
2xx response, the native driver can retain one idle connection for the
same URL, identical normalized CA bytes and the same proxy environment
fingerprint. The driver stores only the SHA-256 fingerprint of the eight
upper/lower case proxy variables. libcurl checks route compatibility
and limits reuse to 30 seconds idle and 120 seconds of connection age.
Managed requests bypass the cache. Set `CIB_HTTP_REUSE=0` to disable reuse.
On macOS, the driver also compares separate user, admin and system trust
snapshots from Security.framework. A missing trust domain counts as empty.
Any other read failure discards the idle connection and prevents caching
the new one. Snapshots stay in memory and are released with the session.

For default trust, the translated factory rules reject partial macOS
proxy overrides and require a successful manual-proxy check if neither
proxy is set. A scoped worker collects platform settings once per request,
even for cache hits. The driver compares that snapshot before reusing a
connection, without a second Security.framework read. Domains over 16 MiB
disable sharing. Windows requires explicit HTTP, HTTPS and bypass values.
Explicit CA bundles use the CLI's separate byte-keyed connection cache.
That cache also checks macOS platform trust because libcurl can use
native roots alongside the supplied bundle. `make proxy-parity` compares
19,683 default pool decisions with Rust and tests trust changes and
read failures with synthetic macOS data.
A pre-request callback rejects a second send if libcurl reconnects after
a dropped reply. Credentials and prompts stay out
of process arguments. The default path works with an empty executable
search path. Set `CIB_HTTP_TRANSPORT=curl` to use the curl 8.3+ executable
instead, or `CIB_HTTP_TRANSPORT=native` to select the default explicitly.
CIB does not switch transports or resend a POST after an error.

Run `python3 tools/transport_bench.py ./cib` with Python 3.11+, OpenSSL
and curl 8.3+ to compare all three configurations. The [Apple Silicon release measurements](benchmarks/macos-arm64-transport.json)
are medians of nine alternating runs per mode after one warm-up. The
loopback HTTPS fixture used synthetic input and compared request body
hashes across every run. It also checked for duplicate authorization headers,
cookie carryover and the expected number of CONNECT tunnels. Timings
include process startup, TLS and local
response handling. They exclude model inference and internet latency.

| Workload | Native | Native, reuse disabled | curl executable |
| --- | ---: | ---: | ---: |
| Short exec | 6.92 ms | 6.94 ms | 18.99 ms |
| 2 MiB exec | 33.91 ms | 34.05 ms | 47.66 ms |
| Eight chat turns | 8.38 ms | 14.54 ms | 117.84 ms |

On Apple Silicon build `878ebe4`, eight turns used one TLS tunnel instead
of eight and took 42.4% less time than the same native build with reuse
disabled. The single-request cases cannot benefit from reuse.

Use `cib exec --plan --stream "Plan the migration"` to request a text-only
plan using the compiled collaboration template. Omit `--stream` for a
buffered response. The display strips hidden citations before interpreting
standalone plan tags. Raw responses preserve the original payload. Plan
mode cannot be combined with `--file`. The combined assistant parser is
checked against Rust at 854 split points in plain and plan modes.

For scripts, `cib exec --json -o answer.txt "Explain this"` emits JSONL
on stdout. A native run emits `thread.started` and `turn.started`, then
an `item.completed` agent message and `turn.completed` with usage, or
`turn.failed` after a request failure. Validation errors can occur before
the first event. Thread IDs are ephemeral, not saved sessions. File-tool
turns total usage across requests and omit intermediate tool events.

`-o` / `--output-last-message` atomically writes the final visible text
without an added newline. The parent directory must exist. Failed turns
leave previous output intact. Neither this option nor `--json` combines
with `--stream` or `--raw-response`.

Use `cib exec --stream` to print text as it arrives. A missing completion event returns a failure status even after partial output. Run `cib exec -m MODEL "Explain recursion"` or `cib chat -m MODEL` with OPENAI_API_KEY. These commands send text to the OpenAI Responses API and may incur charges. Use `/plan` and `/default` to switch collaboration modes for the current chat process. The built-in templates are loaded independently of saved turns. Use `/compact` in chat to summarize prior turns while retaining the initial prompt. A failed summary leaves history unchanged. By default, chat keeps history in memory. To save and resume a native conversation, use `cib chat --session DIR` with a dedicated private directory. The CLI creates it with mode 0700 and writes plaintext JSON after each turn. Reopen with the same directory to resume. One process can use a session at a time. /clear resets saved turns. This format is separate from Rust Codex rollouts. Plain text output strips terminal controls and Codex memory citation tags, including across streamed chunks. Use `cib exec --raw-response` for JSON. Run `cib agent exec` for Rust agent behavior.

Native requests default to `https://api.openai.com/v1/responses`. To select
a regional API host, set `CIB_OPENAI_REGION` to one of `ae`, `au`, `ca`,
`eu`, `gb`, `in`, `jp`, `kr`, `sg` or `us`. For example, `eu` selects
`https://eu.api.openai.com/v1/responses`. An empty value restores the
default. CIB checks the selected host against the generated Rust allowlist
before opening a connection. Unknown codes and arbitrary URLs stop the request.
This setting affects native exec, chat and edit. Availability depends on the
account and deployment. Tests use a mock transport and a loopback server.

### Application network restrictions

Native requests can read a saved `configRequirements/read` result. Set
`CIB_CONFIG_REQUIREMENTS_FILE` to a regular UTF-8 JSON file up to 1 MiB.
Use the result object without a JSON-RPC wrapper. For example, this file
permits the default host and excludes the regional hosts.

```json
{"requirements":{"application":{"network":{"enabled":true,"domains":{"api.openai.com":"allow"}}}}}
```

CIB intersects the snapshot with the selected trusted destination. Enabled
rules permit exact host names only. An explicit null at any level or a
disabled rule keeps the local restrictions. Missing fields, invalid input,
a missing file or a final symlink block the request. Leaving the variable
unset preserves the existing endpoint checks. This setting affects native
HTTP calls, including file-tool follow-ups. It does not govern shell commands
or the Rust agent.

CIB checks the file before sending, before displaying each stream chunk and
after the exchange. While a request is running, a watcher checks for changes
every 50 ms. An observed denial or unreadable file revokes the permit,
stops the native transfer or terminates the compatibility subprocess. A later
allow cannot revive that request. A transient change between samples can go
unobserved. Bytes already sent or displayed cannot be recalled. CIB does
not yet subscribe to live account or app-server changes.

`python3 tests/network_live.py` exercises stalled uploads, headers, bodies,
event streams, shutdown after stdout closes, revocation before the first
delta and an equivalent policy update. It uses a local curl substitute.
`python3 tools/native_transport.py ./cib` checks the default transport
through a loopback HTTPS tunnel with no executable on PATH. It tests
revocation during upload, headers, body and SSE delivery, plus a large
response, a split UTF-8 scalar, trailers and an untrusted certificate.
It replaces the CA file between turns and verifies that the next handshake
fails before a second POST. It also drops a reply after receiving a POST
and checks that no duplicate request arrives.

`make network-parity` runs the six Rust policy tests and compares 3,960
sequences covering 104,280 transitions. These include permission changes,
stale publications, revocation, unavailable policies, and TUI server rules.
Blood tests exercise concurrent cancellation, credential binding and
shutdown of change subscribers.

### Endpoint diagnostics

Run `cib provider endpoint https://eu.api.openai.com/v1` offline to see
the destination classification and both URL validation results. The general
validator allows loopback HTTP. The HTTPS validator excludes userinfo and
fragments but accepts third-party HTTPS URLs. Neither result alone authorizes
API key transmission. The diagnostic never prints the supplied URL.
Use synthetic values because shell history may retain command arguments.

`make endpoint-parity` compares classification, canonical URLs, errors and
combined HTTPS checks for 1,247 cases with Rust. It includes malformed
Punycode, IPv4 shorthand, IPv6 loopback, ports and trailing dots. Blood's
IDNA support has limitations for bidirectional and contextual characters.
Regional routing constructs only exact ASCII API hosts from two-letter codes.

Native API-key requests accept only a final 2xx status. CIB reads the
HTTP status before decoding JSON or printing a streaming delta. It skips
interim responses, excludes proxy CONNECT headers and limits the combined
response headers to 256 KiB. Redirects fail without following the Location
or displaying the response body. The fixed endpoint policy also applies
to raw JSON, edits, file tools and chat.

`make redirect-parity` compares the generated Blood helpers against the
Rust reqwest implementation in 1,332 observations. It checks relative URL
resolution, body replay, HTTP method changes, timeout and version retention,
sensitive duplicate headers and referrers across origins. The helpers
support building a subsequent request for the route-aware client. The native
API-key transport only uses the status classification and refuses that hop.
`make header-parity` exercises all five redirect statuses with both transports
and checks for extra requests and leaked response bodies.

Native requests cap each response body at 16 MiB. libcurl checks the declared
length and the Blood reader counts received bytes before buffering or
decoding a chunk. Streamed text already displayed can remain visible if
later bytes exceed the limit, including bytes after a completion event.
Check the exit status before treating a stream as successful.

`make response-limit-parity` runs the original Rust stream and collector
against deterministic chunks. It checks the generated Blood budget for
3,900 combinations of declared lengths, per-request limits and chunk sizes.
The CLI tests also exercise the 16 MiB boundary with a transport that ignores
curl's limit. The loopback tests exercise both transports on oversized responses
with both Content-Length and chunked encoding.

### Custom certificate authorities

For native requests, `CODEX_CA_CERTIFICATE` selects a PEM file, falling
back to `SSL_CERT_FILE` when unset or empty. A selected file must be a
regular file of at most 16 MiB. Symlinks to regular files are allowed.
A read or parse error stops the request. Use only trusted CA files.
CIB extracts certificate blocks and removes auxiliary metadata from
OpenSSL trusted certificates. Other sections, including CRLs, are omitted.
The generated parser checks framing and lengths. libcurl handles X.509
validation and hostname verification.

The native driver uses `CURLSSLOPT_NATIVE_CA` and copies the normalized
roots into `CURLOPT_CAINFO_BLOB`. A selected bundle requires support for
that option. Only the executable transport stages a private file, removed
after completion or error. The underlying curl TLS backend
determines how native roots and environment settings are combined.
With neither variable set, curl retains its default trust configuration.

`make ca-parity` compares 917 PEM and DER fixtures and 60 environment
combinations with the original Rust functions. It then runs 26 local TLS
checks with synthetic credentials and temporary OpenSSL certificates.
They cover buffered and streamed requests, a wrong root, a hostname
mismatch, file errors and cleanup. No system trust settings are changed.

`make ca-bench` compares borrowing each line with splitting the entire
input. The M4 results below are medians from nine runs after warm-up,
alternating order and verifying identical output. Both probes use
optimization level 3 and thin LTO. Times include process launch and
file I/O. They exclude TLS and other CLI work.

| Synthetic PEM input | Split time | Borrowed time | Split peak RSS | Borrowed peak RSS |
|---|---:|---:|---:|---:|
| 224 blocks, 323,456 bytes | 5.33 ms | 5.07 ms | 3.66 MiB | 3.42 MiB |
| Same plus 1,048,576 blank lines | 10.66 ms | 7.37 ms | 31.34 MiB | 5.44 MiB |

### Route-aware TLS fallback

The generated Blood policy allows one rustls retry after a recognized native
TLS protocol negotiation failure on a replayable HTTPS request. Timeouts
and certificate or hostname errors block fallback. The cache holds up to
16 destination and route combinations. A successful connection can share
a transport with other destinations using that route. Each destination
must qualify separately. Blood evicts the oldest destination when full.

Use `Pool.send_with_fallback` with `Policy.fallback` enabled and a factory
that supports `BuildMode.RustlsResolved`. The classifier supplies the
underlying transport error chain, excluding the top-level URL. Retry uses
the existing permit, route and remaining deadline. Late or revoked
replies do not establish an origin preference. `Pool.send_authorized`
doesn't classify failures or initiate a retry.

Run `make tls-parity` with cached Cargo dependencies. It runs the upstream
Rust cache and classifier tests with a local client factory, checks 26
message cases in Blood and starts a temporary server on 127.0.0.1 with
an in-memory certificate. The server rejects the first native handshake.
Blood decides whether to replay and which client to reuse. The test's
Rust harness performs both TLS transports and checks the received bodies
and the private request's 307 response. Live CIB API requests use
libcurl by default and have no automatic TLS retry.

### Request headers

Native requests honor `OPENAI_ORGANIZATION` and `OPENAI_PROJECT` when
set. They can change which organization or project receives usage.
Blood supplies the validated values directly to libcurl. In compatibility
mode the executable expands environment variables into HTTP headers. The generated provider resolver skips blank and malformed
selectors. A malformed API key stops the request before network I/O.
Unset both selectors to use the API key's defaults.

`make header-parity` checks the resolver against the Rust provider method
and the locked HTTP crate. The generated response header map preserves
duplicate and binary values for forwarding. Its diagnostic summary omits
unreadable, empty and sensitive IDs. The CLI reads the first value of each
preferred ID from response headers. The parity suite runs the Rust
header map tests, compares 1,299 cases including each possible byte with
both sensitivity settings, and sends 32 synthetic requests per transport
to temporary loopback servers. It uses no account credentials. The
test requires curl 8.3+ and cached Rust dependencies. It checks 401, 403,
429, 500 and 503 in both buffered and streaming modes.

On HTTP errors, both transports supply the final status code separately
from the header JSON. For example, a rate limit can display `(HTTP 429)`
alongside the curl exit code. The generated `http_errors.blood` types
preserve retry advice and distinguish connection failures, timeouts and
other network failures. The CLI maps curl codes to these categories and
omits raw diagnostics, URLs and response bodies. This mapping cannot
reconstruct a reqwest error chain. Buffered and streamed requests can
show a request ID of up to 128 ASCII letters, digits,
dots, underscores or hyphens. The diagnostic omits IDs containing the API
key. libcurl suppresses HTTP error bodies before the event decoder sees them.

CIB prints valid `Retry-After` advice on HTTP failures and reads header
objects on failed Responses events and overload notifications. The wait
rounds up to whole seconds. The CLI never resends a POST on this advice.
An expired deadline displays zero. A missing or malformed value produces
no hint. CIB does not extract delays from free-form error messages.

`make retry-parity` compares the checked-in generated parser with
`http-client/src/retry_after.rs` and passes each result through the
`TransportError::retry_after` accessor from `http-client/src/error.rs`.
The test uses the locked http, httpdate, thiserror and Tokio versions. It fixes the Rust wall-clock sample, pauses Tokio time and advances
it by 2.75 seconds. The 1,082 cases compare both original and remaining
delays with Blood, including all three HTTP date formats and invalid input.
The complete HTTP client package remains untranslated.

Pass `--usage` to print the API's token counts on stderr for text, streamed or raw responses. The compiler generates selected JSON fields from Codex's event, function call and usage types.

### Image inputs

`cib exec -i first.png --image second.jpg "Compare these screenshots"`
sends images to the configured API alongside the text prompt. Supply up
to 16 paths with repeated flags or a comma-separated list. Use a model
that accepts images. Streaming, plan mode and a prompt from stdin work.
The file-reading tool cannot be combined with images.

CIB reads regular PNG and JPEG files without following a final symlink.
The limits are 16 MiB total input, 16,777,216 pixels per image and 16 MiB
total for encoded URLs. CIB fits each image within 2048 × 2048 pixels
without enlarging it, then re-encodes the pixels. Paths and container
metadata stay local. Visible content is sent. JPEG re-encoding is lossy
and EXIF orientation is not applied. The native implementation uses
Blood's image codecs and can produce different pixels from the Rust CLI.

Multi-image requests use the translated `codex-utils-cache` package.
The client hashes the bytes it actually reads with BLAKE3. Identical inputs
reuse a prepared URL within that request. Every occurrence still counts
against both limits and appears in the same position on the wire. The
single-image path skips hashing and cache allocation. The cache is discarded
after preparation, so changing a file between calls cannot return a stale URL.

`make cache-parity` runs the original Rust cache tests and compares 32,768
operations across four capacities inside and outside a Tokio runtime, plus
ten content digests. Native Blood tests also cover same-key contention,
eviction during initialization, lifetime after removal, and negative results.
The Blood package uses an explicit runtime argument at each call. It does
not require the Tokio library.

The generated `codex-attachment-store` provides inline uploads, opaque
reference retention, metadata and redacted diagnostic output.
`make attachment-parity` runs five original Rust tests and compares 393
wire and debug cases. The inline store cannot download external files.

### File inputs

The local `read_file` tool accepts the default function namespace only
(absent, null, empty or `functions`). A foreign namespace, a non-string
namespace other than null, or duplicate call fields invalidate the response.

`cib exec --file path/to/source.rs "Explain the error handling"` lets the model request lines from a UTF-8 file. Repeat `--file` to select up to 16 files totaling at most 1 MiB. The client snapshots the files before any API request. It sends line counts and requested ranges using file numbers in argument order. Local paths stay out of the tool catalog. The model can read all supplied contents over multiple calls. Only use files you can share. This mode makes up to eight API requests and accepts plain output. Reads that add no new lines get corrective feedback. After two such reads the final request disables tools. No shell or write tool is exposed.

Partially overlapping reads return only unseen lines with original numbers.
Once all selected lines have been returned, the next request requires an
answer. In the full-read retry fixture this takes two requests instead of
four (one read instead of three). Partial reads retain the recovery budget.
Run `uv run --script tools/file_tokens.py` after building CIB to replay three
overlapping 100-line windows against the native CLI with a mock transport.
On the initial fixture this reduced tool output from 4,558 to 3,026
`o200k_base` tokens (33.6%). This is not a whole-session saving and does
not apply to the separate Rust agent's shell output.

Offline commands include `cib truncate bytes 16 "some long output here"`, `cib elapsed 61000`, `cib provider host chatgpt.com`, `cib provider ollama http://localhost:11434/v1` and `cib provider key-marker`. The marker check examines an environment variable locally and only reports whether a prefix is present. It cannot authenticate a key.

## Apply a local patch

```sh
cib apply-patch --check < change.patch
cib apply-patch < change.patch
```

The native command reads a Codex patch from stdin. It supports Add File,
Delete File, Update File and Move to, including sequential changes to the
same file. Run it in a trusted, stable working directory. Review the patch
before applying it. The command uses no model, shell or Rust agent.
`--check` evaluates changes in memory without creating directories or
writing files. It cannot guarantee that later writes will succeed.

The generated Blood parser accepts complete patches and streaming deltas.
Patch planning and text replacement run in Blood. A POSIX C adapter opens
each directory component without following links, compares original bytes
again before replacement or deletion, and publishes new contents via a
temporary sibling. Writes precede deletions. **The batch is not atomic.**
A write failure can leave earlier edits or newly created directories in
place. Avoid concurrent writers. File ownership, ACLs and extended attributes
are not copied. New files default to mode 0600.

Use relative paths without empty, dot, parent or `.git` components. The
command rejects environment selection, links, special files, non-UTF-8
input, NUL bytes, occupied add or move destinations and conflicting paths.
Limits are 256 hunks, 8 MiB per patch or file and 64 MiB of cumulative
source and candidate text. The interactive coding agent still delegates
tool execution to Rust.

## Edit selected files in place

```sh
cib edit --write-file src/a.rs --write-file tests/a.rs "Fix the edge case and update the test"
```

This opt-in form sends the instruction and the full contents of up to eight
existing text files (1 MiB combined) to the model. Each file gets a numbered
label in selection order. CIB omits the filesystem paths from the request.
The model can update each label once per response. CIB rejects unknown
labels, duplicate headers, additions, deletions, moves and unmatched edits.
It allows one retry and discards all changes from the failed attempt.
The retry omits empty patch envelopes and failed replies over 4 KiB.
Counting only the additional message content with tiktoken 0.14.0
(`o200k_base`), an empty envelope costs 21 instead of 26 tokens.
The deliberately malformed 150 KB fixture (`bad` repeated 50,000 times)
costs 18 instead of 50,019. These exclude the original source, message
framing and model output; they are not whole-request savings.
It checks the selected files against the original snapshots before writing.

**Valid edits are written immediately.** The local patch command's path
restrictions and partial write caveat apply. Review the resulting diff and
run tests. Use the stdin form below to review a candidate before writing.
`cib exec --file` remains read-only.

## Single-file editing

```sh
cib edit "Rename the local variable total to subtotal" < original.py > candidate.py
cib patch-preview "$(cat change.patch)" < original.py > candidate.py
```

Always choose a different output path. Shell redirection truncates the destination before cib starts. The edit command sends the input to the model, checks its patch in memory and allows one retry with feedback. The preview command runs offline. Both accept a single Update File operation. They never use model-provided paths for filesystem access. Review the candidate before replacing your original.

Run `make preview-parity` to compare 84 updates against the Rust streaming
parser and file update code. The cases cover interleaved appends and
replacements, missing final newlines, mixed line endings and rejected chunks.

Use `cib config-fields agents` to list legacy config keys and `cib connector "GitHub PRs"` to see the normalized plugin slug and name.

## Apple Silicon release measurements

### Repeated image preparation

The [image cache benchmark](benchmarks/macos-arm64-image-cache.json)
compared arm64 release builds 4a66519 and 0a15a75 on an Apple M4. Each
scenario used one warmup and five timed runs per binary in alternating
order. The CLI processed 1536 × 1024 synthetic PNGs and sent each request
to a local curl substitute. Every request body matched byte for byte
between builds. Times include startup, file reads, image processing,
serialization and the local substitute. They exclude network and model time.

| Images per request | Before, median | With cache, median |
| --- | ---: | ---: |
| One | 23.04 ms | 23.03 ms |
| Four different | 39.29 ms | 38.98 ms |
| Four identical | 38.77 ms | 22.33 ms |

Four copies of the same image took 42.4% less time in this fixture. The
differences for one or four distinct images were small relative to run
variation. The optimization preserves the number of images sent, so it
does not reduce model input tokens. Reproduce with
`python3 tools/image_cache_bench.py /path/to/before/cib /path/to/after/cib`.

With native image input, a single M4 release run produced a 2,587,360-byte
binary. A clean build took 9.43 s with 1,044 MiB peak RSS. An unchanged
build took 112 ms and changing the help text took 1.27 s. Dependency
fetching happened before timing. Calling just the PNG and JPEG decoders
reduced executable size by 281,072 bytes compared with the initial
image-enabled build using the general decoder. The [two individual samples](benchmarks/macos-arm64-image-input.json)
do not establish a timing advantage or measure the full Rust agent.

### Earlier text-only build

The partial Blood CLI at `eeb1834` produced a 1,628,144-byte arm64
executable (1.55 MiB) on an Apple M4. These medians cover five isolated
builds with Blood 0.0.24, optimization level 3 and thin LTO.

| Operation | Time | Peak RSS |
| --- | ---: | ---: |
| Clean build | 7.03 s | 918 MiB |
| Rebuild after changing help text | 1.17 s | 376 MiB |
| Unchanged rebuild | 86 ms | 21 MiB |
| Check after release build | 1.57 s | 764 MiB |

Launching the executable and running `cib tokens "Hello, world!"` took
3.32 ms including process startup. The [five samples](benchmarks/macos-arm64-release-eeb1834.json)
exclude the Rust agent, model requests and translation. The
[older release samples](benchmarks/macos-arm64-release.json) cover revision
`ec33c1e`. Machine load and package contents differ, so these figures
cannot establish a speedup for a complete migration.

## Historical build speed and footprint

The native `cib` executable came in under 550 KiB on both machines. These measurements cover the Blood CLI and its 34 translated functions at revision `78bab5a`. They exclude Rust-to-Blood regeneration, the separate Rust agent backend and any model requests.

| Median of five runs | Apple M4 · macOS 27.0.1 | Xeon E5-2697 v4 · Ubuntu 24.04 |
| --- | ---: | ---: |
| Clean build | 1.29 s | 3.20 s |
| Rebuild after a one-line edit | 572 ms | 1.52 s |
| Rebuild with no changes | 62 ms | 58 ms |
| Warm `blood check` | 165 ms | 676 ms |
| Clean build peak RSS | 424 MiB | 322 MiB |
| Edited rebuild peak RSS | 173 MiB | 221 MiB |
| Executable on disk | 428 KiB | 542 KiB |
| Launch and run `cib tokens "Hello, world!"` | 3.83 ms | 1.74 ms |

Run `make bench` on macOS or Linux with Python 3.9+ to print JSON. Each trial copies the package to a temporary directory with an empty Blood cache, fetches locked dependencies before timing, disables the compiler daemon and runs Blood 0.0.24 with default build settings. The OS file cache stays warm. The harness invokes `blood build -o cib` directly even for unchanged builds. It then changes a help string and checks the rebuilt binary for that change.

Times include process launch. Peak resident memory comes from the OS via `wait4` and does not sum simultaneous processes. Timing depends on machine load. See the raw samples for [macOS arm64](benchmarks/macos-arm64.json) and [Linux x86-64](benchmarks/linux-x86_64.json).

## Build

Install a C compiler and libcurl development headers and library (7.85+
with HTTPS and asynchronous DNS). The macOS build uses the system SDK.
On Linux, install your distribution's libcurl development package.
The test fixtures also use OpenSSL and Python.

On Apple Silicon, `make apple-release` builds an arm64 executable at optimization
level 3 with thin LTO. The target checks the new binary before replacing `cib`.
Run `python3 tools/bench.py --apple-release` for isolated clean, unchanged and
edited builds using those flags. The samples measure this Blood package only.
`cib agent` still launches the separately installed Rust agent.

Install [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24) and put `blood` on PATH. The generated source and test vectors are checked in. The first build fetches the Blood image package pinned in `package.lock`. Building the CLI itself needs neither Rust nor a Codex checkout.

```sh
blood pkg fetch
blood check
blood test
blood build -o cib
./cib --help
./cib tokens 'Hello, world!'
./cib inspect 'Hello, world!'
./cib budget 8192
./cib estimate 1024
./cib defaults --all
```

`tokens` uses Codex's UTF-8 byte approximation. `budget` gives a byte limit and a split token budget. `estimate` applies multiple length heuristics to the same integer. `inspect` reports text size and the highlighting threshold. `defaults` shows compiled values, independent of user configuration.

## Agent mode

```sh
./cib agent --version
CIB_CODEX=/absolute/path/to/codex ./cib agent --help
./cib agent resume --last
./cib "Explain the current project"
```

The default backend name is `codex-infinity`. Use `CIB_CODEX` for one trusted executable path without flags. The CLI passes arguments directly and inherits the terminal and environment. It does not add approval or sandbox flags. Only `cib agent` uses this backend. Unsupported registered commands return an error rather than starting another executable. Normal agent requests may use network access and incur charges. CIB checks the resolved backend file identity to reject direct recursion through an alias. Avoid wrappers that indirectly invoke cib again.

Run `python3 tests/standalone.py` after fetching the locked Blood packages
to check a source-only build with a restricted tool PATH. It uses Blood,
the platform C toolchain and libcurl, not Cargo, rustc or rust2blood.

## Regenerate from trusted source

For the 30 functions in `generated.blood`, use `make check-core` to compare
the checked-in bytes or `make generate-core` to update them. These targets
require Python, Blood and the source trees, but no Cargo or Rust compiler.
They build the [Blood bootstrap compiler](https://github.com/lee101/rust2blood/tree/main/bootstrap)
at `R2B_BOOTSTRAP` (default `../rust2blood/bootstrap`). Set `CODEX_RS` to
the Rust source directory. Full regeneration also uses this compiler
for the core fragment, but still needs the Rust translator for libraries,
including the four string helpers in `port.tsv`.

Use Python 3.11+, a 64-bit Rust toolchain and Blood 0.0.24. For exact
regeneration use Rust nightly-2026-11-08: Rust's Unicode debug escape
tables affect the cached string and execution policy sources. The
[compiler](https://github.com/lee101/rust2blood) and
[Codex Infinity](https://github.com/lee101/codex-infinity) are separate repositories.
From a fresh checkout of this project, fetch the matching revisions into
empty sibling directories. The Codex revision includes the Rust source for
the 30 continuation prompts.

```sh
git clone https://github.com/lee101/rust2blood.git ../rust2blood
git -C ../rust2blood checkout --detach eb105eac18d35746a5ccfe125723be0c6f073975
git clone --filter=blob:none https://github.com/lee101/codex-infinity.git ../codex-infinity
git -C ../codex-infinity checkout --detach d4f8414efa2653d7976e0537cb85b5cf4fedd408
export RUSTUP_TOOLCHAIN=nightly-2026-11-08
cargo build --locked --release --manifest-path ../rust2blood/Cargo.toml
make generate
make idea-parity check test
blood lint
```

Override `CODEX_RS` and `RUST2BLOOD` for other layouts. `make generate` translates selected functions from `port.tsv` into `generated.blood` and the string helpers into `crates/codex_utils_string/`. It also compiles and **executes** the original selected Rust functions with rustc to produce 116 reference cases in `parity.blood`. Only regenerate from trusted sources. The fixture extractor assumes the reviewed functions retain their source layout. Review diffs before refreshing expected results.

Run `make coverage` to check all tracked Rust files. The local .migration directory contains inventory counts, generated data declarations, whole-file candidates and per-file diagnostics. On the reference checkout fourteen files with functions translate completely out of 6,829 Rust files including tests. The 5,052 separate data declarations have passed type checking only. They exclude serialization and methods. Test fixtures additionally exercise UTF-8 truncation, elapsed time, routing and a hand-written Blood port of terminal sanitization against Rust. Blood is pre-alpha.

## License

Apache-2.0. See LICENSE and NOTICE for attribution.

### Independent function checks

Run `make differential` only on trusted source. It compiles and executes extracted Rust functions to create expected outputs, then checks and runs a separate Blood test package. The reference checkout yielded 237 functions with their same-file dependencies and 1,167 passing sample comparisons from 41,278 file-level functions. This includes tests and overlaps the whole-file scan. These functions are test candidates and are not automatically linked into the CLI. Generated results are saved under `.migration/`.

### Fuzzy matching

`cib fuzzy is İstanbul` prints the match score and zero-based original character positions. A missing match returns exit code 1. `cib fold TEXT` prints the case-folded text. The compiler translates the two public functions of codex-utils-fuzzy-match. The private fold_char function uses a generated Unicode table instead of a runtime Rust dependency. This extra module requires an explicit binding and is tracked separately from automatic module candidates.

Regeneration needs Python 3.10+, Cargo and the pinned Nucleo dependency in tools/fuzzy/Cargo.lock. Run `make check-fold` to compare all Unicode scalars in a compiled Blood probe with the original Rust implementation. The reference build uses rustup toolchain 1.99.1 so both hosts use the same Unicode data.

### Tool output and wire formats

`cib truncate stream N` reads binary stdin in chunks. It retains at most N input bytes divided between the beginning and end. When bytes are dropped it inserts the original Codex omission notice outside that budget. Retained ranges can split UTF-8. Use the text-oriented truncation modes when valid UTF-8 is required.

`make wire-parity` compiles Serde reference declarations from the trusted source checkout and compares JSON round trips in an isolated Blood package. On the reference checkout, 1,179 records and enums passed 2,974 sample comparisons, including two test-only types. These checks can overlap the shape inventory.

`make wire-check` also checks the published codecs for drift and compiles a separate consumer against all 61 packages. The consumer compares 2,970 examples with Rust. Run `make wire-packages` to regenerate the files after updating the translator or reference checkout. Both targets depend on the `wire-catalog` command in the [pinned translator](PORTS.md). Only use trusted Rust sources.

The inbound server uses generated InitializeParams, InitializeCapabilities and GetAccountParams decoders. The file tool uses the generated transparent ToolCallId wrapper to track calls.

### Experimental app-server transport

`cib app-server` (also `cib app-server --native`) reads newline-delimited JSON on stdin, up to 8 MiB
per request. It implements initialize, initialized, account/read, server/diagnostics and
getAuthStatus. Account status reports local OPENAI_API_KEY presence only.
No token export, refresh, persisted auth or model requests are used.
The generated method table recognizes 200 requests, with unsupported calls
returning -32601. Use `cib app-server` for the existing Rust server.

On Linux and macOS, `cib app-server --native --unix-once PRIVATE_DIR`
serves the same newline protocol for one connection on
`PRIVATE_DIR/cib.sock`. Supply an absolute path without a trailing slash
to an existing directory you control, owned by your effective UID with
mode 0700. Use a trusted parent directory. CIB refuses to change the
directory mode or remove a pre-existing socket. It verifies the peer UID
before processing requests. Closing the client ends the session. On normal
exit CIB checks the socket's device and inode before removing it. An
interrupted server may leave a stale socket. No TCP port is opened.

`python3 tools/uds_consumer.py blood` tests the generated library separately,
including nonblocking readiness, half-close, long symlink fallback and
directory checks. `python3 tests/unix_server.py` exercises the native server,
including the request size limit and cleanup after a path replacement.

`make method-parity` checks isolated inherent methods on local unit enums.
It generates Rust reference values for each variant in a trusted checkout.
The patch preview uses the generated LineEnding.as_str method directly.
The reference checkout passed 819 comparisons on 114 methods. These
checks run separately from the CLI.

`make target-modules` checks translated module candidates for release
configurations from rustc for Apple Silicon and x86-64 Linux. These are
source checks using the host Blood compiler. They do not cross-compile.

Use `/model` during chat to inspect the current model and `/model NAME`
to switch it for subsequent turns. Saved sessions remember the selection.
`cib provider originator NAME` prints the Codex model catalog partition.

### Automatic idea follow-ups

`cib chat --auto-next-idea` enables a bounded text-only continuation after
each user prompt. It can send seven additional billable requests per prompt
by default. Set `--auto-next-limit N` from 1 to 24 to change that cap. Use
`--auto-next-limit 3` for a single rank, execute and review cycle. Recovery
requests consume the same budget. Planning mode skips the cycle. Session
files retain completed exchanges and exclude failed requests. Resuming a
saved transcript never sends an automatic request on its own.

Both clients use the same Rust strategy module. Eight searches rank distinct
ideas by impact, confidence, effort and reversibility. Six follow-through
prompts keep priority IDs stable. Four reviews send open items back to
execution. A review ending with `[priorities-verified]` permits another
ranking round. The marker `[auto-next-stop]` ends the current run.
Consecutive matching replies or a third match within nine turns start
recovery. The four recovery stages each have three variations. Four failed
recoveries end the run. Native chat only uses the conversation and supplied
evidence. Use `cib agent --auto-next-idea` with an updated Codex Infinity
backend for actual tools and file changes. Run `make idea-parity` against
the matching Rust checkout to verify the generated prompts and scheduling.

`cib chat --alt-screen` redraws the last twelve messages on a compatible
terminal. Piped input and output use plain text, as do terminals identified as dumb by either TERM or TERM_PROGRAM. Use /quit to restore the
previous screen. Abrupt termination may leave the alternate screen active.

`cib plugin-id manifest ROOT` prints a discovered manifest path as JSON,
or `null`. An Agent Plugins schema under `ROOT/plugin.json` takes precedence
even for an unsupported schema version. Other JSON falls back to
`.codex-plugin`, `.claude-plugin`, then `.cursor-plugin`. A symlink or
nonregular manifest blocks fallback, as does a symlink at a legacy metadata
directory. Use a stable, trusted plugin root; discovery does not authorize
loading the result or guard against concurrent file replacement. Compare
with Rust using `python3 tools/plugin_discovery_parity.py CODEX_RS ./cib`.

`cib plugin-id remote FILE` reads a version-1 remote installation metadata
record and prints its trimmed ID as JSON. The file must be a regular file
up to 16 KiB and the ID must fit in 1024 UTF-8 bytes. `cib plugin-id local KEY`
checks the plugin and marketplace segments using Codex’s validator before returning the local identity as JSON.
Both commands now use the generated `codex-core-plugin-common` package.

`cib plugin-id active DIR` prints the selected version as a JSON string,
or `null` if no eligible directory was found or the directory was unreadable.
It inspects names without running plugin code. The directory `local` wins
over numbered releases. Otherwise, valid semantic versions compare by
version, prerelease and build metadata. Pairs containing a non-version
use lexical order. This mix can produce inconsistent ordering across
three or more names, so mixed sets can depend on sort and directory order.
Symlink entries and files are excluded.

`make plugin-parity` compares 8,471 cases with the Rust package, including
8,281 version pairs, malformed IDs, metadata bounds, FIFOs and symlinks.
Blood reports parse and I/O failures with its own diagnostics.

### Continuation prompt size

Run `make prompt-tokens` with uv, rustc and Blood. This checks Rust/Blood
parity, then counts rendered prompts with tiktoken 0.14.0 and `o200k_base`.
The tokenizer is a comparison proxy. Actual API usage includes request
framing and may use another encoding. No model is called. The first run
downloads tiktoken and the encoding data.

| Local prompts | Before | After |
| --- | ---: | ---: |
| 8 ranking prompts | 671 | 454 |
| 6 execution prompts | 419 | 285 |
| 4 verification prompts | 291 | 216 |
| 12 recoveries | 776 | 576 |
| 8 local steps and 1 review | 582 | 536 |
| All 39, once each | 2,739 | 2,067 |
| Longest individual prompt | 86 | 61 |

The first 30 strategies are compiled into both CLIs. The last nine are
Rust TUI prompts. The [measurements](benchmarks/prompt-tokens.json)
also cover three offline CIB chats. The first follow-up states the full
rules for the run, including scope, permissions and when to stop. Each phase first states its full criteria. Later
turns refer back to those criteria and include the current task, text-only
reminder and stop marker. Recovery prompts retain every retry check. Each request includes
the previous turns unchanged. The replay checks that prefix and matches
each new task to the Rust prompts. If history is truncated, send the full
rules again before continuing.

| Scripted chat | Original | Full rules every turn (c34dd98) | ad18f81 | cc088ff | e2dc4d4 | 9ffed94 | Current |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Priority cycle, 7 requests | 2,082 | 1,670 | 1,212 | 1,122 | 1,095 | 1,056 | 999 |
| Four recoveries, 6 requests | 1,447 | 1,223 | 918 | 858 | 838 | 798 | 786 |
| Maximum 24 follow-ups, 25 requests | Unmeasured | 23,315 | 15,539 | 13,883 | 13,559 | 13,059 | 11,379 |

Totals count each message's content on every request, including prior
scripted replies. Across 24 follow-ups, reusing phase criteria and revising prompts reduced new user text from
983 to 830 tokens and cumulative input by 1,680 tokens (12.9%) compared
with 9ffed94. Against full rules on every turn, cumulative input fell by
51.2%. To replay
the full rules and current versions, build c34dd98 separately, keep Rust revision 9b1ef4f available in the local Git history and run
`uv run --script tools/prompt_tokens.py ../codex-infinity/codex-rs --reference-binary /path/to/old/cib --check`.
These tests measure text size. They cannot establish model quality, cache
discounts, tool traffic or savings on an entire coding session.

`make prompt-tokens` checks the longest prompt, the total across all
strategies, new user text and all three replay totals. `make idea-parity` retains a separate
480-byte safety limit. For `cib agent`, use an updated Infinity backend
and set `CODEX_INFINITY_LOCAL_NEXT=1` with both auto-next flags to skip the
separate continuation-generation request.

### Contextual follow-up generator

The Rust agent now sends only the instructions for the selected mode.
Review guidance appears only on review turns. Scope, stop rules and the
permission boundary apply to every mode. The Blood port renders the same
instructions and user text offline. Native CIB chat uses local strategies
and makes no separate generator request.

[Eight fixtures](benchmarks/generator-tokens.json) cover steps, review,
idea and goal, each with empty or short multilingual history. With identical
examples, paths and transcript data, combined instruction and user text
fell from 2,928 to 1,088 tokens (62.8%). Each request saved 211–240 tokens.
Longer transcripts reduce the percentage saved. These counts exclude the
response schema, model outputs, API framing and cache discounts. They do
not measure task success.

`make prompt-tokens` compares Rust and Blood text and enforces a separate
token limit per fixture. To reproduce the baseline with the historical
Rust commit available, run
`uv run --script tools/generator_tokens.py ../codex-infinity/codex-rs blood --record`.

### File-tool token budgets

`make prompt-tokens` replays the same synthetic 48-item question through
a local curl substitute. Each send counts the tool description, all message
text, function arguments and tool outputs using o200k_base. Structural JSON
and provider framing are excluded. The full question stays in the original
user turn. The last request asks for an answer without quoting it again.

File lengths now appear once in the developer message, in argument order.
The tool still returns file IDs for multiple files and labels each line.
The schema specifies the 200-line limit. Removing the redundant L before
each line number saved one token per line in the 200-line fixture. This
test verifies the source text and numbering before accepting the count.

| Offline file run | c9d92fa | 03b7401 | a246e3c | Current | Reduction from a246e3c |
| --- | ---: | ---: | ---: | ---: | ---: |
| Repeated reads, 4 requests | 1,463 | 1,145 | 1,053 | 1,038 | 1.4% |
| Two files, 8 requests | 3,401 | 2,995 | 2,715 | 2,650 | 2.4% |
| 200 lines, 2 requests | Unmeasured | Unmeasured | 2,472 | 2,272 | 8.1% |

These fixture-specific measurements depend on the question length.
`cib exec --usage --file input.txt "Summarize the evidence"` prints actual
provider token counts per response on stderr when supplied. A final timing
line covers the request loop after snapshot loading. Request time includes
network and inference. Tool time includes decoding, validation and formatting
of accepted calls. Other time is recorded as overhead. The answer alone
goes to stdout.

### Terminal detection

`cib terminal-info` prints JSON with the terminal family, sanitized user-agent
token, multiplexer and version, VTE backend, SSH and dev container flags,
and stdout and interactive color levels. It reads local environment variables
and checks stdout without running external probes. It omits SSH addresses,
session IDs and socket paths. The token can include the program and version
supplied by the environment.

`make terminal-parity` checks 342 isolated environments against the Rust
library, then builds and runs a separate Rust-to-Blood Cargo caller with a
renamed dependency. The translation targets Unix. Blood reads UTF-8 values
when called, so a non-UTF-8 SSH marker is missed and subsequent calls can
observe environment changes. Rust caches terminal identity and stdout color.

### ANSI transcript rendering

`make ansi-parity` checks full transcripts and first lines against the Rust
library on 1,077 inputs. It compares text, colors, modifier masks, resets,
tabs, line breaks and malformed sequences. It also verifies that all 698
multiline warnings contain only a fixed message, input byte count and line
count. Blood sends these warnings directly to stderr. Rust routes them
through the configured tracing subscriber.

### Library translation time

`make library-bench` compares separate compiler invocations for 24 roots
against a single `rust2blood libraries` invocation. Both produce the same
29 library sources and dependency lists. Build metadata pulls in installation
detection, home and absolute-path handling. Generation writes individual
Blood package manifests and verifies them again in `make workspace`.

On an Apple M4 with Cargo 1.100.0 and the release compiler, median elapsed
time over [five warm runs](benchmarks/libraries-arm64.json) was **4.561 s separately and 0.248 s batched**
(18.4× faster). The benchmark alternates run order and checks output
equality. This measures Rust-to-Blood library generation, excluding the
Blood build, linking, and CLI execution.

### Native process diagnostics

Run `cib diagnostics` for a JSON snapshot of the current CLI process.
The command reads the process ID, resident memory and, on macOS, physical
footprint. An unavailable measurement is optional. The gauge
`cib.diagnostics.active` tracks the lifetime of this command. It cannot
inspect another process or a separate Rust agent.

The native stdio app server also accepts `server/diagnostics` with
`params: {}` after initialization with `capabilities.experimentalApi`
enabled. It reports the native server's own `app.requests.in_flight`
gauge. The request and response types come from the upstream protocol.
The native server does not start Rust threads or report their gauges.

The Blood library uses an explicit registry for process-wide Rust statics.
Create each gauge once, share the registry between tasks and release linear
guards with `defer`. The host supplies `ProcessProbe` through
`native/process_probe.c`. The macOS implementation uses `proc_pid_rusage`.
`make diagnostics-parity` compares 8,192 snapshots with the upstream
Rust crate. Blood tests cover concurrent increments, separate gauges with
the same name, sorting, nested guards and underflow.

### Reuse the HTTP modules

The [HTTP client](crates/codex_http_client/) now has a Linux package
translation, including its CA probe binary. The generated root API and
24 component files use Blood's pinned `http`, `tls` and `tls.io` packages.
They cover endpoint checks, headers, cookies, request preparation, proxy
selection, TLS fallback, custom trust, redirects, errors, retry timing and
network policy. Run `make http_consumer live_transport http-probe-parity`
to build separate consumers, including real loopback HTTP, TLS and CONNECT
tests. The last target needs the PEM fixtures in `CODEX_RS`.
Set `RUST_HTTP_PROBE` to the upstream `custom_ca_probe` executable to
check the same fixtures against Rust. The loopback server requires TLS 1.3;
only the Blood probe sets the client-side TLS 1.3 minimum flag because the
upstream Linux native-tls builder rejects that flag.

For native requests, provide `transport.SingleHop` over an unwrapped
`http.Client`. Use `ReqwestTransport.execute` for a buffered body or
`stream_with_deadline` to bound setup without cancelling a successful
stream. Set `response_body_limit_bytes` to bound buffered or streaming
reads. Close a `LiveStream` on every exit, including early cancellation.
`transport.Using` supplies the `HttpTransport` service. For builder-style
requests, `transport.request` followed by `transport.send` returns the
response even for non-2xx statuses. See the [runnable example](tools/live_transport.blood.in).

The name `ReqwestTransport` preserves the upstream API; no Rust reqwest
library is linked. The supplied driver supports direct HTTP/1.1 only and
rejects unsupported routes. Hosts can provide their own `Driver` to bind
proxy selection, TLS fallback, logging and socket I/O. The CA probe uses
TLS 1.3 and also supports an explicit HTTP CONNECT proxy. **Blood TLS is
pre-alpha and unaudited.** The production CLI still uses libcurl.

`route_pool.Pool` caches up to 16 transport handles per pool. It resolves
each non-forced route before lookup, separates proxy bypass rules, checks
the TLS fallback cache by origin, and invalidates normal clients on Unix
socket replacement. Callers provide the resolver, socket metadata and
transport factory. Builds are synchronous and serialized, while unrelated
cache hits remain available. This library does not replace the CLI's
libcurl transport or implement Tokio task cancellation.

`Pool.send_authorized` accepts a built buffered request and a transport
callback. On manual redirects it reacquires a permit before resolving
each destination. Defaults apply only on the first hop. The returned
`Authorized` response owns the final permit. Check it during body reads
and call `Authorized.close` when done. The driver must enforce the
remaining timeout during blocking I/O and honor `prevent_body_redirects`.
The pool rejects a late response but cannot interrupt arbitrary native I/O.

`python3 tools/http_consumer.py blood` also runs a two-hop loopback
exchange with a small test-only TCP driver. It verifies that the first
request carries a synthetic bearer header and the cross-host follow-up
does not. No external service or API key is required.

`make native-roots` builds an isolated consumer for the new trust loader.
The loader shares overlapping platform reads. It reloads after completion
and bypasses sharing when either `SSL_CERT_FILE` or `SSL_CERT_DIR` is set,
including empty values. Explicit bundles and directories use regular files
up to 16 MiB each. Blood's `tls` library parses the anchors and reports
skipped entries. Its acceptance rules may differ from rustls. The production
CLI continues to use libcurl for connection verification.

Native Responses requests use `factory.HttpClientFactory` for proxy selection.
Default routing skips system discovery. System routing uses the original
scheme for environment fallback, even when the platform resolver receives
an HTTP equivalent for a WebSocket URL. Only the selected cache key is
computed. Allowing bootstrap fallback alone neither reroutes nor retries.

`resolve_proxy_route_async` needs `factory.Resolver` and `std.tasks.Tasks`.
The CLI supplies `LiveResolver` and `PoolTasks`. On macOS and Windows a cache
miss runs platform discovery in a scoped worker. Other targets use inline
environment fallback. A cancelled worker waiting for the discovery permit
skips the platform call after acquisition. Cancellation is not an
unavailable proxy decision and never triggers environment fallback.

Library callers can share a factory across requests. A shared handle retains
the network policy and configured cookie jar; replacing a jar affects only
the new handle. Release each factory with `HttpClientFactory.close` and
each policy returned by `network_policy()` with `NetworkPolicy.close`.
The CLI does not opt into ChatGPT cookies. Use `pool_policy(options)` with
`Pool.from_options` to carry managed routing and sensitive-header protection
into a route-aware pool. The host supplies platform resolution and I/O.

Native Responses requests use `client_builder.HttpClientBuilder` with
logging and redirects disabled. The builder separates request defaults
from transport options. It represents HTTP/2, keepalive, connection timeout
and cookie settings for transport consumers; it does not enable those
features in the CLI or replace the libcurl driver.

For a reusable library client, compare `factory.reuse_key(env)` with the
cached settings using `HttpClientReuseKey.matches`. Supply the same proxy
environment to both the factory and transport. A missing key forbids
sharing. `with_reuse_key` retains a handle; close the caller's key separately.
Use `options.proxy_routing` when constructing the transport to honor a direct
pin. The legacy `build_with_custom_ca_fallback_using` helper marks all copies
of the key before retrying with system roots. It is not enabled for CLI
requests, where a custom certificate failure remains an error.

For strict transports, create `client_tls.HttpClientTlsConfig` with
`with_root_certificate_pem` and/or `with_client_identity_pem`. The latter
accepts a combined certificate chain and unencrypted private key. Wipe
the caller's PEM buffer after parsing. `client_tls.build_with_tls` consumes
the configuration and builder. Close the result with `StrictClient.close`.
When an identity is present, the pool rejects plaintext destinations and
redirects before proxy resolution. The transport builder receives the
route class, route, build mode, options and material. It must use the
explicit roots **instead of** environment and system roots, release any
handle returned by `roots()`, and use `with_identity` for scoped key access.
The CLI does not yet provide a mutual TLS handshake adapter. The isolated
consumer test imports an ephemeral clientAuth-only identity over stdin;
the Blood tests exercise key mismatch and redirect policy with a mock driver.

For retry-sensitive requests pass a fresh `std.sync.Shared.new_atomic(false)`
to `with_redirect_tracking` and use `Pool.from_options`. Manual redirects
set the flag before checking the new destination, so a blocked or failed
second hop does not look like a failure at the original endpoint. A private
body that cannot be replayed on a 307 does not set it. Automatic transports
must call `options.observe_redirect()` before applying their own policy.
Release the caller's atomic and close the transport options and pool
independently; a shared pool retains its own observer handle.

`make generate` calls `rust2blood http-library CODEX_RS codex_http_client`
for the component files. The workspace audit compares every generated file
and the manifest with the checkout, then checks the combined translation.
The process reader enforces permit checks and response limits.
Buffered and streaming CLI requests use the same byte budget. The native
transfer driver and its adapter still live in the CLI.

The `response` module keeps a route's network permit with its final response,
including during waits for new frames. It preserves trailer headers separately
from data. Revocation releases the source and yields one revocation error,
then EOF. The loopback driver hands its receive buffer to
`response.buffered` after consuming the wire headers. It needs neither a
second body buffer nor a custom frame source. Use `response.from_direct`
only for unmanaged replies; routed replies keep their original permit.
`python3 tools/http_consumer.py blood` tests the public API with
a loopback redirect and a 429 response, checking the final request ID,
bounded JSON body, removal of cross-origin authorization, Windows-1252
diagnostic text and retry advice. The byte reader skips trailers,
retains empty chunks and reuses the first buffer when collecting a body.
The bounded reader rejects oversized exact length hints before reading,
also checks actual bytes, and removes URLs from transport failures.
Package tests exercise trailers and revocation with scripted sources,
not a live gRPC connection.

Use `ByteStream.text` on a bounded stream to enforce the wire byte limit
before decoding. Both that path and `HttpResponse.text` handle UTF-8,
UTF-16, 29 single-byte encodings, Big5, EUC-JP, EUC-KR, GBK, GB18030,
ISO-2022-JP and Shift_JIS. BOMs take precedence over the declared charset.
Unknown labels default to UTF-8. The compiler generates the lookup tables;
the Blood reader does not invoke a Rust decoder.

The `transport` module prepares and dispatches requests through direct
and routed callbacks. The loopback consumer uses both paths. It passes
the original URL, response limit and opening deadline through to delivery.
Request headers keep their sensitivity flags, and a private JSON body
marks the first hop as non-replayable even after compression. Buffered
HTTP errors use strict UTF-8; streamed errors use charset-aware text.
A stalled streamed diagnostic preserves the status, headers and retry
deadline. Revocation and excessive body size take precedence over status.
Drivers still own socket I/O and must honor the replay veto, request timeout
and opening deadline through header receipt.

HTTP status, body-read and route-aware request errors now expose
`.status()` for protocol callers. A revoked permit or ordinary body
failure does not inherit a response code.

### Linux OTEL trace bridge

[`codex_otel_trace_websocket`](crates/codex_otel_trace_websocket/) forwards
OTLP/HTTP batches as binary WebSocket messages. Start with
`TraceWebSocket.start("ws://127.0.0.1:0")` using `std.sys.Net`, `std.sys.Clock`
and `std.sys.Threads`. Use `exporter_endpoint()` for the HTTP exporter and
`listen_addr()` for the WebSocket subscriber. The bridge rejects WebSocket
requests with an Origin header. It is not an authenticated endpoint.

Unlike Rust, this port accepts only IPv4 loopback. One nonblocking worker
serves both listeners. Delivery is best effort: new subscribers receive
no history, and lagging subscribers can miss batches beyond the 1,024-slot
buffer. The HTTP body limit is 2 MiB; inbound WebSocket frames and messages
are limited to 4 MiB. The host can supervise `wait_for_failure()` in a task.
Flush the exporter before `TraceWebSocket.close(move bridge)`; close stops
the worker without draining pending batches.

`make trace-bridge-parity` requires Python websockets 15+ and cached Cargo
dependencies. It compares live Rust and Blood listeners, including binary
fanout, chunked uploads, rejected upgrades, port conflicts and rebinding.
This does not port the code-mode host.

### Linux Git-root discovery

[`codex_utils_git_discovery`](crates/codex_utils_git_discovery/) locates
the nearest ancestor with a Git entry. A directory named `.git` must
contain `HEAD`; a worktree's `.git` file needs no parsing. This is optional
metadata discovery, not a repository trust check.

Call `GitRootDiscovery.default()`, pass an `AbsolutePathBuf` to `discover`
and close each handle, including copies made with `share()`. The instance
shares outstanding lookups by lexical path and limits them to eight. The
Linux worker uses a fixed `/bin/sh` program and a separate path argument,
not the Git CLI. Callers need `std.sys.Process` and `std.tasks.Tasks`.
Waiters poll at 1 ms intervals. Cancellation stops only that wait; completed
workers are reaped before the next lookup, and final close aborts remaining
children. This differs from Rust's detached threads and Tokio notifications.

`make git-discovery-parity` runs the original Rust tests, compares live
filesystem lookups including repository changes and checks the Blood
worker limit and cancellation using blocked child processes.

### Message history on 64-bit macOS and GNU/Linux

[`codex_message_history`](crates/codex_message_history/) appends JSON lines
to `history.jsonl` with owner-only permissions and advisory locking on the
file itself. A nonzero byte limit trims old rows toward 80% of the cap while
keeping the newest row. Reads check file identity and preserve malformed
rows as empty entries at their original offsets. Batches return the newest
rows first, up to 128 rows or 64 KiB, with an oversized newest row returned
alone. Only unchanged, uncapped histories reuse byte offsets.

`make message-history-parity` compares 140 cases on Apple Silicon using
the same generated Blood library as GNU/Linux. It compiles the upstream Rust history modules
and the original history config declarations in isolation. It checks on-disk
results, lock contention, metadata, individual reads and pagination in
temporary directories. The Blood calls are synchronous; callers must arrange
blocking work off the UI thread. This does not port the TUI or all of config.

### Keyring store on GNU/Linux

[`codex_keyring_store`](crates/codex_keyring_store/) separates the
`KeyringStore` policy from OS access. Supply a `KeyringApi` layer and
`NativeStore` to use the default implementation. The host owns native
entry and Secret Service handles until `close`, including any search
results. A direct Secret Service entry with target `default` uses a
non-prompting read when both display variables are absent or empty.
The host's `ensure_unlocked` must only check state, never request an unlock.
Other backends, including persistent keyutils, use normal entry reads.
Native errors carry typed causes; ambiguous matches retain only a count.

`make keyring-parity` compares the upstream Rust store and Blood consumer
using synthetic entries, typed failures and the public account-keyed mock.
The mock is not a fallback. These tests do not exercise a live desktop
keyring, kernel storage, D-Bus or credential persistence.

### Plugin load outcomes on Linux

[`codex_plugin`](crates/codex_plugin/) combines loaded plugins, resolves
manifest resources under an environment root and evaluates bundled hook
predicates. The first active owner wins shared MCP names and skill roots.
Disabling a configuration keeps the plugin's metadata; matching a remote ID
alone removes the skill catalog entry without disabling the loaded plugin.

`make plugin-load-parity` builds a separate Blood consumer and the upstream
Rust crate (with Cargo dependencies cached offline). It compares seven load
scenarios, seven Unicode descriptions, seven resource paths and 216 hook
decisions. Connector IDs and event names use strings, opaque hook data uses
JSON and handler matching reads only the relevant MCP fields. These checks
do not cover plugin execution, authorization or the full config and protocol
packages.

### Ollama on GNU/Linux

[`codex_ollama`](crates/codex_ollama/) probes OpenAI-compatible or native
endpoints, checks the Responses version cutoff and pulls missing models.
The raw pull stream preserves upstream event order, including the second
success emitted by the stream wrapper. Reporters stop at the first success.
If abandoning a stream early, call `stream.close()`.

Bind `HttpTransport` to the same Other-route pool for the client's lifetime.
Honor the five-second connect timeout and legacy custom CA fallback, and
return a closable handle for every streaming response, even on HTTP errors.
`make ollama-parity` builds the upstream Rust crate offline and a separate
[Blood consumer](tools/ollama_consumer.blood.in). The loopback fixture uses
curl and splits response data into single bytes. It compares requests,
results, pull events and stderr, not production proxy, TLS or timing behavior.

### LM Studio on GNU/Linux

[`codex_lmstudio`](crates/codex_lmstudio/) checks the server, lists model
IDs and runs `lms get --yes` when the requested model is missing. A failed
listing is advisory; a failed health check or download stops setup. The
load request uses `POST /responses` with an empty input and a one-token
output budget. `ensure_oss_ready` submits it in the background, whereas
`LMStudioClient.load_model` waits and reports a failed HTTP status.

Supply a scoped `HttpTransport` backed by the caller's Other-route pool.
Use `connect_timeout_ms` only for connection establishment. Return the
status code and canonical reason phrase; read the body only for a list
request. The layer schedules and owns submitted loads. This preserves
the HTTP boundary without porting the entire factory, TLS or Tokio.
The separate `codex_utils_oss.ProviderSetup` layer still needs host wiring.

`make lmstudio-parity` builds a [standalone consumer](tools/lmstudio_consumer.blood.in)
and the upstream Rust client offline. It compares return values, request
order, JSON bodies and downloader arguments using a loopback server,
`/usr/bin/curl` and temporary `lms` executables. It needs neither an
installed model nor a running LM Studio instance. These fixtures do not
exercise remote proxies, HTTPS or actual inference.

### Linux user input

[`codex_user_input`](crates/codex_user_input/) captures local attachments
before files disappear. Use `snapshot_local_user_input` for a portable
reference (unchanged on error), or `from_client` to keep read errors as
message placeholders. `into_message` processes images or defers decoding
and returns per-part attribution and original-input-to-content positions.
For executor input, supply the sender's authorized `EnvironmentAccess`
stream. The Blood interface pulls chunks synchronously and rejects failed
reads rather than substituting a local filesystem.

`make user-input-parity` compares snapshot outcomes and three mixed
messages against the Rust crate, including rendering after source removal.
This is not a port of Tokio, the full protocol, or the executor service.
The binding uses UTF-8 paths, string image details and JSON text spans;
codec diagnostics and uncommon MIME types can differ from Rust.

### Linux user verification

[`codex_user_verification`](crates/codex_user_verification/) matches the
Linux provider: status reports no credential, and creation, deletion and
verification report an unavailable provider. Cancellation takes precedence.
Share request guards with `.share()` and close each handle. A failed
activity check cancels all handles even if the identity becomes active again.

`UserVerificationKeyInfo.from_sec1_public_key` needs `std.sys.Process` and
`/usr/bin/openssl` (OpenSSL 3). It validates compressed and uncompressed
P-256 public points and hashes canonical SPKI DER for the credential ID.
It does not implement macOS biometrics or signing. Run
`make verification-parity` with cached Cargo dependencies to run the Rust
library tests and compare both consumers on 121 SEC1 inputs and 14
provider results.

### Agent graph storage

[`codex_agent_graph_store`](crates/codex_agent_graph_store/) implements
parent replacement, status updates, direct children and breadth-first
descendants. The optional lifecycle filter applies to every traversed edge.
Within a depth, children are sorted by ID across all parents.

Pass an absolute path to an existing migrated state database to
`LocalAgentGraphStore.new` and provide `SqliteGraph(store)` for the
`AgentGraphStore` service. The Unix layer needs `std.sys.Process` and
`/usr/bin/sqlite3` with safe mode. It runs one blocking statement per
process without a shell. It does not reproduce SQLx pooling, cancellation,
retry timing or detailed database error strings. A cycle returns an
internal error rather than allowing unbounded traversal.

`make agent-graph-parity` builds an isolated Blood consumer and the original
Rust store with its thread ID type and SQLite queries. It compares 235
operations and persisted rows in temporary databases using the upstream
schema. It does not require or modify a live Codex database.

### Terminal diagrams

[`codex_mermaid`](crates/codex_mermaid/) renders the bounded Rust subset
of flowcharts, sequence, state, class and entity-relationship diagrams.
`render(source, max_width)` returns plain text; `render_spans` preserves
node, edge and text runs for terminal styling. On `Unsupported`, `Limit`
or `TooWide`, callers should keep the original source. The renderer uses
generated Unicode width data and needs no Rust runtime, I/O or browser.
This library does not port the surrounding TUI.

`make mermaid-parity` builds the reference crate using the local Cargo
cache's unicode-width 0.2.1 and compares both APIs with a standalone Blood
consumer. The 4,212 cases include all directed three-node graphs in four
directions, width boundaries and incomplete prefixes of upstream fixtures.

### Prompt images

`crates/codex_utils_image` handles PNG, JPEG, GIF and WebP prompt inputs,
dimension probes, patch budgets, legacy passthrough and sanitizing re-encodes.
Cached calls take a caller-owned `ImageCache` (32 entries, 64 MiB budget)
instead of Rust's global cache. The CLI's stricter upload policy is unchanged.

`make image-parity` compares the pinned Rust crate with a Blood consumer.
It checks dimensions, MIME, rejection classes, cache replay and exact source
reuse. For re-encodes it compares decoded RGBA with a mean absolute error
limit of 4 per channel value on a 0-255 scale. The codecs, raster limits,
resampling and PNG channel layouts can differ. ICC conversion handles RGB
matrix profiles, not arbitrary lookup tables. This is not byte-for-byte
or full runtime parity.

### Production package coverage

`make workspace` uses Cargo metadata and the host release settings to
translate supported Cargo packages into a separate check package. See
`.migration/packages.tsv` for reasons a package was skipped. On the
reference checkout, [85 of 182 packages](PORTS.md) pass the standalone
audit. The inventory links every translated package to its checked-in
Blood implementation and records why each remaining package was rejected.
Libraries live under `crates/`. Native adapters under `bindings/` include
the TLS provider and Linux sandbox launcher. This count excludes partial
ports and treats development-only targets separately.
The main agent still requires Rust.

`make execpolicy-parity` compares 835 cases against the original Rust
execution policy library: decisions and matched-rule JSON, preservation
of managed rules, fingerprints, allowed prefixes, host normalization
and example diagnostics. It also compares canonical keys for all
1,112,064 Unicode scalars and selected combining-mark sequences.
The Blood evaluator indexes exact and canonical prefixes separately.
It resolves executable paths only when requested and no exact rule
matches. Policy fingerprints intentionally omit host and network state;
use `preserves_managed_requirements`, not fingerprint equality, when
checking overlays. This library does not parse Starlark or replace the
agent's enforcement path.

The native diagnostics endpoint gets its experimental capability reason
from a Blood derive on the generated RPC method enum. Run
`make experimental-parity` to compare all 200 method annotations (86
experimental) against the Rust declaration table and all 94 exported
field registrations against the linked Rust protocol inventory. The
field list is generated at build time, not by linker registration.
This does not implement all RPC handlers or inspect arbitrary payloads.

`make headers-helper-parity` exercises executable and shell helpers with
synthetic data. It compares 20 cases against Rust and tests Blood task
cancellation separately. The helper rejects output above 64 KiB, checks
duplicates before map insertion, and shares a ten-second deadline between
reading stdout and waiting for exit. Both successful and failed runs
release the owned process group. Header display is redacted; use
`HeaderValue.expose()` only when handing a value to the transport.
The library accepts UTF-8 command arguments and environment entries on
macOS and Linux. It does not enable helper execution in the CLI.

`make cargo-bin-parity` compares 24 Cargo and Bazel lookups and error
cases against the Rust crate, then checks two executable fixtures in Blood
including mode bits and literal shell characters. The port targets UTF-8
paths on macOS and Linux. Pass caller metadata via `BuildContext` and the
target triple to `cargo_bin_from` for target-specific runners. Generated
libraries do not embed the translating machine's checkout path.

`make async-utils-parity` compares 510 exponential retry delays with
the original Rust arithmetic, supplying the same jitter values to both
implementations. It covers attempt zero, exponent wraparound, fractional
delays and saturation. The production Blood function draws fresh jitter
from the random service. This port does not automatically retry HTTP POSTs.

The async tests cover completion, cancellation before and during work,
owned results, last-sender closure and isolation from the parent task.
The Blood monitor polls the token at 1 ms intervals while the operation
runs. Work must cooperate with cancellation. Blocking foreign calls can
delay completion, and a pre-cancelled token takes precedence over work
that is also ready. Migrating the remaining Tokio call sites is separate.

`make model-id-parity` checks the generated model ID and environment
libraries against the original Rust crates. The 16,448 comparisons cover
decimal pool transitions, saved state, version errors, wraparound, Unicode
salts, canonical key ordering, repeated registrations and alias lookup.
Tests serialize the namespace maps between requests. The SQLite session
store remains in Rust.

`make model-id-tokens` runs the same probes and counts each generated
alias in isolation with tiktoken 0.14.0 and `o200k_base`. All first 1,000
distinct `env` aliases cost two tokens each. The next two cost three each.
The aliases preserve Rust's token costs. Actual prompt totals depend on
surrounding text and the model's tokenizer.

`make openapi-parity` compares the 45 generated records and two enums
against the Rust Serde crate. The 809 cases exercise constructors, defaults,
missing and null fields, unknown variants, duplicate keys, sorted maps and
nested objects. These checks cover the model library, not the HTTP client
or the rest of the agent.

`make critical-path-parity` compares 4,132 duration breakdowns with the
original Rust timing library. Cases include a branch tie, overlapping
reviews, dropped submissions, partial engine measurements and history
collapse after 16,384 segments. Blood uses one timeline per turn, with
nanoseconds measured from the same origin. Keep handles within that
timeline. Branches share prefixes, and discarded branches retain their
storage until the timeline is released. Callers must finish or cancel
each linear review attempt. The concurrency test uses a mutex around
the timeline and checks the union of two workers' review intervals.

`make tool-timing-parity` compares 1,920 windows across 32 schedules with
the Rust direct-tool recorder. The test substitutes a deterministic clock at
the four Rust observation sites, including cleanup. It covers overlapping
human waits, admission after parallel and exclusive work, incomplete
history, duplicate IDs and late callbacks. The Blood recorder requires one
owner per invocation. Close it on every exit and release admission before
unlocking the gate.

The generated `codex-utils-output-truncation` library uses `codex-utils-string`
for UTF-8 slicing and token estimates. Chat session saves measure serialized UTF-8 before
allocating the output buffer and preserve the previous file if the result
would exceed 32 MiB. These token estimates still follow the Rust byte
heuristic. Prompt regression tests use tiktoken separately.

`cib truncate formatted N TEXT` includes the original token estimate and
line count when the text exceeds the budget. `cib truncate mcp N` accepts
an MCP result on stdin (8 MiB maximum) and budgets the serialized response
in **bytes**. Oversized results become a text preview followed by eligible
`resource_link` blocks. Links with string URIs share half the byte budget
in source order, including one separator byte each. The preview strips
the authentication challenge from metadata before rendering; results
that already fit retain their metadata. This is not a log sanitizer.
If the envelope with retained links and an empty preview exceeds N,
Rust and Blood still return it. Run `make output-parity` to compare with Rust.

`make output-tokens` measures a source-file response with tiktoken 0.14.0
and `o200k_base`. In the [recorded sample](benchmarks/output-tokens.json)
the source contained 4,415 tokens. At an estimated 512-token budget, the
snippet was 570 tokens and the formatted result 590. The MCP envelope went
from 4,897 to 588 tokens at 2,048 bytes. These reductions omit content;
they do not measure model quality or promise a hard token ceiling.

`make string-parity` checks 2,720 Rust and Blood results for UTF-8 slicing,
UUID searches, metric tags, markdown locations, ASCII JSON, JSON sizes
and bounded serialization. It also tests a Cargo consumer with a renamed
dependency. The 336 truncation comparisons run under `blood test`.

The generated network policy library resolves repeated domain permissions
in first-seen order, with deny taking precedence over allow. It also
handles the JSON representation of domain and Unix socket maps, the proxy
settings and the credential configuration schemas. `make domain-parity`
compares release executables on 9,331 ordered lists and 42 additional
policy and schema cases. This requires the original Cargo dependencies
in the local cache. The library defines policy data. The network proxy
and sandbox still require the Rust backend.

`cib render name=VALUE` reads a UTF-8 Codex template from stdin (1 MiB
maximum). It supports repeated `{{ name }}` placeholders and escaped
delimiters. It rejects duplicate, missing or unused variables and caps the
rendered text at 32 MiB. The reusable codex_utils_template library provides
Template.parse, placeholders, render and a bounded renderer. The compiler
generates the parser, ordered placeholder checks, renderer and typed
diagnostics. The Blood CLI adds a bounded rendering method that checks
the size before expanding repeated placeholders. The tests compare 87
cases with codex-utils-template.

The citation and proposed-plan parsers implement the generated
StreamTextParser trait and return StreamTextChunk values. In chat plan
mode, standalone proposed_plan tags are displayed as a proposed plan.
Inline examples remain literal. The compiler translates all seven production modules of
`codex-utils-stream-parser` into `crates/codex_utils_stream_parser`.
Generated code strips citations, handles standalone plan tags across
chunk boundaries and flushes pending text at EOF. The generated UTF-8
wrapper buffers incomplete characters and rolls back invalid chunks.
CIB supplies a plain-text parser for server-sent events. The compiler
supplies the checked UTF-8 primitive and error offsets.

Run `python3 tools/assistant_parity.py ../codex-infinity/codex-rs blood`
to compare both modes against the Rust implementation. The harness builds
a temporary Blood executable and compares the visible text, ordered
citations and plan segments from each push and flush. Each of 854 split
cases has two pushes and two flushes, including a second flush that must
produce no additional output. The release probe links the generated package
with its driver. It tests strict and lossy recovery of a citation parser
with an incomplete character pending. It also compares 4,718 calls
across 92 two-way and 870 three-way splits of competing tags. These
include identical openings, different closing tags, split Unicode
delimiters, empty chunks and a repeated flush.
The release probe also compares valid
delimiters, an empty spec list, an empty opening tag and an empty closing
tag with Rust. Invalid specs must trip an assertion even in release builds.

The tests compare 390 citation and 358 proposed-plan split points. Another
101 two-tag comparisons verify the exact segments produced on each push
and both flushes against Rust, including mismatched closing tags, partial
tags, Unicode whitespace and an open block at end of input.

Run `make async-parity` to compare the compiled device-auth selection helper
and gateway sign-in decision plus three two-child futures with Rust. The harness checks saved local values,
early returns, child poll counts and every Pending and Ready response under 144 schedules. This exercises the
compiler separately from CLI authentication.

Native streaming keeps incomplete UTF-8 sequences across transport reads.
Invalid bytes reject the current chunk before any of its text is emitted.
The event parser accepts LF, CRLF and CR delimiters. The decoder is a Blood
port with generated Rust error variants and messages. `make generate`
checks in expectations from the Rust parser for 59 byte streams.

The inline tag scanner uses four generic record definitions generated
from `inline_hidden_tag.rs`. Its Blood methods support owned Clone + Eq tag identifiers.
The production scanner uses the generated CitationTag enum. They support multiple Unicode delimiters, prioritize
the earliest and longest match, and return unfinished content at EOF.

The alternate-screen chat uses the Codex RectExt trait and Insets methods
translated from tui/src/render/mod.rs, with an explicit four-field binding
for Ratatui Rect. There are 58 Rust comparisons including u16 saturation.
The terminal height bounds the number of history entries displayed, with
a fallback of 12 when dimensions are unknown. Long entries can still wrap.

The byte buffer package is generated from the production Rust source.
Its constructor accepts a runtime capacity. Merging buffers with unequal
capacities returns false without modifying the destination. Checks include
88 comparisons with Rust, 1,225 additional merge cases and binary CLI
inputs. The generic budget and deque lowering are specialized to this
class of byte stores.

API key checks use the translated RedactedString type for debug-safe
formatting. RedactedString still serializes the underlying string, just as
in Rust. Only SerdeRedactedString also hides it in JSON. The CLI does not
serialize credentials. The reference harness under tools/redacted checks
both behaviors and the string schema with synthetic data.

### Offline configuration conversion

Run `printf '%s\n' '{"model":"example","tools":[true,null]}' | ./cib config-toml`
to convert a UTF-8 JSON object (up to 1 MiB) to a TOML document on stdout.
The generated converter follows Codex's JSON override rules, including empty
strings for null and floats outside the signed integer range. The CLI checks
numeric range and nesting before conversion and emits quoted, sorted keys.
This command does not read or update local settings. The Rust fixture generator
uses the checkout's conversion function. The CLI tests parse stdout with
Python 3.11+ tomllib and compare types, values and the sign of zero.

The command table comes from the Rust CLI Subcommand enum. Native exec
also accepts its upstream alias `cib e`. The `cib agent` section of help
lists visible upstream names for the target OS. It requires a separate
Codex Infinity installation. Recognition alone does not port a handler.

### Prompt input

Pipe a prompt to `cib exec` or pass `-` to force reading stdin. The
decoder accepts UTF-8 with or without a BOM and BOM-marked UTF-16 in
either byte order. It rejects UTF-32 and malformed input. Raw input and
the final prompt each have an 8 MiB limit. With a positional prompt,
`--stdin-context` opts into including stdin as extra model context.
Native CIB leaves that stream untouched by default. Rust provides the
error messages and context formatter. CIB handles BOM detection and UTF-16 in Blood and
uses the generated package for UTF-8 validation. Generation compares
prompt decoding with the Rust implementation.

### Migration checks

`make workspace` checks the package report against Cargo membership and
compares checked-in library sources with fresh translations, allowing for
the audit namespace. The check builds the pinned rustls adapter from
`../rust2blood/runtime/rustls` with locked offline Cargo dependencies,
links a release Blood executable and runs it. Set `RUSTLS_RUNTIME` to
use a different checkout of that adapter. Run `cargo fetch --locked` in the adapter
directory first if the cache is empty. The ordinary `blood build` for
CIB is independent of the adapter.

Codex's production empty TS and JsonSchema derives become Blood marker
traits and emit no schema code.

`make migration-check` also runs the CLI, client, native library and wire
comparison tests and fails while packages
remain unsupported, generated libraries are missing, or main.blood references
CIB_CODEX. It enumerates the codex-cli executables in Cargo metadata
and checks both the default `codex` and explicit `--bin logs_client` targets.
Each must build with the Unicode table and the default standalone TLS backend,
then with the pinned rustls library. The strict check also requires the standalone and embedded
workspace probes to agree on every translated package. The check runs each successful
build with `--help` and checks `--version` on the primary CLI. It verifies the
log viewer's own help text to detect accidental selection of the main CLI.
The checks use a temporary home, isolated PATH and unavailable Codex backend. Passing these checks is only a
prerequisite for full command and runtime equivalence testing.

Account responses use the generated tagged Account enum and the PlanType
import from codex-protocol. The account fixture covers 38 examples from
the Rust declarations, including all currently named plans. Unknown plan
names map to the upstream fallback. This checks the response format only.
The native server still reports only the presence of an environment API key.

Use `cib plan-text < response.txt` to extract the last plan block, including
an unfinished block at EOF. It returns status 1 when no plan exists. Use
`--visible` to keep prose outside plan blocks. Both modes remove hidden
citations first. Input is UTF-8 with an 8 MiB limit. Output preserves the
remaining text exactly and is intended for redirection.

`make dependencies` writes host-specific dependency paths from codex-cli to
`.migration/dependencies.json` using Cargo's locked offline metadata. Populate
the Cargo cache for the host before running it. The traversal follows normal
and build edges in the resolved workspace graph, excludes dev-only edges,
and keeps separate versions distinct. Cargo can unify features across
workspace members. The report does not measure what the linker retains.

`make provider-parity` tests a separate executable against the rustls
provider adapter from the sibling compiler repository. It checks
conditional calls through a renamed library and a receiver method.
Two test-only archives verify the exit codes for a missing provider
and an unsupported signature scheme. The real adapter uses AWS-LC.
Native CIB requests use system libcurl by default.

`make openssl-check OPENSSL_PREFIX=/path/to/openssl3` tests a separate
standalone Blood executable with a C adapter and static OpenSSL 3 libraries.
It compares the generated provider against the production Cargo package and
checks that the executable contains the OpenSSL initializer and no rustls
adapter symbols. A separate in-memory TLS test runs eight concurrent
initializers, exchanges data with a P-521 server and rejects both a wrong
hostname and an untrusted certificate. Keys stay in memory. On macOS the
deployment target must match the libraries. On this M4 the command was
`MACOSX_DEPLOYMENT_TARGET=27.0 make openssl-check OPENSSL_PREFIX=/opt/homebrew/opt/openssl@3`.
Earlier macOS versions are unverified.

`make workspace-standalone` compiles the translated workspace with the
OpenSSL 3 backend. The probe runs with isolated HOME and PATH and checks
for the OpenSSL initializer and absence of rustls adapter symbols.
Translation still uses Rust tooling for Cargo metadata and source analysis.
The executable uses OpenSSL trust paths and has no shared rustls registry.

The compiler discovers Homebrew OpenSSL 3 on macOS and checks `/usr` on
Linux. Set `R2B_OPENSSL_PREFIX` to an absolute trusted prefix for a different
installation. Specifying `OPENSSL_PREFIX` on `make migration-check` adds
explicit-prefix CLI builds alongside automatic selection and the rustls
adapter. Programs with no provider dependency skip automatic TLS linking.

#### Apple Silicon workspace probe measurements

`MACOSX_DEPLOYMENT_TARGET=27.0 make workspace-bench` alternates three
builds per backend. Each uses a fresh project directory and warm toolchain.
The timer covers `blood build --release` after generation and staging.
These recorded probes checked the same 34 translated packages before diagnostics landed. Only referenced symbols
need to survive linking. These [measurements](benchmarks/workspace-tls-arm64.json)
exclude runtime preparation and cannot establish full CLI build time or size.

| Backend | Median build | Staged archives | Probe binary |
| --- | ---: | ---: | ---: |
| OpenSSL 3 | 0.5504 s | 9,807,240 B | 4,342,386 B |
| rustls adapter | 0.7282 s | 26,573,144 B | 2,589,618 B |

The OpenSSL archives took less space, while the resulting executable was
larger. The medians differed by 177.8 ms across these six builds.

Run `make host-parity` on a trusted checkout to compare isolated functions
and methods after applying host release cfg conditions. Inspect
`.migration/host` for the cfg, generated sources and exclusions. These
samples overlap the unfiltered suites and do not count as linked packages.

### Native continuation prompt benchmark

On an Apple M4, clipping 72 KiB of mixed UTF-8 text to 1,200 Unicode scalars
took **14.97 µs before and 5.80 µs after** the rust2blood prefix optimization.
Blood reported 15 allocations before and one after, with allocated bytes per
call dropping from 269,352 to 2,056. The generated helper borrows the input,
stops at the boundary and uses byte lengths to detect a remaining suffix.

These [paired measurements](benchmarks/prompt-prefix-macos-arm64.json)
compare two versions of the Blood helper used by file edit continuations.
They measure neither Rust CLI performance nor model latency. The machine
was also compiling V8, so absolute times may vary. Run `make prefix-bench`
with Python 3.10+, rustc, Blood and Git history containing `ceec66ac1`.
The harness compares both implementations with Rust on 74 cases, warms up
each version, then alternates order across ten timed trials per version.
Each call contributes its length and a sampled byte to a checksum.

### Linking HTTP modules from Cargo

Run `make http-link-parity` with the upstream Cargo dependencies cached.
The test creates a temporary caller with a renamed dependency on the
original `codex-http-client` crate. It compares Cargo's output byte for
byte with a Blood executable built using
`--modules codex-http-client chatgpt_hosts,openai_headers`. It checks
12 host decisions, five identity headers and the runtime auth header
count. Importing the unselected `HttpClient` must fail without producing
an executable. This opt-in build skips the rest of the HTTP crate, which
remains unsupported in the full workspace audit.

### Outbound proxy decisions

`make proxy-parity` compares 32,805 HTTP, HTTPS, WS, WSS and other
scheme fallback decisions with Rust. The test enumerates absent, empty
and populated values for each proxy variable. It also checks that changing
the fingerprint closes the idle libcurl session. Blood tests exercise
the 256-entry system decision cache, expiry after 60 seconds for success
and 5 seconds for unavailability, and overlapping resolver calls.
Cache hits can finish while another URL waits on PAC or WinHTTP. Misses
share one discovery permit per cache and recheck the result after waiting.
The scoped caller joins the worker even on cancellation, so an in-flight
platform call can delay cancellation until it returns.

The native driver defaults to libcurl routing. To opt into system
discovery for native exec, chat or edit, set `CIB_PROXY_POLICY=system`.
On macOS this uses SystemConfiguration and CFNetwork, including configured PAC URLs
and scripts. The operating system may fetch a configured PAC URL and
evaluate it with the request URL. A direct system decision overrides
environment proxies. An unavailable decision falls back to the environment.
Hosts other than macOS and Windows use environment fallback.
The external curl transport rejects the opt-in. Use `default` or unset the
variable to keep libcurl routing.

Blood checks ordered candidates and calls PAC only when encountered.
The native adapter processes the run loop in 50 ms slices with the
upstream five-second timeout per PAC evaluation. The host limits nested
PAC evaluation to four levels. The cache lives for one CLI invocation
and the connection reuse key includes the selected route and bypass list.
The Windows implementation uses WinHTTP to read the current user's
settings. It tries a configured PAC URL, then automatic discovery, then
manual settings. As in the upstream Rust client, automatic logon when
challenged is enabled for a configured PAC URL and disabled for automatic
discovery. Missing user settings trigger auto-detection. The adapter
limits each converted setting to 1 MiB. Windows proxy handling is
experimental. The C adapter was cross-compiled for Windows x86-64 and
ARM64. The complete CLI has not been run on Windows.

`make proxy-parity` also compares 4,075 Windows proxy-list and bypass
decisions with the upstream Rust functions, including IPv6, wildcard
entries, local names, Unicode whitespace and port restrictions.
`make winhttp-proxy` stages the CLI with a simulated WinHTTP API, checks
the order of calls and runs two requests over a loopback TLS tunnel
for each of four discovery scenarios. To cross-compile the adapter,
run `zig cc -target x86_64-windows-gnu -Wall -Wextra -Werror -c native/winhttp_proxy.c -o /tmp/winhttp.obj`
or substitute `aarch64-windows-gnu` as the target.

`make system-proxy` tests the Core Foundation adapter on macOS with
synthetic dictionaries and a local PAC script. A separate staged CLI
restricts socket connections to loopback and substitutes the settings
source. It verifies environment fallback and, on macOS, a PAC-selected
proxy overriding conflicting environment variables. Two requests must
share one lookup and one CONNECT tunnel.

### HTTP cookie policy

`make cookie-parity` compares the original Rust cookie modules and the
generated Blood library in 136 synthetic cases. The offline probe checks
infrastructure cookies, routing pins and merged request headers. The jar
accepts only allowlisted infrastructure names for secure ChatGPT hosts.
Factory cookies stay with the caller. Routing pins expire independently
and require the same secure origin and exact path. Explicit Cookie headers
take precedence when applying the store to a built request.

The caller owns the shared jar and supplies Unix seconds. Connection
identity uses a UUID. Blood's HTTP package handles cookie parsing and
storage limits. The adapter accepts visible header text and rejects URI
credentials and fragments. The live API-key transport does not use this
store. The full HTTP package and interactive agent are still in progress.

### Request preparation and local memory

CIB serializes borrowed conversation turns directly into a byte buffer.
The generated request adapter supplies JSON headers and keeps wire data
out of diagnostics. API key calls send uncompressed JSON.
The CLI uses the translated HTTP client's POST builder with logging disabled.
The prepared bytes move into the request draft. Direct dispatch applies
default headers once. Routed dispatch leaves the draft for the host pool. The transport
adapter requires the original authorized destination and POST method. It
only accepts content type and encoding from the draft. The two optional account selectors and API key are supplied separately.

The public `RequestBuilder` methods consume and return the builder. They
preserve the first build error across subsequent header, body, query,
timeout, version and redirect updates. Run `make request-draft-parity`
for 137 case-sensitive method checks, 384 routed header checks (every ASCII name byte and every value byte),
96 buffered and 8 streaming comparisons
with the Rust builder and reqwest. The offline probe checks URL credentials,
repeated headers, query pairs, body replacement, invalid inputs, binary
chunk boundaries and whether a stream is replayable. Blood tests cover
pending reads, cancellation, source failure, TLS retry refusal and redirects
that drop rather than replay the body. The generated streaming builder
hands the driver a one-shot upload. The live CLI still uses buffered
request bodies and refuses redirects.

Use `transport.Request.into_prepared(move request)` before signing to keep
the exact bytes and headers used on retries. `request.prepare_body_for_send()`
previews a non-private body without changing the request. Neither method
performs network I/O; sending still requires direct and routed drivers. Run
`make request-body-parity` with zstd and cached Cargo dependencies to
compare 48 combinations of body kind, privacy, compression and headers
with tracing both off and on. It checks retry bytes within each implementation,
compares trace behavior and decompresses frames before comparing across encoders.

Run `python3 tools/request_bench.py /path/to/ad18f81/cib ./cib` to compare
Apple release builds on synthetic input. A local curl substitute captured
byte-identical requests in both versions. Medians on an Apple M4 across nine
alternating measured runs per binary after one warm-up follow below.

| Workload | Peak RSS before → after | Wall time before → after |
| --- | ---: | ---: |
| 2 MiB stdin, exec | 10.05 → 8.03 MiB | 14.66 → 14.75 ms |
| Eight Unicode chat turns | 10.55 → 8.28 MiB | 69.70 → 67.62 ms |

RSS measures the CIB process. Wall time includes process startup and local
capture. Neither test measures network or model latency.
