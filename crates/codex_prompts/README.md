# codex_prompts (`blood-codex-prompts`)

Open-source native Blood library port of Rust [`codex-prompts`](https://github.com/lee101/codex-infinity/tree/d4f8414efa2653d7976e0537cb85b5cf4fedd408/codex-rs) from [Codex Infinity](https://github.com/lee101/codex-infinity) to [Blood](https://github.com/anomalyco/blood) (`0.0.24`), maintained as part of [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) and [`rust2blood`](https://github.com/lee101/rust2blood).

## Summary

- **Blood package**: `codex_prompts` (`0.1.0`)
- **Upstream Cargo crate**: `codex-prompts` (`0.180.0-infinity.1`, pinned at `d4f8414efa`)
- **Public API**: 16 public types/services, 61 public functions (2990 lines of Blood)
- **Unit tests**: 12 Blood `test` blocks

## Dependencies

- `codex_collaboration_mode_templates` (`https://github.com/lee101/blood-codex-collaboration-mode-templates`)
- `codex_context_fragments` (`https://github.com/lee101/blood-codex-context-fragments`)
- `codex_execpolicy_rules` (`https://github.com/lee101/blood-codex-execpolicy-rules`)
- `codex_git_utils` (`https://github.com/lee101/blood-codex-git-utils`)
- `codex_guardian_context` (`https://github.com/lee101/blood-codex-guardian-context`)
- `codex_protocol` (`https://github.com/lee101/blood-codex-protocol`)
- `codex_utils_absolute_path` (`https://github.com/lee101/blood-codex-utils-absolute-path`)
- `codex_utils_cached_str` (`https://github.com/lee101/blood-codex-utils-cached-str`)
- `codex_utils_template` (`https://github.com/lee101/blood-codex-utils-template`)

## Check & Test

This crate depends on workspace/registry packages listed above; build and test inside [`codex-infinity-blood`](https://github.com/lee101/codex-infinity-blood) (`blood test codex_prompts`):

```sh
blood check
blood test codex_prompts
```

## License

Licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE)). See [NOTICE](NOTICE) for upstream attribution.
