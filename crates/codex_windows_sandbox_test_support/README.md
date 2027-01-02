# codex_windows_sandbox_test_support (`blood-codex-windows-sandbox-test-support`)

Open-source native Blood library port of Rust [`codex-windows-sandbox-test-support`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_windows_sandbox_test_support` (`0.1.0`)
- **Upstream Cargo crate**: `codex-windows-sandbox-test-support` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 1 public types/services, 4 public functions (138 lines of Blood)
- **Unit tests**: 3 Blood `test` blocks

## Dependencies

- None (pure Blood `std`)

## Check & Test

Standalone workspace included (`workspace.blood`); run directly from this repository:

```sh
blood check
blood test codex_windows_sandbox_test_support
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
