# codex_protocol (`blood-codex-protocol`)

Open-source native Blood library port of Rust [`codex-protocol`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_protocol` (`0.1.0`)
- **Upstream Cargo crate**: `codex-protocol` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 601 public types/services, 798 public functions (34604 lines of Blood)
- **Unit tests**: 80 Blood `test` blocks

## Dependencies

- `codex_async_utils` (`https://github.com/lee101/blood-codex-async-utils`)
- `codex_execpolicy_rules` (`https://github.com/lee101/blood-codex-execpolicy-rules`)
- `codex_extension_items` (`https://github.com/lee101/blood-codex-extension-items`)
- `codex_http_client` (`https://github.com/lee101/blood-codex-http-client`)
- `codex_network_policy_types` (`https://github.com/lee101/blood-codex-network-policy-types`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_cached_str` (`https://github.com/lee101/blood-codex-utils-cached-str`)
- `codex_utils_image` (`https://github.com/lee101/blood-codex-utils-image`)
- `codex_utils_json_equality` (`https://github.com/lee101/blood-codex-utils-json-equality`)
- `codex_utils_model_facing_id` (`https://github.com/lee101/blood-codex-utils-model-facing-id`)
- `codex_utils_path_uri` (`https://github.com/lee101/blood-codex-utils-path-uri`)
- `codex_utils_redacted_string` (`https://github.com/lee101/blood-codex-utils-redacted-string`)
- `codex_utils_string` (`https://github.com/lee101/blood-codex-utils-string`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_protocol`):

```sh
blood check
blood test codex_protocol
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
