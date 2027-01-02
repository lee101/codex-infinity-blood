# codex_history (`blood-codex-history`)

Open-source native Blood library port of Rust [`codex-history`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_history` (`0.1.0`)
- **Upstream Cargo crate**: `codex-history` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 38 public types/services, 84 public functions (3235 lines of Blood)
- **Unit tests**: 13 Blood `test` blocks

## Dependencies

- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_thread_context_ids` (`https://github.com/lee101/blood-codex-thread-context-ids`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_model_facing_id` (`https://github.com/lee101/blood-codex-utils-model-facing-id`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_history`):

```sh
blood check
blood test codex_history
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
