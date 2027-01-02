# codex_guardian_context (`blood-codex-guardian-context`)

Open-source native Blood library port of Rust [`codex-guardian-context`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_guardian_context` (`0.1.0`)
- **Upstream Cargo crate**: `codex-guardian-context` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 92 public types/services, 214 public functions (9558 lines of Blood)
- **Unit tests**: 20 Blood `test` blocks

## Dependencies

- `codex_context_fragments` (`https://github.com/lee101/blood-codex-context-fragments`)
- `codex_history` (`https://github.com/lee101/blood-codex-history`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_thread_context_ids` (`https://github.com/lee101/blood-codex-thread-context-ids`)
- `codex_utils_output_truncation` (`https://github.com/lee101/blood-codex-utils-output-truncation`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_guardian_context`):

```sh
blood check
blood test codex_guardian_context
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
