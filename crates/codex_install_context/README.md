# codex_install_context (`blood-codex-install-context`)

Open-source native Blood library port of Rust [`codex-install-context`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_install_context` (`0.1.0`)
- **Upstream Cargo crate**: `codex-install-context` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 5 public types/services, 12 public functions (230 lines of Blood)
- **Unit tests**: 1 Blood `test` blocks

## Dependencies

- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_home_dir` (`https://github.com/lee101/blood-codex-utils-home-dir`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_install_context`):

```sh
blood check
blood test codex_install_context
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
