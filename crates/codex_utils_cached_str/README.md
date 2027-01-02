# codex_utils_cached_str (`blood-codex-utils-cached-str`)

Open-source native Blood library port of Rust [`codex-utils-cached-str`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_utils_cached_str` (`0.1.0`)
- **Upstream Cargo crate**: `codex-utils-cached-str` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 3 public types/services, 25 public functions (329 lines of Blood)
- **Unit tests**: 1 Blood `test` blocks

## Dependencies

- None (pure Blood `std`)

## Check & Test

Standalone workspace included (`workspace.blood`); run directly from this repository:

```sh
blood check
blood test codex_utils_cached_str
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
