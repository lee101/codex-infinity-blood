"""Compare codex-exec-server-protocol in Blood against Rust codex-exec-server-protocol."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import caps_for
from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact


def compile_esp_oracle(root: Path, oracle: Path):
    """Build codex-exec-server-protocol and link oracle against the exact target serde/serde_json."""
    artifacts = subprocess.check_output(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--message-format=json",
            "-p",
            "codex-exec-server-protocol",
        ],
        cwd=root,
    )
    libs = {}
    paths = set()
    for line in artifacts.splitlines():
        event = json.loads(line)
        if event["reason"] != "compiler-artifact":
            continue
        files = [Path(name) for name in event["filenames"]]
        paths.update(path.parent for path in files if path.suffix in {".rlib", ".rmeta", ".so"})
        if not any(path.suffix == ".rlib" for path in files):
            continue
        name = event["target"]["name"]
        features = set(event.get("features", []))
        # Avoid build-script/proc-macro host copies of serde/serde_json that lack target features.
        if name == "serde" and "rc" not in features:
            continue
        if name == "serde_json" and "arbitrary_precision" not in features:
            continue
        libs[name] = [path for path in files if path.suffix in {".rlib", ".rmeta"}]
    cmd = [
        "rustc",
        "--edition=2024",
        str(Path(__file__).resolve().with_name("exec_server_protocol_oracle.rs")),
        "-o",
        str(oracle),
    ]
    for path in sorted(paths):
        cmd += ["-L", f"dependency={path}"]
    for pkg in ("codex_exec_server_protocol", "codex_file_system", "codex_network_proxy", "serde", "serde_json"):
        for file in libs[pkg]:
            cmd += ["--extern", f"{pkg}={file}"]
    subprocess.run(cmd, cwd=root, check=True)


def cases():
    # 1. ProcessId & ByteChunk
    yield ("rt", {"type": "ProcessId", "json": '"proc-123"'})
    yield ("rt", {"type": "ProcessId", "json": '""'})
    yield ("rt", {"type": "ByteChunk", "json": '"AP8K"'})
    yield ("rt", {"type": "ByteChunk", "json": '""'})
    yield ("rt", {"type": "ByteChunk", "json": '"!!!not-base64!!!"'})

    # 2. JSONRPCMessage (all variants, arbitrary precision, RawValue, duplicate keys, limit)
    for raw in [
        '{"id":1,"method":"request","params":{"items":[1,2,3]}}',
        '{"id":"req-a","method":"process/start","params":{"k":"v"},"trace":{"traceparent":"00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"}}',
        '{"method":"notification","params":{"enabled":true}}',
        '{"method":"initialized"}',
        '{"id":"response","result":{"value":"ok"}}',
        '{"id":2,"error":{"code":-32603,"data":{"retryable":false},"message":"failed"}}',
        '{"id":3,"error":{"code":-32600,"message":"invalid"}}',
        '{"method":"numbers","params":{"decimal":1.5,"exponent":1e100,"largeInteger":18446744073709551616}}',
        '{"method":"raw","params":{"$serde_json::private::RawValue":"[0,1]"}}',
        '{"method":"safe","method":"dangerous"}',
        '{"method":"nested","params":{"a":1,"a":2}}',
        '[1,2,3]',
        '"not-an-object"',
    ]:
        yield ("jsonrpc", {"json": raw})

    # Compact array exceeding 256*1024 value limit
    big_array = '{"method":"probe","params":[' + ",".join(["0"] * 262150) + "]}"
    yield ("jsonrpc", {"json": big_array})

    # RawValue wrapper exceeding 256*1024 value limit
    big_raw_inner = "[" + ",".join(["0"] * 262144) + "]"
    big_raw = json.dumps({"method": "raw", "params": {"$serde_json::private::RawValue": big_raw_inner}})
    yield ("jsonrpc", {"json": big_raw})

    # 3. PluginReconcileParams (deny_unknown_fields) & Response
    yield ("rt", {"type": "PluginReconcileParams", "json": "{}"})
    yield ("rt", {"type": "PluginReconcileParams", "json": '{"extra":1}'})
    yield ("rt", {"type": "PluginReconcileResponse", "json": '{"changed":true,"failedRemotePluginIds":["p1","p2"]}'})

    # 4. InitializeParams & InitializeResponse
    yield ("rt", {"type": "InitializeParams", "json": '{"clientName":"codex"}'})
    yield ("rt", {"type": "InitializeParams", "json": '{"clientName":"codex","resumeSessionId":"sess-9"}'})
    yield ("rt", {"type": "InitializeResponse", "json": '{"sessionId":"sess-1"}'})
    yield ("rt", {"type": "InitializeResponse", "json": '{"sessionId":"sess-1","checkedBinaryFileRead":true}'})

    # 5. EnvironmentCapabilities + network_proxy() combinations
    for caps_obj in [
        {},
        {"networkProxyLaunch": True, "capabilityDiscoverySandbox": True},
        {"credentialMasking": True},
        {"credentialMasking": True, "credentialMaskingCustomProviders": False},
        {"credentialMasking": True, "credentialMaskingCustomProviders": True, "networkProxyLaunch": True},
        {"credentialMaskingCustomProviders": True},
        {"credentialMasking": False, "credentialMaskingCustomProviders": True},
        {
            "networkProxyLaunch": True,
            "networkProxyReviewDomains": True,
            "networkProxyTransparentTcp": True,
            "fsMetadataBatch": True,
            "fsWatchMissing": True,
            "capabilityDiscoveryV2": True,
            "pluginReconcile": True,
            "environmentConfigRead": True,
            "httpHeaderEnvVars": True,
            "sandboxedFileStreaming": True,
            "fileWriteStreaming": True,
            "shellSnapshotV2": True,
            "windowsMxc": True,
            "linuxRootWritePreservesDevices": True,
            "linuxApprovedRootWritePreservesRestrictions": True,
        },
    ]:
        yield ("env_caps_network_proxy", {"json": compact(caps_obj)})

    # 6. EnvironmentInfo (legacy, full, local) & EnvironmentStatus
    yield ("rt", {"type": "EnvironmentInfo", "json": '{"shell":{"name":"zsh","path":"/bin/zsh"}}'})
    yield (
        "rt",
        {
            "type": "EnvironmentInfo",
            "json": compact({
                "shell": {"name": "powershell", "path": "powershell.exe"},
                "executorVersion": "1.2.3-alpha.4",
                "providerId": "sha256:e0a0cebe63ab8189ffe3eed378ccf6aa89ef15bc75e39dbbf1fc55951ec6888b",
                "cwd": None,
                "userHomeDir": "file:///C:/Users/remote",
                "platformOs": "windows",
                "prependPathDirs": ["file:///C:/tools/bin", "file:///D:/tools/bin"],
                "temporaryDirectories": ["file:///C:/Temp", "file:///D:/Temp"],
                "tempDir": "file:///C:/Temp",
                "capabilities": {},
            }),
        },
    )
    yield ("env_info_local", {})
    yield ("rt", {"type": "EnvironmentStatus", "json": '{"status":"ready"}'})

    # 7. EnvironmentConfigReadParams & Response
    yield (
        "rt",
        {
            "type": "EnvironmentConfigReadParams",
            "json": compact({
                "cwd": "file:///workspace",
                "configPaths": [["model"], ["sandbox", "mode"]],
                "requirementsPaths": [["network"]],
            }),
        },
    )
    yield (
        "rt",
        {
            "type": "EnvironmentConfigReadResponse",
            "json": compact({
                "userHomeDir": "file:///home/dev",
                "codexHomeDir": "file:///home/dev/.codex",
                "hostname": "box-1",
                "config": {
                    "layers": [{"source": "user", "baseDir": "file:///home/dev/.codex", "toml": "model = \"o3\"\n"}],
                    "cloudInsertionIndex": 1,
                },
                "requirements": {"layers": [], "cloudInsertionIndex": 0},
            }),
        },
    )

    # 8. NetworkPolicy
    yield (
        "rt",
        {
            "type": "NetworkPolicyRequestParams",
            "json": compact({
                "processId": "process-1",
                "request": {"protocol": "https_connect", "host": "example.com", "port": 443},
            }),
        },
    )
    for proto in ("http", "https_connect", "socks5_tcp", "socks5_udp"):
        yield (
            "rt",
            {
                "type": "NetworkPolicyRequestParams",
                "json": compact({
                    "processId": "p",
                    "request": {"protocol": proto, "host": "api.test", "port": 8080},
                }),
            },
        )
    for dec in (
        {"decision": {"type": "allow"}},
        {"decision": {"type": "deny", "reason": "not_allowed"}},
        {"decision": {"type": "ask", "reason": "confirm"}},
    ):
        yield ("rt", {"type": "NetworkPolicyRequestResponse", "json": compact(dec)})
    yield (
        "rt",
        {
            "type": "NetworkPolicyDecisionNotification",
            "json": compact({
                "processId": "process-1",
                "timestamp": "2026-08-11T12:34:56.789Z",
                "scope": "domain",
                "decision": "deny",
                "source": "baseline_policy",
                "reason": "not_allowed",
                "protocol": "https_connect",
                "host": "example.com",
                "port": 443,
                "method": "CONNECT",
                "client": "127.0.0.1",
                "policyOverride": False,
            }),
        },
    )
    yield (
        "rt",
        {
            "type": "NetworkPolicyDecisionNotification",
            "json": compact({
                "processId": "process-2",
                "timestamp": "2026-08-11T12:34:56.789Z",
                "scope": "domain",
                "decision": "allow",
                "source": "user",
                "reason": "ok",
                "protocol": "http",
                "host": "example.com",
                "port": 80,
            }),
        },
    )

    # 9. DiscoverV2CapabilitiesRequest & Response
    yield ("rt", {"type": "DiscoverV2CapabilitiesRequest", "json": '{"cwd":"file:///workspace","sandbox":null}'})
    yield ("rt", {"type": "DiscoverV2CapabilitiesRequest", "json": '{"cwd":"file:///workspace","sandbox":null,"forceReload":true}'})
    yield (
        "rt",
        {
            "type": "DiscoverV2CapabilitiesResponse",
            "json": compact({
                "plugins": [
                    {
                        "id": "example@company",
                        "displayName": "Example",
                        "remotePluginId": None,
                        "version": "local",
                        "root": "file:///plugin",
                        "files": {
                            "manifest": {"path": "file:///plugin/plugin.json", "contents": "{}"},
                            "mcpConfig": {"path": "file:///plugin/.mcp.json", "contents": "{}"},
                            "appsConfig": None,
                        },
                        "skills": [
                            {
                                "name": "nested:example",
                                "description": "Example skill",
                                "shortDescription": None,
                                "path": "file:///plugin/skills/example/SKILL.md",
                                "dependencies": {
                                    "tools": [
                                        {
                                            "type": "mcp",
                                            "value": "deploy",
                                            "description": None,
                                            "transport": "stdio",
                                            "command": "deploy-mcp",
                                            "url": None,
                                            "oauthCallbackPort": 3118,
                                        }
                                    ]
                                },
                                "policy": {"allowImplicitInvocation": False, "products": []},
                            }
                        ],
                    }
                ],
                "skills": [
                    {
                        "name": "standalone",
                        "description": "Standalone skill",
                        "shortDescription": "Short",
                        "path": "file:///home/skills/standalone/SKILL.md",
                        "discoveryRoot": {"id": "codex-home-skills", "path": "file:///home/skills"},
                        "dependencies": None,
                        "policy": None,
                    }
                ],
                "warnings": ["warn-1"],
            }),
        },
    )

    # 10. ExecParams / WireExecParams / ProcessStartErrorData / ExecResponse / Read / Write / Signal / Terminate / Notifications
    yield (
        "wire_exec",
        {
            "json": compact({
                "processId": "legacy-managed-network",
                "argv": ["true"],
                "cwd": "file:///workspace",
                "env": {"FOO": "bar"},
                "tty": False,
                "arg0": None,
                "enforceManagedNetwork": True,
                "managedNetwork": {"loopbackPorts": [43123], "allowLocalBinding": True},
            })
        },
    )
    yield (
        "wire_exec",
        {
            "json": compact({
                "processId": "with-ttcp",
                "metadata": {"toolCallId": "call-1"},
                "argv": ["/bin/sh", "-c", "echo hi"],
                "cwd": "file:///workspace",
                "envPolicy": {
                    "inherit": "core",
                    "ignoreDefaultExcludes": False,
                    "exclude": ["SECRET_*"],
                    "set": {"A": "1"},
                    "includeOnly": [],
                },
                "shellSnapshot": {"scopeId": "s1", "shell": {"name": "bash", "path": "/bin/bash"}},
                "env": {},
                "tty": True,
                "pipeStdin": True,
                "arg0": "sh",
                "enforceManagedNetwork": True,
                "managedNetwork": {"transparentTcp": True, "loopbackPorts": [8080], "allowLocalBinding": False},
            })
        },
    )
    for err_kind in (
        '{"kind":"spawnNotFound"}',
        '{"kind":"spawnPermissionDenied"}',
        '{"kind":"spawnFailed"}',
        '{"kind":"sandboxUnavailable"}',
        '{"kind":"sandboxPreparation"}',
    ):
        yield ("attach_start_err", {"kind": err_kind})
    yield ("rt", {"type": "ExecResponse", "json": '{"processId":"legacy"}'})
    yield ("rt", {"type": "ExecResponse", "json": '{"processId":"p1","sandboxType":"none"}'})
    yield ("rt", {"type": "ExecResponse", "json": '{"processId":"p2","sandboxType":"linuxSeccomp"}'})
    yield ("rt", {"type": "ReadParams", "json": '{"processId":"p1","afterSeq":10,"maxBytes":4096,"waitMs":250}'})
    yield (
        "rt",
        {
            "type": "ReadResponse",
            "json": compact({
                "chunks": [{"seq": 1, "stream": "stdout", "chunk": "aGk="}],
                "nextSeq": 2,
                "exited": True,
                "exitCode": 0,
                "closed": True,
                "failure": None,
            }),
        },
    )
    yield ("rt", {"type": "WriteParams", "json": '{"processId":"p1","chunk":"aGk=","writeId":"w1"}'})
    yield ("rt", {"type": "WriteResponse", "json": '{"status":"accepted"}'})
    yield ("rt", {"type": "SignalParams", "json": '{"processId":"p1","signal":"interrupt"}'})
    yield ("rt", {"type": "TerminateParams", "json": '{"processId":"p1"}'})
    yield ("rt", {"type": "TerminateParams", "json": '{"processId":"p1","graceful":true}'})
    yield ("rt", {"type": "TerminateResponse", "json": '{"running":false}'})
    yield ("rt", {"type": "ExecOutputDeltaNotification", "json": '{"processId":"p1","seq":1,"stream":"pty","chunk":"AP8K"}'})
    yield ("rt", {"type": "ExecExitedNotification", "json": '{"processId":"p1","seq":3,"exitCode":1}'})
    yield ("rt", {"type": "ExecExitedNotification", "json": '{"processId":"p1","seq":3,"exitCode":137,"sandboxDenied":true}'})
    yield ("rt", {"type": "ExecClosedNotification", "json": '{"processId":"p1","seq":4}'})

    # 11. Filesystem RPCs (direct + wire_fs)
    yield ("rt", {"type": "FsReadFileParams", "json": '{"path":"file:///tmp/a.txt","sandbox":null}'})
    yield ("rt", {"type": "FsReadFileParams", "json": '{"path":"/tmp/native.txt","sandbox":null}'})
    yield ("wire_fs", {"kind": "readFile", "json": '{"path":"file:///tmp/a.txt","followSymlinks":false,"streamResponse":true}'})
    yield ("wire_fs", {"kind": "open", "json": '{"handleId":"h1","path":"file:///tmp/a.txt"}'})
    yield ("wire_fs", {"kind": "open", "json": '{"handleId":"h2","path":"file:///tmp/b.txt","mode":"replace"}'})
    yield ("rt", {"type": "FsReadBlockParams", "json": '{"handleId":"h1","offset":0,"len":1024}'})
    yield ("rt", {"type": "FsReadBlockResponse", "json": '{"chunk":"aGk=","eof":true}'})
    yield ("rt", {"type": "FsWriteBlockParams", "json": '{"handleId":"h2","offset":512,"chunk":"AP8K"}'})
    yield ("rt", {"type": "FsCloseParams", "json": '{"handleId":"h1"}'})
    yield ("wire_fs", {"kind": "writeFile", "json": '{"path":"file:///tmp/w.txt","dataBase64":"aGk="}'})
    yield ("wire_fs", {"kind": "createDirectory", "json": '{"path":"file:///tmp/dir","recursive":true}'})
    yield ("wire_fs", {"kind": "getMetadata", "json": '{"path":"file:///tmp/a.txt"}'})
    yield (
        "rt",
        {
            "type": "FsGetMetadataBatchResponse",
            "json": compact({
                "results": [
                    {
                        "Ok": {
                            "isDirectory": False,
                            "isFile": True,
                            "isSymlink": False,
                            "size": 42,
                            "createdAtMs": 1000,
                            "modifiedAtMs": 2000,
                        }
                    },
                    {"Err": {"code": -32000, "message": "not found"}},
                ]
            }),
        },
    )
    yield ("rt", {"type": "FsWatchMissingParams", "json": '{"watchId":7,"missing":["file:///tmp/m"],"present":"file:///tmp"}'})
    yield ("rt", {"type": "FsWatchMissingResponse", "json": '{"watching":true}'})
    yield ("rt", {"type": "FsMissingChangedNotification", "json": '{"watchId":7}'})
    yield ("wire_fs", {"kind": "canonicalize", "json": '{"path":"file:///tmp/a.txt"}'})
    yield ("wire_fs", {"kind": "readDirectory", "json": '{"path":"file:///tmp"}'})
    yield ("rt", {"type": "FsReadDirectoryResponse", "json": '{"entries":[{"fileName":"a.txt","isDirectory":false,"isFile":true}]}'})
    yield (
        "wire_fs",
        {
            "kind": "walk",
            "json": compact({
                "path": "file:///tmp",
                "options": {
                    "maxDepth": 4,
                    "maxDirectories": 100,
                    "maxEntries": 1000,
                    "followDirectorySymlinks": False,
                },
            }),
        },
    )
    yield ("wire_fs", {"kind": "remove", "json": '{"path":"file:///tmp/a.txt","recursive":false,"force":true}'})
    yield ("wire_fs", {"kind": "copy", "json": '{"sourcePath":"file:///tmp/a","destinationPath":"file:///tmp/b","recursive":true}'})
    yield (
        "wire_fs",
        {
            "kind": "capabilityRoots",
            "json": compact({"roots": [{"id": "r1", "path": "file:///workspace/skills"}]}),
        },
    )
    yield (
        "rt",
        {
            "type": "CapabilityRootsDiscoverResponse",
            "json": compact({
                "roots": [
                    {
                        "id": "r1",
                        "path": "file:///workspace",
                        "skills": [{"instructions": {"path": "file:///workspace/SKILL.md", "contents": "# Hi"}}],
                    }
                ]
            }),
        },
    )

    # 12. HTTP RPCs
    yield ("rt", {"type": "HttpRequestParams", "json": '{"method":"GET","url":"https://example.test","requestId":"r1"}'})
    yield ("rt", {"type": "HttpRequestParams", "json": '{"method":"GET","url":"https://example.test","requestId":"r2","timeoutMs":null}'})
    yield (
        "rt",
        {
            "type": "HttpRequestParams",
            "json": compact({
                "method": "POST",
                "url": "https://example.test/api",
                "headers": [{"name": "Authorization", "value": "Bearer ", "valueEnvVar": "API_TOKEN"}],
                "bodyBase64": "aGk=",
                "timeoutMs": 1234,
                "redirectPolicy": "stop",
                "requestId": "r3",
                "streamResponse": True,
            }),
        },
    )
    yield (
        "rt",
        {
            "type": "HttpRequestResponse",
            "json": compact({
                "status": 200,
                "headers": [{"name": "Content-Type", "value": "application/json"}],
                "bodyBase64": "e30=",
            }),
        },
    )
    yield (
        "rt",
        {
            "type": "HttpRequestBodyDeltaNotification",
            "json": compact({
                "requestId": "r3",
                "seq": 1,
                "deltaBase64": "aGk=",
                "done": True,
                "error": None,
            }),
        },
    )


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_exec_server_protocol").exists() and caps_for("codex_exec_server_protocol") != "[]":
        return build_consumer(
            stage,
            compiler,
            "exec_server_protocol_consumer.blood.in",
            "codex_exec_server_protocol",
            "codex_file_system",
            "codex_network_proxy",
            "codex_protocol",
            "codex_skills",
            "codex_utils_path_uri",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_esp_vh"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace("members: [", 'members: [\n        ".",', 1)
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_exec_server_protocol", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio] }\n'
        '    Dep { name: "codex_file_system", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_network_proxy", caps: [.Clock, .Env, .Fs, .Net, .Random, .Stdio] }\n'
        '    Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_skills", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_utils_path_uri", caps: [] }\n'
        "] }\n"
    )
    shutil.copyfile(Path(__file__).parent / "exec_server_protocol_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="esp-parity-") as path:
        stage = Path(path).resolve()
        rows = [op + " " + compact(data) for op, data in cases()]
        oracle = stage / "reference"
        compile_esp_oracle(Path(root), oracle)
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.environ.get("PATH", os.defpath))
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust:  {expected[:360]}\nBlood: {result[:360]}", file=sys.stderr)
            raise ValueError(f"exec_server_protocol: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"exec_server_protocol: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
