# codex_exec_server_protocol (`blood-codex-exec-server-protocol`)

Open-source native Blood library port of Rust [`codex-exec-server-protocol`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_exec_server_protocol` (`0.1.0`)
- **Upstream Cargo crate**: `codex-exec-server-protocol` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 118 public types/services, 46 public functions (3510 lines of Blood)
- **Unit tests**: 14 Blood `test` blocks

## Dependencies

- `codex_file_system` (`https://github.com/lee101/blood-codex-file-system`)
- `codex_install_context` (`https://github.com/lee101/blood-codex-install-context`)
- `codex_network_proxy` (`https://github.com/lee101/blood-codex-network-proxy`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_shell_command` (`https://github.com/lee101/blood-codex-shell-command`)
- `codex_skills` (`https://github.com/lee101/blood-codex-skills`)
- `codex_utils_path_uri` (`https://github.com/lee101/blood-codex-utils-path-uri`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_exec_server_protocol`):

```sh
blood check
blood test codex_exec_server_protocol
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
