# codex_features (`blood-codex-features`)

Open-source native Blood library port of Rust [`codex-features`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_features` (`0.1.0`)
- **Upstream Cargo crate**: `codex-features` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 45 public types/services, 42 public functions (1512 lines of Blood)
- **Unit tests**: 6 Blood `test` blocks

## Dependencies

- `codex_network_policy_types` (`https://github.com/lee101/blood-codex-network-policy-types`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_utils_redacted_string` (`https://github.com/lee101/blood-codex-utils-redacted-string`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_features`):

```sh
blood check
blood test codex_features
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
