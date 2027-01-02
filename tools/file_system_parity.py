"""Compare codex-file-system wire formats, sandbox context rules, batching and NFS checks against Rust."""

from native_parity import verify


def cases():
    yield "constants", None
    for meta in [
        {"isDirectory": True, "isFile": False, "isSymlink": False, "size": 0, "createdAtMs": 0, "modifiedAtMs": 1700000000000},
        {"isDirectory": False, "isFile": True, "isSymlink": True, "size": 4096, "createdAtMs": -10, "modifiedAtMs": 42},
        {"isDirectory": True},
    ]:
        yield "metadata", meta

    for opt in [
        {"maxDepth": 8, "maxDirectories": 100, "maxEntries": 1000, "followDirectorySymlinks": False},
        {"maxDepth": 4, "maxDirectories": 20, "maxEntries": 50, "followDirectorySymlinks": True, "pruneHiddenDirectories": False},
        {"maxDepth": 4, "maxDirectories": 20, "maxEntries": 50, "followDirectorySymlinks": True, "pruneHiddenDirectories": True},
    ]:
        yield "walk_options", opt

    yield "walk_outcome", {
        "entries": [
            {"path": "file:///workspace/src", "kind": "directory"},
            {"path": "file:///workspace/src/main.rs", "kind": "file"},
        ],
        "errors": [{"path": "file:///workspace/secret", "message": "permission denied"}],
        "truncated": True,
    }
    yield "walk_outcome", {"entries": [], "errors": [], "truncated": False}

    profiles = [
        {"type": "disabled"},
        {"type": "external", "network": "restricted"},
        {"type": "external", "network": "enabled"},
        {"type": "managed", "file_system": {"type": "unrestricted"}, "network": "enabled"},
        {
            "type": "managed",
            "file_system": {
                "type": "restricted",
                "entries": [
                    {"path": {"type": "special", "value": "root"}, "access": "read"},
                    {"path": {"type": "path", "path": "file:///workspace"}, "access": "write", "missing_path_behavior": "skip"},
                    {"path": {"type": "glob_pattern", "pattern": "*.env"}, "access": "none"},
                ],
                "glob_scan_max_depth": 4,
            },
            "network": "restricted",
        },
        {
            "type": "managed",
            "file_system": {
                "type": "restricted",
                "entries": [
                    {"path": {"type": "special", "value": "current_working_directory"}, "access": "write"},
                    {"path": {"type": "glob_pattern", "pattern": "/etc/*.conf"}, "access": "read"},
                ],
            },
            "network": "restricted",
        },
        {
            "type": "managed",
            "file_system": {
                "type": "restricted",
                "entries": [
                    {"path": {"type": "special", "value": {"project_roots": {"subpath": ".git"}}}, "access": "none"},
                ],
            },
            "network": "restricted",
        },
        {
            "type": "managed",
            "file_system": {"type": "restricted", "entries": [], "glob_scan_max_depth": 0},
            "network": "restricted",
        },
    ]
    for p in profiles:
        yield "exec_profile", p

    for level in ["disabled", "restricted-token", "elevated", "invalid"]:
        yield "windows_selection", level

    for p in profiles[:7]:
        for win in ["disabled", "restricted-token", "elevated", "mxc"]:
            for override in ["noOverride", "escalatedSandboxWithRestrictions", "bypassSandboxFirstAttempt"]:
                ctx = {
                    "permissions": p,
                    "sandboxOverride": override,
                    "cwd": "file:///workspace",
                    "workspaceRoots": ["file:///workspace", "file:///extra"],
                    "userHomeDir": "file:///home/tester",
                    "temporaryDirectories": ["file:///tmp"],
                    "windowsSandboxLevel": win,
                    "windowsSandboxProxySettingsMode": "preserve",
                    "useLegacyLandlock": win == "mxc",
                }
                yield "sandbox_context", ctx
        yield "sandbox_context", {
            "permissions": p,
            "cwd": "file:///workspace",
            "windowsSandboxLevel": "disabled",
        }
        # Windows-style URI fails host validation on Linux
        yield "sandbox_context", {
            "permissions": {
                "type": "managed",
                "file_system": {
                    "type": "restricted",
                    "entries": [{"path": {"type": "path", "path": "file:///C:/repo"}, "access": "write"}],
                },
                "network": "restricted",
            },
            "cwd": "file:///C:/repo",
            "windowsSandboxLevel": "disabled",
        }

    # Legacy wire payloads without policyContext
    yield "wire_context", [
        {
            "permissions": profiles[4],
            "cwd": "file:///legacy-cwd",
            "workspaceRoots": ["file:///legacy-root"],
            "windowsSandboxLevel": "disabled",
        },
        "file:///fallback",
    ]
    yield "wire_context", [
        {
            "permissions": profiles[3],
            "windowsSandboxLevel": "disabled",
        },
        "file:///fallback",
    ]
    yield "wire_context", [
        {
            "permissions": profiles[5],
            "cwd": "file:///legacy-cwd",
            "policyContext": {"cwd": "file:///policy-cwd", "workspaceRoots": ["file:///policy-root"]},
            "windowsSandboxLevel": "elevated",
        },
        "file:///fallback",
    ]

    # Batch sizing checks
    yield "batch_fits", []
    yield "batch_fits", ["file:///tmp/a", "file:///tmp/b"]
    yield "batch_fits", [f"file:///tmp/{i}" for i in range(1024)]
    yield "batch_fits", [f"file:///tmp/{i}" for i in range(1025)]
    long_path = "file:///" + ("a" * 2040)
    yield "batch_fits", [long_path] * 512
    yield "batch_fits", [long_path] * 513

    # NFS detection
    yield "is_nfs", "/tmp"
    yield "is_nfs", "/nonexistent-codex-file-system-path-check"


if __name__ == "__main__":
    verify(
        "file_system",
        "codex-file-system",
        cases(),
        direct=("codex_protocol", "codex_utils_path_uri"),
        extra=("codex-protocol", "codex-utils-path-uri"),
    )
