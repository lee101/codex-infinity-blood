# codex_model_provider_info (`blood-codex-model-provider-info`)

Open-source native Blood library port of Rust [`codex-model-provider-info`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_model_provider_info` (`0.1.0`)
- **Upstream Cargo crate**: `codex-model-provider-info` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 17 public types/services, 51 public functions (1159 lines of Blood)
- **Unit tests**: 6 Blood `test` blocks

## Dependencies

- `codex_client` (`https://github.com/lee101/blood-codex-client`)
- `codex_http_client` (`https://github.com/lee101/blood-codex-http-client`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_utils_redacted_string` (`https://github.com/lee101/blood-codex-utils-redacted-string`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_model_provider_info`):

```sh
blood check
blood test codex_model_provider_info
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
