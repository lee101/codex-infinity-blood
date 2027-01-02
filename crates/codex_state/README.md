# codex_state (`blood-codex-state`)

Open-source native Blood library port of Rust [`codex-state`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_state` (`0.1.0`)
- **Upstream Cargo crate**: `codex-state` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 85 public types/services, 342 public functions (7249 lines of Blood)
- **Unit tests**: 19 Blood `test` blocks

## Dependencies

- `codex_file_system` (`https://github.com/lee101/blood-codex-file-system`)
- `codex_history` (`https://github.com/lee101/blood-codex-history`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_model_facing_id` (`https://github.com/lee101/blood-codex-utils-model-facing-id`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_state`):

```sh
blood check
blood test codex_state
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
