# codex_aws_auth (`blood-codex-aws-auth`)

Open-source native Blood library port of Rust [`codex-aws-auth`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_aws_auth` (`0.1.0`)
- **Upstream Cargo crate**: `codex-aws-auth` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 9 public types/services, 20 public functions (1285 lines of Blood)
- **Unit tests**: 11 Blood `test` blocks

## Dependencies

- `codex_http_client` (`https://github.com/lee101/blood-codex-http-client`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_aws_auth`):

```sh
blood check
blood test codex_aws_auth
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
