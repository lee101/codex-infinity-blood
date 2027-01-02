# codex_plugin (`blood-codex-plugin`)

Open-source native Blood library port of Rust [`codex-plugin`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_plugin` (`0.1.0`)
- **Upstream Cargo crate**: `codex-plugin` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 18 public types/services, 28 public functions (512 lines of Blood)
- **Unit tests**: 6 Blood `test` blocks

## Dependencies

- `codex_core_plugin_common` (`https://github.com/lee101/blood-codex-core-plugin-common`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_path_uri` (`https://github.com/lee101/blood-codex-utils-path-uri`)
- `codex_utils_plugins` (`https://github.com/lee101/blood-codex-utils-plugins`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_plugin`):

```sh
blood check
blood test codex_plugin
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
