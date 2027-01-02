# codex_keyring_store (`blood-codex-keyring-store`)

Open-source native Blood library port of Rust [`codex-keyring-store`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_keyring_store` (`0.1.0`)
- **Upstream Cargo crate**: `codex-keyring-store` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 12 public types/services, 22 public functions (407 lines of Blood)
- **Unit tests**: 3 Blood `test` blocks

## Dependencies

- None (pure Blood `std`)

## Check & Test

Standalone workspace included (`workspace.blood`); run directly from this repository:

```sh
blood check
blood test codex_keyring_store
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
