# Codex Infinity Blood (cib)

A native Blood CLI and an incremental port of [Codex Infinity](https://github.com/lee101/codex-infinity). The first version compiles 34 Rust functions to Blood. Native commands run offline. Interactive sessions, model inference, execution, authentication, sandboxing and autonomous continuation still use a separately installed Rust Codex Infinity executable.

## Build speed and footprint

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

Run `make bench` on macOS or Linux with Python 3.9+ to print JSON. Each trial copies the package to a temporary directory with an empty Blood cache, disables the compiler daemon and runs Blood 0.0.24 with default build settings. The OS file cache stays warm. The harness invokes `blood build -o cib` directly even for unchanged builds. It then changes a help string and checks the rebuilt binary for that change.

Times include process launch. Peak resident memory comes from the OS via `wait4` and does not sum simultaneous processes. Timing depends on machine load. See the raw samples for [macOS arm64](benchmarks/macos-arm64.json) and [Linux x86-64](benchmarks/linux-x86_64.json).

## Build

Install [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24) and put `blood` on PATH. The generated source and test vectors are checked in. Building the CLI itself needs neither Rust nor a Codex checkout.

```sh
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

The default backend name is `codex-infinity`. Use `CIB_CODEX` for one trusted executable path without flags. The CLI passes arguments directly and inherits the terminal and environment. It does not add approval or sandbox flags. Arguments outside the native command set go to the backend, including ordinary prompts. Use `cib agent` for the interactive interface or to escape a native command name. Normal agent requests may use network access and incur charges. Avoid configuring the backend to invoke cib recursively.

## Regenerate from trusted source

Use Python 3.9+, a 64-bit Rust toolchain and sibling directories named `rust2blood`, `codex-infinity` and `codex-infinity-blood`. The reference Codex revision is recorded in NOTICE.

```sh
cargo build --locked --release --manifest-path ../rust2blood/Cargo.toml
make generate
make check test
blood lint
```

Override `CODEX_RS` and `RUST2BLOOD` for other layouts. `make generate` translates the selected functions in `port.tsv` into `generated.blood`. It also compiles and **executes** the original selected Rust functions with rustc to produce 116 reference cases in `parity.blood`. Only regenerate from trusted sources. The fixture extractor assumes the reviewed functions retain their source layout. Review diffs before refreshing expected results.

The initial audit examined 38,511 file-level Rust function declarations, including tests. Only 34 passed the initial syntax filter, many of them defaults. Methods inside impls, macro expansions and nested modules are outside that count. This remains an experimental partial port. Blood is pre-alpha.

## License

Apache-2.0. See LICENSE and NOTICE for attribution.
