# Helium Judge Audit Scorecard — Round 2

- **Timestamp (UTC)**: `2027-01-02T11:05:30Z`
- **Verdict**: **IN_PROGRESS** *(major jump from Round 1 `FAIL`, still well short of Victory Bar)*
- **Overall Weighted Score**: **62 / 100** (exact: `62.10`, **+23** vs Round 1 `39 / 100`)
- **Packages Passing Audit**: **102 / 182** (**+13** vs Round 1 `89`; **`100` verified non-stub** excluding `codex_v8_poc` hardcoded stub and `codex_aws_auth` partial live-exchange gap)
- **Audited Commits** *(ignoring active untracked WIP dirs from sibling Neon builders)*:
  - `lee101/codex-infinity-blood`: `18da7adfc580b5e156a43c9832691ddd624e3d74` (pushed to `origin/main`, PUBLIC; 9 untracked `tools/{secrets,utils_cli,worktree}_*` WIP files ignored)
  - `lee101/rust2blood`: `ef48991f46c2abea838849bf755c9dcd7fc036dd` (pushed to `origin/main`, PUBLIC; 7 untracked `src/{config,otel,prompts,secrets,skills,utils_cli,worktree}/` WIP dirs ignored)
  - `codex-parity-reference/codex-rs`: `d4f8414efa2653d7976e0537cb85b5cf4fedd408` (182 Cargo workspace members)

## Pillar Scores (vs Round 1)

| Pillar | Weight | Round 1 | Round 2 | Delta | Passing Bar | Status |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Migration Completeness (`completeness`) | 35% | 45 | **52** / 100 | **+7** | ≥ 95 | IN_PROGRESS (-43) |
| Correctness, Parity & Native Blood Quality (`quality`) | 25% | 50 | **72** / 100 | **+22** | ≥ 92 | IN_PROGRESS (-20) |
| Acceleration & Performance (`performance`) | 25% | 24 | **58** / 100 | **+34** | ≥ 90 | IN_PROGRESS (-32) |
| Open-Source Subdependencies & GitHub Publication (`opensource_github`) | 15% | 32 | **76** / 100 | **+44** | ≥ 95 | IN_PROGRESS (-19) |
| **Overall** | 100% | 39 | **62** / 100 | **+23** | — | **IN_PROGRESS** |

Calculation: `52*0.35 + 72*0.25 + 58*0.25 + 76*0.15 = 18.20 + 18.00 + 14.50 + 11.40 = 62.10`.

---

## Executed Verification Commands & Results

1. **Blood version & check**: `blood 0.0.24 (store vintage #e480e909)`; `blood check` → `ok: check` (`0.115s`, exit `0`).
2. **Full workspace `blood test`**: **EXIT `0`** *(Round 1 was EXIT `2`, 245 refused!)*:
   ```
   ok listed=0 picked=886 executed=400 passed=886 failed=0 skipped=0 refused=0 cached=486
   real 0m56.860s
   ```
   Decoupling Linux `native/http_driver.c` via `dlopen("libcurl.so.4")` and `libs: ["dl"]` completely unblocked root tests and local `./cib` rebuilds.
3. **`r2b-parity` `cargo +1.99.1 test` — REGRESSION**: **`190 passed; 1 failed`** *(Round 1 exited `0`!)*:
   ```
   failures:
       cargo::package_contract::tests::dependency_features_ignore_order_but_not_additions
   thread panicked at src/package_contract.rs:113:13:
   kind
   ```
   Commit `ef48991` weakened `src/package_contract.rs` to allow `dep["kind"] == "build"` and dropped the `!dep["target"].is_null()` check without updating tests — proving `cargo +1.99.1 test` was not run before pushing `ef48991`.
4. **Source-pin SHA-256 verification**: All **20 / 20** committed `Source::Pinned` manifests in `r2b-parity/src/*/sources.sha256` matched `codex-parity-reference/codex-rs` with **0 mismatches, 0 missing** (**549 / 549 files OK**, up from 7 manifests / 154 files in Round 1).
5. **5 Differential parity harnesses** (run from repo root, `RUSTUP_TOOLCHAIN=1.99.1`, all **EXIT `0`**):
   - `tools/audio_parity.py`: **`137` Rust comparisons, `129` accepted, `8` rejected** *(Round 1: 65 / 65 / 0)*
   - `tools/history_parity.py`: **`52` Rust comparisons, `42` accepted, `10` rejected** *(Round 1: 42 / 37 / 5)*
   - `tools/aws_auth_parity.py`: **`54` Rust comparisons, `30` accepted, `24` rejected** *(Round 1: 14 / 14 / 0)*
   - `tools/file_system_parity.py`: **`124` Rust comparisons, `77` accepted, `47` rejected** *(Round 1: 124 / 77 / 47)*
   - `tools/v8_poc_parity.py`: **`4` Rust comparisons, `4` accepted, `0` rejected** *(tests only 3 hardcoded constants)*
6. **GitHub remote & public subdep verification**:
   - `git ls-remote origin` matches local HEAD on `lee101/codex-infinity-blood` (`18da7ad`) and `lee101/rust2blood` (`ef48991`), both PUBLIC.
   - `gh repo list lee101 --limit 2000` (`1,245` repos fetched): **102 / 102** `blood-codex-*` repos exist and are **PUBLIC** (**0 missing, 0 extra** vs `subdeps.json`).
   - Sampled `git ls-remote` + `gh api` contents confirmed real pushed code and metadata in `blood-codex-{api,aws-auth,bwrap,utils-rustls-provider,state,v8-poc}`.
   - **Correction to Round 1**: `gh pr view 1` confirms PR #1 on BOTH repos is **`MERGED`**, not open; the remote branches `blood-publish-parity` (`55d7627`) and `translate-provider-connectors` (`37a8e78`) simply remain unpruned.
   - **404 link check**: `gh repo view` confirms `lee101/blood-http`, `lee101/blood-image`, `lee101/blood-tls`, and `lee101/blood-tls.io` **do not exist** (referenced in 6 published READMEs!).
7. **Fresh `./cib` timing & real RSS** (rebuilt Jan 2 03:30, `3,729,864` bytes stripped ELF x86-64, 10 warmed runs):
   - `./cib --version`: **`3.020ms`** (min `1.934ms`; Round 1 `8.575ms`, **2.8× faster**)
   - `./cib --help`: **`2.189ms`** (Round 1 `8.832ms`, **4.0× faster**)
   - `./cib tokens "Hello, world!"`: **`2.078ms`** (Round 1 `8.870ms`, **4.3× faster**)
   - `./cib fuzzy fs crates/codex_file_system/sandbox.blood`: **`2.166ms`** (Round 1 `9.241ms`, **4.3× faster**)
   - Real peak RSS via `/usr/bin/time -v`: **`2,880 KiB` (`2,949,120` bytes)** for both `--version` and `tokens`.

---

## Deep Audit Findings by Pillar

### 1. Completeness (52 / 100 · +7 vs Round 1)
- **102 / 182** packages pass `PORTS.md` / `.migration/standalone-probe.json` (`16,659,056`-byte OpenSSL 3 probe built in `11.0702s`), with **80 / 182** remaining.
- Strictly bounded rubric score: `100 / 182 * 90 = 49.45` (`codex_v8_poc` deducted as a hardcoded stub, `codex_aws_auth` still lacks live STS/SSO/IMDS/ECS/`credential_process` exchange) + `2.5 / 10` for native offline `cib` commands = **52 / 100**.
- **Top unresolved fan-in blockers**: `codex-login` (32), `codex-config` (31), `codex-otel` (27), `codex-model-provider` (23), `codex-core` (21), `codex-exec-server` (21), `codex-extension-api` (18), `codex-app-server-protocol` (17), `codex-tools` (14), `codex-analytics` (12).
- **Unlinked crates grew**: `root package.blood` still lists `69` deps, leaving **34 / 102** ported crates unlinked (up from `21 / 89`; none of the 13 newly added crates were wired into `cib`). `cib agent` still handles all agentic/MCP/login/sandbox/TUI/app-server workflows.

#### Round 1 Previously Flagged 4 Crates — Verification Status

| Crate | Round 1 Defect | Round 2 Status | Evidence |
| --- | --- | --- | --- |
| `codex_history` | `RolloutLine.from_json`/`from_json_at` stub; 3 `O(n²)` sorts; 2 tests | **FIXED** | `IncomingRolloutLineMeta` + `RolloutItem.from_json_at` ([rollout.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_history/rollout.blood#L914-L942)); `O(n log n)` stable index-permutation sort; **13 tests**; `history_parity.py`: 52 (42 accepted, 10 rejected). *(The `while j > 0` loops in `initial_history.blood:211,299` are reverse scans, not sorts.)* |
| `codex_utils_audio` | Discarded SHA-1 cache; dropped `audio/webm`; fixed first-frame MP3; no Xing/VBRI; 2 tests | **FIXED** *(minor edge cases)* | Real `AudioDurationCache` backed by `BlockingLruCache(128)` (`Probed`/`Recovered`, [lib.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_utils_audio/lib.blood#L22-L87)); full EBML/MKV/WebM Opus parser with Xiph/fixed/EBML lacing; MPEG Xing/Info (+LAME/LAV trim & CRC16) and VBRI; **11 tests**; `audio_parity.py`: 137 (129 accepted, 8 rejected). Minor caveats: `mp3_sample_count` returns `.None` for raw MP3s with `<= 16` frames & `<= 16,384` bytes ([containers.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_utils_audio/containers.blood#L1020-L1037)); `ogg_sample_count` ignores `pre_skip` (`let _ = pre_skip`, line 365). |
| `codex_aws_auth` | `validate_aws_profile` ignored args; broken provider injection; dropped transport/config; 2 tests | **MOSTLY FIXED** *(partial runtime)* | Added `AwsCredentialsProvider` service layer, `load_with_credentials_provider`, `load_with_provider_callback`, `sign_with_provider_at`, `build_credential_transport_config`, `credentials_provider_error`, INI/cycle/`role_arn`/`sso_session`/`credential_process`/policy validation in `validate_aws_profile`, `O(n log n)` query sort & pre-sized SigV4 buffers; **11 tests**; `aws_auth_parity.py`: 54 (30 accepted, 24 rejected). **Remaining gap**: `profile_keys()` still only reads static INI keys at signing time (no live STS AssumeRole, WebIdentity, SSO token exchange, IMDS, ECS, or `credential_process` execution). |
| `codex_file_system` | Missing streaming APIs; serial metadata batch; 2 tests | **FIXED** | Added `FileSystemReadStream`, `read_file_stream`, `write_file_stream`, `validate_write_stream_chunks`, and bounded `MAX_CONCURRENT_PROBES = 256` `resolve_metadata_batch` with `scope`/`fork`/`Mutex` ([metadata_batch.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_file_system/metadata_batch.blood#L3-L65)); **12 tests**; `file_system_parity.py`: 124 (77 accepted, 47 rejected). |

#### Round 2 Spot-Check of the 13 Newly Added Crates

| Crate | Blood non-test LOC | Rust non-test LOC | Ratio | Tests (B / R) | Assessment |
| --- | ---: | ---: | ---: | ---: | --- |
| `codex_git_utils` | 3,772 | 3,545 | 1.06× | 13 / 59 | Real git/baseline/worktree/apply/status; `allow_ffi` only via `codex_utils_pty` |
| `codex_state` | 6,655 | 13,926 | **0.48×** | 19 / 270 | Safe SQL escaping (`CAST(X'$hex' AS TEXT)`), real schema/migrations/runtime, **but shells out to `/usr/bin/sqlite3` per query**; 0.48× ratio needs deeper audit |
| `codex_network_proxy` | 6,955 | 18,290 | **0.38×** | 22 / 424 | Real loopback listener, HTTP/SOCKS5 handlers, credential broker, hooks crypto, policy state; 0.38× ratio (Windows ingress omitted, check full TLS MITM leaf-cert termination) |
| `codex_api` | 9,595 | 9,968 | 0.96× | 20 / 263 | Full endpoints/auth/SSE/WS/images/realtime surface; thin tests vs Rust |
| `codex_shell_command` | 5,395 | 4,537 | 1.19× | 13 / 202 | Real bash/powershell/shlex/command_safety/shell_snapshot parsers |
| `codex_code_mode_protocol` | 4,329 | 2,340 | 1.85× | 13 / 40 | Full description/session/runtime/schema types |
| `codex_guardian_context` | 9,032 | 9,015 | 1.00× | 20 / 87 | Substantial 1:1 port |
| `codex_agent_identity` | 1,339 | 565 | 2.37× | 9 / 16 | Real crypto/JWT verification |
| `codex_workload_identity` | 1,811 | 1,105 | 1.64× | 10 / 23 | Real SPIFFE/grant/exchange/assertion |
| `codex_execpolicy` | 4,022 | 971 | 4.14× | 13 / 7 | Includes full Starlark parser/eval (`starlark.blood`, still has `O(n²)` insertion sort at line 2795) |
| **`codex_v8_poc`** | **23** | **25** *(427 w/ tests)* | 0.92× | 4 / 12 | **STUB / HARDCODED**: [lib.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_v8_poc/lib.blood#L1-L18) hardcodes `"15.2.124.1-rusty"` and `false`; zero V8 linkage, JS eval, typed arrays, microtask queue, or `crdtp` |
| `codex_tcp_tunnel` | 1,524 | 1,093 | 1.39× | 8 / 18 | Real HTTP/2, WS, transport, wire framing |
| `codex_responses_api_proxy` | 1,385 | 1,337 | 1.04× | 9 / 33 | Real args/auth/dump/github_oidc/read_api_key |

Total unit tests across the 13 new crates: **`155` Blood vs `1,357` Rust (`~11%`)**.

### 2. Quality & Parity (72 / 100 · +22 vs Round 1)
- **Wins**: `blood test` green (`886/886`, `0` refused); **0 / 100** zero-test crates in `crates/`; `641` total `test "..."` blocks; `549/549` SHA-256 source pins verified clean; `NOTICE` fixed everywhere (`d4f8414efa`); clean idioms across `603` files / `142,294` LOC (`needs=1252`, `fails=3582`, `defer=435`, `move=8885`, `service=116`, `layer=99`, `allow_ffi=3`).
- **Deductions**: **`r2b-parity` `cargo +1.99.1 test` regression (`190 passed; 1 failed` at `src/package_contract.rs:113`)**; `codex_v8_poc` hardcoded stub passing `v8_poc_parity.py` 4/4; `codex_aws_auth` static-only `profile_keys()`; thin test density in new crates (~11% of Rust); `0` tests in `bindings/{codex_bwrap,codex_utils_rustls_provider}`; hardcoded `libcurl` ABI constants in `native/http_driver.c` (works today, brittle across ABI versions); minor audio edge cases (`mp3_sample_count` ≤16 frames, `ogg_sample_count` `pre_skip`).

### 3. Acceleration & Performance (58 / 100 · +34 vs Round 1)
- **Wins**: Linux x86-64 Blood-vs-Rust suite shipped ([benchmarks/linux-x86_64-vs-rust.json](file:///nvme0n1-disk/code/cib-publish-parity/benchmarks/linux-x86_64-vs-rust.json)); `./cib` cold start cut **2.8×–4.3×** (`2.08–3.02ms`, real RSS `2.8 MiB`); `bench_runner` binary **0.52×** Rust (`538,968B` vs `1,036,456B`); `sigv4` **1.493×** faster than Rust (`166.976ms` vs `249.228ms`); all 4 Round-1 `O(n²)` sorts fixed; audio LRU cache & 256-way metadata batching wired.
- **Defects & Optimization Targets**:
  - **Bogus RSS in `benchmarks/linux-x86_64-vs-rust.json`**: all 8 entries report identical `15,925,248` bytes because [tools/bench_vs_rust.py](file:///nvme0n1-disk/code/cib-publish-parity/tools/bench_vs_rust.py#L39) uses `os.wait4(proc.pid, 0)`, which captures the Python parent's inherited `ru_maxrss` across `fork()`. Actual `./cib` RSS is **`2,949,120` bytes**.
  - **Asymmetric `black_box` in `bench_features`**: [tools/bench_vs_rust.py](file:///nvme0n1-disk/code/cib-publish-parity/tools/bench_vs_rust.py#L219) wraps Rust's `flags[...]` lookup in `black_box()` inside the 2M-iteration loop with no Blood barrier, invalidating the headline `11.08×` claim (`4.823ms` vs `53.437ms`) until fixed symmetrically.
  - **`fuzzy` is `0.506×` vs Rust** (`167.741ms` vs `84.851ms`): [crates/codex_utils_fuzzy_match/lib.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_utils_fuzzy_match/lib.blood#L7-L51) allocates **3 unreserved heap `Vec`s per call**, runs 50+ Unicode range branches in `fold_scalar` with **no ASCII fast path**, and calls `sort_unstable()` + `dedup()` on already-monotonic indices.
  - **`truncate` is `0.566×` vs Rust** (`385.481ms` vs `218.314ms`): optimize byte/boundary scan and output buffer pre-allocation.
  - **Missing benchmark workloads**: `file_search`, JSON/`codex_protocol` codec, `codex_history` compaction/reconciliation, `codex_utils_audio` cache hit vs miss, and `codex_state` SQLite throughput (currently spawning `/usr/bin/sqlite3` per query).
  - **Remaining `O(n²)` insertion sort**: `crates/codex_execpolicy/starlark.blood:2795`.

### 4. Open-Source Subdependencies & GitHub Publication (76 / 100 · +44 vs Round 1)
- **Wins**: **102 / 102** `blood-codex-*` repos are **PUBLIC** on GitHub (exact match to `subdeps.json`, 0 missing, 0 extra); **102 / 102** packages ship `README.md`, `LICENSE`, `NOTICE` (`d4f8414efa`), and `package.blood` (including both `bindings/` dirs); `SUBDEPS.md` published; both monorepo and `rust2blood` pushed & clean.
- **Concrete Defects**:
  - **4 dead 404 GitHub links across 6 published READMEs**: [tools/publish_subdeps.py](file:///nvme0n1-disk/code/cib-publish-parity/tools/publish_subdeps.py#L55) blindly generates `https://github.com/lee101/blood-{dep}` even for Blood built-in/ecosystem deps (`http`, `image`, `tls`, `tls.io`), breaking READMEs in `codex_api`, `codex_http_client`, `codex_responses_api_proxy`, `codex_tcp_tunnel`, `codex_utils_image`, and `codex_websocket_client`.
  - **49 / 102 dep-bearing repos are not standalone-buildable**: repos like `blood-codex-api` omit `workspace.blood` and pinned git dep URLs while instructing users to run `blood check && blood test`.
  - `80 / 182` packages remain unported/unpublished; `2` binding repos have `0` tests; no tagged `v0.1.0` releases or Blood registry index; unpruned merged PR #1 branches remain on both main repos.

---

## Round 2 Neon Battle Plan (Prioritized)

1. **[P1 · quality] Fix the `r2b-parity` `cargo +1.99.1 test` regression**
   - Fix `src/package_contract.rs` so default `dependencies()` still rejects unexpected `kind == "build"` / `target` deps (or explicitly models & tests build deps separately), achieving **191/191+ passing (exit `0`)** before every push.
2. **[P2 · completeness] Land the 7 active WIP crates and drive through the remaining 80 / 182**
   - Commit/pin/test/parity-verify `config`, `otel`, `secrets`, `worktree`, `skills`, `prompts`, `utils_cli` → `codex-login` (32), `codex-model-provider` (23), `codex-rollout`, `codex-app-server-protocol` (17), `codex-extension-api` (18), `codex-exec-server` (21), `codex-tools` (14), `codex-analytics` (12) → `codex-core` (21), `codex-mcp`, `codex-sandboxing`, `codex-tui`, `codex-app-server`, `codex-cli`.
3. **[P3 · completeness] Fix `codex_v8_poc` stub & `codex_aws_auth` live credential exchange**
   - Back `codex_v8_poc` with real V8/`crdtp` bindings (or honestly exclude it from non-stub counts); implement live STS/WebIdentity/SSO/IMDS/ECS/`credential_process` exchange in `codex_aws_auth`'s `profile_keys()`.
4. **[P4 · performance] Repair `bench_vs_rust.py` methodology & beat Rust on `fuzzy` and `truncate`**
   - Measure true child peak RSS (not inherited Python `fork()` `ru_maxrss`); remove asymmetric inside-loop `black_box()` in `bench_features`; add ASCII fast path + zero/pre-sized allocs + drop redundant sort/dedup in `codex_utils_fuzzy_match` (`0.51× → ≥1.0×`); optimize `codex_utils_output_truncation` (`0.57× → ≥1.0×`); add `file_search`, JSON/protocol codec, history compaction, audio cache hit/miss, and `codex_state` SQLite benchmarks; replace `codex_execpolicy/starlark.blood:2795` insertion sort; consider `dlopen("libsqlite3.so.0")` instead of spawning `/usr/bin/sqlite3` per query.
5. **[P5 · opensource_github] Fix 404 README links, standalone buildability, tests & releases**
   - Fix `tools/publish_subdeps.py:55` for `http`, `image`, `tls`, `tls.io`; add `workspace.blood`/git dep pinning (or honest monorepo-workspace docs) to the 49 dep-bearing repos and verify fresh standalone clones pass `blood check && blood test`; add tests to `codex_bwrap` and `codex_utils_rustls_provider`; prune merged PR #1 branches; cut `v0.1.0` releases.
6. **[P6 · quality] Deepen tests & parity audits on the 13 new crates**
   - Expand Blood unit tests from `155` toward Rust's `1,357` (especially `codex_api` 20/263, `codex_state` 19/270, `codex_network_proxy` 22/424, `codex_shell_command` 13/202), verify `codex_state` (0.48×) and `codex_network_proxy` (0.38×) module coverage, and double-check `mp3_sample_count` (≤16 frames) and `ogg_sample_count` `pre_skip` vs Symphonia.
7. **[P7 · completeness] Wire the 34 unlinked ported crates into `cib` and retire `cib agent`**
   - Link the 34 unlinked crates into root `package.blood` and migrate `cib` subcommands onto native Blood execution.
