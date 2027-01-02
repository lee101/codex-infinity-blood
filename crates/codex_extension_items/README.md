# codex_extension_items (`blood-codex-extension-items`)

Open-source native Blood library port of Rust [`codex-extension-items`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_extension_items` (`0.1.0`)
- **Upstream Cargo crate**: `codex-extension-items` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 8 public types/services, 26 public functions (584 lines of Blood)
- **Unit tests**: 1 Blood `test` blocks

## Dependencies

- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_path_uri` (`https://github.com/lee101/blood-codex-utils-path-uri`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_extension_items`):

```sh
blood check
blood test codex_extension_items
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
