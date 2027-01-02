# codex_agent_message_board_host (`blood-codex-agent-message-board-host`)

Open-source native Blood library port of Rust [`codex-agent-message-board-host`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_agent_message_board_host` (`0.1.0`)
- **Upstream Cargo crate**: `codex-agent-message-board-host` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 12 public types/services, 12 public functions (328 lines of Blood)
- **Unit tests**: 6 Blood `test` blocks

## Dependencies

- None (pure Blood `std`)

## Check & Test

Standalone workspace included (`workspace.blood`); run directly from this repository:

```sh
blood check
blood test codex_agent_message_board_host
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
