# Helium Judge Audit Scorecard — Round 1

- **Timestamp (UTC)**: `2027-01-02T03:27:00Z`
- **Verdict**: **FAIL**
- **Overall Weighted Score**: **39 / 100** (exact: `39.05`)
- **Packages Passing Audit**: **89 / 182** (`86` verified without newly uncovered stubs/dropped core modules)
- **Audited Commits**:
  - `lee101/codex-infinity-blood`: `9262498afd23f23d2877f7cf3d0e03c958292858` (clean, pushed to `origin/main`)
  - `lee101/rust2blood`: `3260d1cd225ea58d2f39818733e11f5be9d77903` (clean, pushed to `origin/main`)
  - `codex-parity-reference/codex-rs`: `d4f8414efa` (182 Cargo workspace members verified via `cargo +1.99.1 metadata`)

## Pillar Scores

| Pillar | Weight | Score | Passing Bar | Status |
| --- | ---: | ---: | ---: | --- |
| Migration Completeness (`completeness`) | 35% | **45** / 100 | ≥ 95 | FAIL (-50) |
| Correctness, Parity & Native Blood Quality (`quality`) | 25% | **50** / 100 | ≥ 92 | FAIL (-42) |
| Acceleration & Performance (`performance`) | 25% | **24** / 100 | ≥ 90 | FAIL (-66) |
| Open-Source Subdependencies & GitHub Publication (`opensource_github`) | 15% | **32** / 100 | ≥ 95 | FAIL (-63) |
| **Overall** | 100% | **39** / 100 | — | **FAIL** |

Calculation: `45*0.35 + 50*0.25 + 24*0.25 + 32*0.15 = 15.75 + 12.50 + 6.00 + 4.80 = 39.05`.

---

## Executed Verification Commands & Results

1. **Blood version & check**: `blood 0.0.24 (store vintage #e480e909)`; `blood check` → `ok: check` (`0.114s`, exit `0`).
2. **Targeted tests (4 new crates)**: `blood test codex_file_system codex_history codex_utils_audio codex_aws_auth` → `picked=8 executed=6 passed=8 failed=0 skipped=0 refused=0 cached=2` (`6.18s`, exit `0`).
3. **Full workspace tests**: `blood test` → **EXIT `2`**:
   ```
   listed=0 picked=644 executed=397 passed=399 failed=0 skipped=0 refused=245 cached=2
   ```
   All `245` root `codex_infinity_blood` tests were refused with:
   ```
   [lower] rejected emit: cc exit 1: /nvme0n1-disk/code/cib-publish-parity/native/http_driver.c:3:10: fatal error: 'curl/curl.h' file not found
   ```
   Runtime `libcurl.so.4` is present, but `curl/curl.h` / `pkg-config libcurl` dev headers are missing on this host — and root `package.blood` unconditionally compiles `native/http_driver.c` + `libs: ["curl"]`, breaking even pure-Blood root tests and blocking local `cib` rebuilds.
4. **`r2b-parity` test suite**: `RUSTUP_TOOLCHAIN=1.99.1 cargo test` → **EXIT `0`** (`tests/port.rs`: 2 passed, `tests/predicate_cast.rs`: 3 passed, `tests/translate.rs`: 10 passed, `tests/workspace.rs`: 7 passed, doc-tests: 0).
5. **Source-pin SHA-256 verification**: All 7 `Source::Pinned` packages in `r2b-parity/src/*/sources.sha256` matched `codex-parity-reference/codex-rs` with **0 mismatches** (`aws_auth`: 8, `features`: 7, `file_system`: 8, `history`: 20, `model_provider_info`: 7, `protocol`: 99, `utils_audio`: 5 = **154/154 files OK**).
6. **4 new Rust-vs-Blood differential parity harnesses** (`RUSTUP_TOOLCHAIN=1.99.1`):
   - `tools/file_system_parity.py`: `124 Rust comparisons, 77 accepted, 47 rejected` (exit `0`)
   - `tools/history_parity.py`: `42 Rust comparisons, 37 accepted, 5 rejected` (exit `0`)
   - `tools/audio_parity.py`: `65 Rust comparisons, 65 accepted, 0 rejected` (exit `0`)
   - `tools/aws_auth_parity.py`: `14 Rust comparisons, 14 accepted, 0 rejected` (exit `0`)
7. **GitHub remote & public subdep check**:
   - `git ls-remote origin` confirms `lee101/codex-infinity-blood` (`9262498`) and `lee101/rust2blood` (`3260d1c`) are pushed and PUBLIC.
   - `gh repo list lee101 --limit 1000` (985 repos): **0** standalone public Blood subdependency repos exist for `codex-*`.
   - Note: stale open PR branches remain (`blood-publish-parity` at `55d7627` and `translate-provider-connectors` at `37a8e78`).

---

## Deep Audit Findings by Pillar

### 1. Completeness (45 / 100)
- `89 / 182` packages pass standalone translation/link audit (`PORTS.md`, `.migration/standalone-packages.tsv`), with `93 / 182` still missing.
- Deducting the **3 newly added crates with concrete stubs or dropped core functionality** yields `86 / 182 * 90 = 42.53` base points + `2.5 / 10` for native offline `cib` helpers/chat/exec/patch = **45**.
- **Top unported fan-in blockers**: `codex-login` (32), `codex-config` (31), `codex-otel` (27), `codex-model-provider` (23), `codex-api` (21), `codex-core` (21), `codex-exec-server` (21), `codex-extension-api` (18), `codex-app-server-protocol` (17), `codex-state` (16).
- **`cib` is still a Rust wrapper for agentic Codex**: `cib --help` confirms `agents`, `exec`, `review`, `login`, `logout`, `mcp`, `infinity`, `plugin`, `app-server`, `remote-control`, `sandbox`, `debug`, `resume`, `queue`, `archive`, `delete`, `exec-server`, and `features` still delegate to `cib agent` (`CIB_CODEX`).
- **21 of 89 ported crates are not linked into root `package.blood`** (19 in `crates/` plus 2 in `bindings/`).
- The checked-in `./cib` binary is stale (`Dec 30 13:12`, `3.6M` stripped).

#### Crate-by-Crate Audit of the 4 Newly Added Packages

- **`codex_history`** (`2,995` LOC Blood vs `5,968` LOC Rust):
  - **CRITICAL STUB**: [rollout.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_history/rollout.blood#L928-L929) — `RolloutLine.from_json` and `RolloutLine.from_json_at` unconditionally fail with `fail wire_error(0,"RolloutLine")`. `tools/history_parity.py` never tested `RolloutLine` deserialization.
  - Note (verified accurate vs Rust): `context_ids_from_rollout` ignores `_records`, which matches Rust `history/src/initial_context_ids.rs:51-53` verbatim — no penalty here.
  - Only **2** Blood unit tests vs **44** Rust `#[test]` functions.
- **`codex_utils_audio`** (`997` LOC Blood vs `1,140` LOC Rust):
  - **FAKE CACHE**: [lib.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_utils_audio/lib.blood#L154-L156) — `cached_audio_sample_count` computes `let _digest = codex_utils_cache.sha1_digest(...)`, **throws it away**, and re-decodes every call even though `codex_utils_cache` already provides `BlockingLruCache<DigestKey, OnceCell<V>>`!
  - **DROPPED FORMAT / DEAD CODE**: [containers.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_utils_audio/containers.blood#L437-L443) — `decoded_sample_count` **drops `audio/webm`**, returning `.None` (Rust handles MKV/WebM Opus packets). `opus_packet_samples` (lines 20–52) is dead code.
  - `mp3_sample_count` assumes constant `spf`/`sr` from the first frame for all frames and ignores Xing/VBRI headers; `estimate_inline_audio_context_tokens` calls uncached `decode_audio` directly.
  - Only **2** Blood tests vs **15** Rust tests. `audio_parity.py` passes only `b"abc"` for MP3, M4A, OGG, and WebM (`0` rejected cases!).
- **`codex_aws_auth`** (`731` LOC Blood vs `1,314` LOC Rust):
  - **STUBBED VALIDATION**: [discovery.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_aws_auth/discovery.blood#L159-L161) — `validate_aws_profile(profile, _aws_region, _factory)` ignores both `_aws_region` and `_factory`, checking only local INI `profile_keys`.
  - **BROKEN API / DROPPED TRANSPORT**: [lib.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_aws_auth/lib.blood#L77-L96) — `load_with_credentials_provider` takes no provider and sets `ctx.source = .External`, which always fails with `.MissingCredentialsProvider`. Rust `transport.rs` (119 LOC) and `config.rs` (43 LOC) are completely dropped (no `HttpClientFactory` credential transport, SSO, AssumeRole, IMDS, ECS, OIDC, or `credential_process`), and `credentials_provider_error()` is missing.
  - Only **2** Blood tests vs **11** Rust tests. `aws_auth_parity.py` has only `14` cases (`0` rejected) and never tests `validate_aws_profile`, `load_profile`, `load_with_credentials_provider`, `sign_at`, network policy denial, or malformed/missing credentials.
- **`codex_file_system`** (`1,274` LOC Blood vs `1,420` LOC Rust):
  - Strongest of the 4, with real `LocalLogsDir` locking, `is_nfs` mountinfo inspection, upward marker search, and sandbox wire serde (`77` accepted / `47` rejected Rust comparisons).
  - **DROPPED STREAMING**: `read_file_stream`, `write_file_stream`, and `FileSystemReadStream` are missing from `ExecutorFileSystem` / `FileSystemEnvironmentAccessor`.
  - **SERIALIZED BATCHING**: [metadata_batch.blood](file:///nvme0n1-disk/code/cib-publish-parity/crates/codex_file_system/metadata_batch.blood#L19-L30) loops serially instead of Rust's `MAX_CONCURRENT_PROBES = 256`.
  - Only **2** Blood tests.

### 2. Quality & Parity (50 / 100)
- **Wins**: Clean `needs` (`737`), `fails` (`2,620`), `defer` (`267`), `move` (`5,737`), `service` (`83`), `layer` (`35`) idiom usage; `allow_ffi` strictly limited to 2 PTY consumer packages (`codex_plugin_host`, `codex_realtime_webrtc`); `154/154` SHA-256 source pins verified clean; `r2b-parity` Cargo tests green; all `399` crate unit tests pass.
- **Failures**: `blood test` fails (`EXIT 2`, **245/644 refused** due to `curl/curl.h`); **30/87** crates (`34.5%`) have **zero** `test "..."` declarations; shallow parity oracles miss stubs and real audio formats; root `NOTICE` line 10 references stale upstream commit `b9ed713c7527d7ddeb03055400510acf799811a2` instead of `d4f8414efa2653d7976e0537cb85b5cf4fedd408`.

### 3. Acceleration & Performance (24 / 100)
- **No Linux x86-64 Blood-vs-Rust benchmarks exist**: Out of 15 files in `benchmarks/`, 12 never mention Rust; only `prompt-prefix-macos-arm64.json` has actual Rust comparison cases (macOS arm64 only). `benchmarks/linux-x86_64.json` has zero Rust numbers and is stale.
- **No Rust release baseline built**: `/nvme0n1-disk/code/codex-parity-reference/codex-rs/target/` does not exist.
- **Live regression vs stale Linux benchmark** (10 warmed runs on checked-in Dec 30 `cib`):
  - `cib --version`: `8.575ms`
  - `cib --help`: `8.832ms`
  - `cib tokens "Hello, world!"`: **`8.870ms`** (vs `1.744ms` in `benchmarks/linux-x86_64.json` — **5.1× slower**)
  - `cib fuzzy fs crates/codex_file_system/sandbox.blood`: `9.241ms`
  - Binary size: **`3,725,768` bytes** (vs `555,424` bytes in `benchmarks/linux-x86_64.json` — **6.7× larger**; OpenSSL 3 89-crate probe is `16,658,344` bytes and builds in `10.6131s`).
- **Concrete hot-path bugs in new crates**:
  - Fake SHA-1 discard in `codex_utils_audio.cached_audio_sample_count` (strictly slower than uncached!)
  - Serial `resolve_metadata_batch` instead of 256-way concurrency
  - **4 `O(n²)` insertion sorts**: `codex_aws_auth/signing.blood:154`, `codex_history/retained_context.blood:376`, `codex_history/retained_context.blood:641`, `codex_history/reconciled_retained_context.blood:90`
  - Byte-by-byte string appends without capacity reservation in `codex_aws_auth/signing.blood` (`hex_lower`, `percent_encode`, `ascii_lower`, `collapse_header_value`).

### 4. Open-Source Subdependencies & GitHub Publication (32 / 100)
- **Good**: Both `lee101/codex-infinity-blood` and `lee101/rust2blood` are PUBLIC, clean, pushed to GitHub (`origin/main`), with root `LICENSE` (Apache-2.0), `NOTICE`, `LICENSES/`, and `README.md`. All `87/87` dirs in `crates/` have `package.blood`.
- **Missing**:
  - `README.md`: **0 / 87** crates
  - `LICENSE`: **0 / 87** crates
  - `NOTICE`: **1 / 87** crates
  - Standalone `package.blood` for `bindings/codex_bwrap` and `bindings/codex_utils_rustls_provider`: **0 / 2**
  - Standalone public GitHub repos under `lee101/*` for Blood subdeps: **0 / 89** (out of 985 repos)
  - Published Blood package index / versioned releases: **none**
  - Root `NOTICE` upstream commit hash is stale (`b9ed713c...` vs `d4f8414efa`).

---

## Neon Battle Plan (Prioritized)

1. **[P1 · quality] Unblock full `blood test` & local `cib` rebuild**
   - Decouple `native/http_driver.c` + `libs: ["curl"]` from root `package.blood` into an optional adapter package (or provision `libcurl` headers cleanly) so `blood test` executes **644/644** with `0` refused (exit `0`) and `./cib` rebuilds from `HEAD`.
2. **[P2 · quality] Eliminate all stubs/dropped modules in the 4 newly ported crates**
   - `codex_history`: implement `RolloutLine.from_json`/`from_json_at` + add round-trip cases to `history_parity.py`.
   - `codex_utils_audio`: wire `cached_audio_sample_count` to `codex_utils_cache.BlockingLruCache`, implement WebM/MKV Opus duration using `opus_packet_samples`, fix mixed-frame MP3 & Xing/VBRI, add real WAV/MP3/M4A/OGG/WebM fixtures to `audio_parity.py`.
   - `codex_aws_auth`: implement real `validate_aws_profile`, `HttpClientFactory` credential transport/config chain, provider injection matching Rust `load_with_credentials_provider`, and negative/policy tests in `aws_auth_parity.py`.
   - `codex_file_system`: add streaming read/write APIs and concurrent metadata batching.
3. **[P3 · completeness] Attack the top 10 fan-in Cargo blockers toward 182/182**
   - Source-pinned `r2b-parity` waves: `codex-git-utils`, `codex-network-proxy`, `codex-shell-command`, `codex-secrets`, `codex-state`, `codex-workload-identity`, `codex-agent-identity` → `codex-config`, `codex-api`, `codex-otel`, `codex-login`, `codex-rollout`, `codex-app-server-protocol`, `codex-model-provider`, `codex-exec-server`, `codex-extension-api` → `codex-core`, `codex-mcp`, `codex-sandboxing`, `codex-tui`, `codex-app-server`, `codex-cli`.
4. **[P4 · quality] Close the 30 zero-test crates & fix stale `NOTICE`**
   - Add unit tests to every crate in `crates/` (87/87) and expand the 4 new crates from 2 tests each to match Rust's ~70+ cases. Update `NOTICE` line 10 from `b9ed713c...` to `d4f8414efa2653d7976e0537cb85b5cf4fedd408`.
5. **[P5 · performance] Ship real Linux x86-64 Blood-vs-Rust benchmarks & optimize hot paths**
   - Create `benchmarks/linux-x86_64-vs-rust.json` comparing release Blood vs `cargo +1.99.1 --release` for compile time, binary size, peak RSS, CLI cold-start, JSON/protocol codec, fuzzy match, file search, SigV4 signing, history compaction/reconciliation, audio parsing (cache hit vs miss), and feature lookup.
   - Replace all 4 `O(n²)` insertion sorts, pre-allocate SigV4 string buffers, wire the audio LRU cache, and resolve the `3.73 MB` vs `555 KB` / `8.87 ms` vs `1.74 ms` regression.
6. **[P6 · opensource_github] Open-source & publish Blood subdependencies cleanly on GitHub**
   - Add `README.md`, `LICENSE`, `NOTICE`, and `package.blood` (including `bindings/`) to every ported crate (89/89 → 182/182). Publish standalone public GitHub repos under `lee101/*` with verified `gh repo view` / `git ls-remote` refs, and clean up stale PR branches (`blood-publish-parity`, `translate-provider-connectors`).
7. **[P7 · completeness] Link all ported crates into `cib` and retire `cib agent` fallback**
   - Wire the 21 unlinked crates and future core/TUI/app-server/login/sandbox crates into root `package.blood` until every `codex-cli` subcommand runs natively in Blood.
