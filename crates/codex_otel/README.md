# codex_otel (`blood-codex-otel`)

Open-source native Blood library port of Rust [`codex-otel`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_otel` (`0.1.0`)
- **Upstream Cargo crate**: `codex-otel` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 67 public types/services, 297 public functions (7554 lines of Blood)
- **Unit tests**: 21 Blood `test` blocks

## Dependencies

- `codex_api` (`https://github.com/lee101/blood-codex-api`)
- `codex_http_client` (`https://github.com/lee101/blood-codex-http-client`)
- `codex_http_headers_helper` (`https://github.com/lee101/blood-codex-http-headers-helper`)
- `codex_model_provider_info` (`https://github.com/lee101/blood-codex-model-provider-info`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_process` (`https://github.com/lee101/blood-codex-utils-process`)
- `codex_utils_stream_parser` (`https://github.com/lee101/blood-codex-utils-stream-parser`)
- `codex_utils_string` (`https://github.com/lee101/blood-codex-utils-string`)
- `http` (Blood registry package)
- `tls` (Blood registry package)
- `tls.io` (Blood registry package)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_otel`):

```sh
blood check
blood test codex_otel
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
