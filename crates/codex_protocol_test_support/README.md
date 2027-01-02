# codex_protocol_test_support (`blood-codex-protocol-test-support`)

Open-source native Blood library port of Rust [`codex-protocol-test-support`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_protocol_test_support` (`0.1.0`)
- **Upstream Cargo crate**: `codex-protocol-test-support` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 0 public types/services, 0 public functions (40 lines of Blood)
- **Unit tests**: 2 Blood `test` blocks

## Dependencies

- `codex_context_fragments` (`https://github.com/lee101/blood-codex-context-fragments`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_protocol_test_support`):

```sh
blood check
blood test codex_protocol_test_support
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
