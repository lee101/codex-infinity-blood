# codex_voice_host (`blood-codex-voice-host`)

Open-source native Blood library port of Rust [`codex-voice-host`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_voice_host` (`0.1.0`)
- **Upstream Cargo crate**: `codex-voice-host` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 31 public types/services, 108 public functions (2804 lines of Blood)
- **Unit tests**: 12 Blood `test` blocks

## Dependencies

- `codex_process_hardening` (`https://github.com/lee101/blood-codex-process-hardening`)
- `codex_realtime_webrtc` (`https://github.com/lee101/blood-codex-realtime-webrtc`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_voice_host`):

```sh
blood check
blood test codex_voice_host
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
