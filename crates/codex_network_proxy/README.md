# codex_network_proxy (`blood-codex-network-proxy`)

Open-source native Blood library port of Rust [`codex-network-proxy`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_network_proxy` (`0.1.0`)
- **Upstream Cargo crate**: `codex-network-proxy` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 88 public types/services, 246 public functions (7624 lines of Blood)
- **Unit tests**: 22 Blood `test` blocks

## Dependencies

- `codex_network_policy_types` (`https://github.com/lee101/blood-codex-network-policy-types`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_home_dir` (`https://github.com/lee101/blood-codex-utils-home-dir`)
- `codex_utils_path_uri` (`https://github.com/lee101/blood-codex-utils-path-uri`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_network_proxy`):

```sh
blood check
blood test codex_network_proxy
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
