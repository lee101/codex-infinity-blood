# codex_websocket_client (`blood-codex-websocket-client`)

Open-source native Blood library port of Rust [`codex-websocket-client`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_websocket_client` (`0.1.0`)
- **Upstream Cargo crate**: `codex-websocket-client` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 8 public types/services, 15 public functions (879 lines of Blood)
- **Unit tests**: 5 Blood `test` blocks

## Dependencies

- `codex_http_client` (`https://github.com/lee101/blood-codex-http-client`)
- `http` (Blood registry package)
- `tls` (Blood registry package)
- `tls.io` (Blood registry package)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_websocket_client`):

```sh
blood check
blood test codex_websocket_client
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
