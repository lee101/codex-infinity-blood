# codex_skills (`blood-codex-skills`)

Open-source native Blood library port of Rust [`codex-skills`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_skills` (`0.1.0`)
- **Upstream Cargo crate**: `codex-skills` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 23 public types/services, 33 public functions (10345 lines of Blood)
- **Unit tests**: 12 Blood `test` blocks

## Dependencies

- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_shell_command` (`https://github.com/lee101/blood-codex-shell-command`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_path_uri` (`https://github.com/lee101/blood-codex-utils-path-uri`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_skills`):

```sh
blood check
blood test codex_skills
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
