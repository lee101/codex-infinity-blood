# codex_http_headers_helper (`blood-codex-http-headers-helper`)

Open-source native Blood library port of Rust [`codex-http-headers-helper`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_http_headers_helper` (`0.1.0`)
- **Upstream Cargo crate**: `codex-http-headers-helper` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 3 public types/services, 11 public functions (172 lines of Blood)
- **Unit tests**: 2 Blood `test` blocks

## Dependencies

- `codex_utils_process` (`https://github.com/lee101/blood-codex-utils-process`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_http_headers_helper`):

```sh
blood check
blood test codex_http_headers_helper
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
