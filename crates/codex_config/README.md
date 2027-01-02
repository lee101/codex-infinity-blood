# codex_config (`blood-codex-config`)

Open-source native Blood library port of Rust [`codex-config`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_config` (`0.1.0`)
- **Upstream Cargo crate**: `codex-config` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 283 public types/services, 374 public functions (14445 lines of Blood)
- **Unit tests**: 27 Blood `test` blocks

## Dependencies

- `codex_execpolicy_rules` (`https://github.com/lee101/blood-codex-execpolicy-rules`)
- `codex_features` (`https://github.com/lee101/blood-codex-features`)
- `codex_file_system` (`https://github.com/lee101/blood-codex-file-system`)
- `codex_git_utils` (`https://github.com/lee101/blood-codex-git-utils`)
- `codex_http_client` (`https://github.com/lee101/blood-codex-http-client`)
- `codex_model_provider_info` (`https://github.com/lee101/blood-codex-model-provider-info`)
- `codex_network_proxy` (`https://github.com/lee101/blood-codex-network-proxy`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_path` (`https://github.com/lee101/blood-codex-utils-path`)
- `codex_utils_path_uri` (`https://github.com/lee101/blood-codex-utils-path-uri`)
- `codex_utils_redacted_string` (`https://github.com/lee101/blood-codex-utils-redacted-string`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_config`):

```sh
blood check
blood test codex_config
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
