use std::io::{self, BufRead, Write};

use codex_exec_server_protocol::{
    ByteChunk, CapabilityRootDiscoverRequest, CapabilityRootsDiscoverParams,
    CapabilityRootsDiscoverResponse, DiscoverV2CapabilitiesRequest,
    DiscoverV2CapabilitiesResponse, EnvironmentCapabilities, EnvironmentConfigReadParams,
    EnvironmentConfigReadResponse, EnvironmentInfo, EnvironmentStatus, ExecClosedNotification,
    ExecExitedNotification, ExecOutputDeltaNotification, ExecParams, ExecResponse,
    FileReadContext, FsCanonicalizeParams, FsCloseParams, FsCopyParams, FsCreateDirectoryParams,
    FsGetMetadataBatchParams, FsGetMetadataBatchResponse, FsGetMetadataParams,
    FsGetMetadataResponse, FsMissingChangedNotification, FsOpenParams, FsReadBlockParams,
    FsReadBlockResponse, FsReadDirectoryParams, FsReadDirectoryResponse, FsReadFileParams,
    FsRemoveParams, FsWalkParams, FsWatchMissingParams, FsWatchMissingResponse,
    FsWriteBlockParams, FsWriteFileParams, HttpRequestBodyDeltaNotification, HttpRequestParams,
    HttpRequestResponse, InitializeParams, InitializeResponse, JSONRPCErrorError, JSONRPCMessage,
    NetworkPolicyDecisionNotification, NetworkPolicyRequestParams, NetworkPolicyRequestResponse,
    PluginReconcileParams, PluginReconcileResponse, ProcessId, ProcessStartErrorData, ReadParams,
    ReadResponse, SignalParams, TerminateParams, TerminateResponse, WireCapabilityRootsDiscoverParams,
    WireExecParams, WireFsCanonicalizeParams, WireFsCopyParams, WireFsCreateDirectoryParams,
    WireFsGetMetadataParams, WireFsOpenParams, WireFsReadDirectoryParams, WireFsReadFileParams,
    WireFsRemoveParams, WireFsWalkParams, WireFsWriteFileParams, WriteParams, WriteResponse,
};
use codex_network_proxy::RemoteCredentialMasking;
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};

fn roundtrip_type<T: DeserializeOwned + Serialize>(raw: &str) -> Value {
    match serde_json::from_str::<T>(raw) {
        Ok(val) => json!({"ok": true, "value": serde_json::to_value(val).unwrap()}),
        Err(_) => json!({"ok": false}),
    }
}

fn masking_name(m: RemoteCredentialMasking) -> &'static str {
    match m {
        RemoteCredentialMasking::Disabled => "Disabled",
        RemoteCredentialMasking::BuiltInOnly => "BuiltInOnly",
        RemoteCredentialMasking::WithConfiguredProviders => "WithConfiguredProviders",
    }
}

fn resolve_wire_sandbox(
    wire: codex_file_system::WireFileSystemSandboxContext,
) -> Result<codex_file_system::FileSystemSandboxContext, JSONRPCErrorError> {
    let cwd = wire.cwd().cloned().ok_or_else(|| JSONRPCErrorError {
        code: -32602,
        data: None,
        message: "missing sandbox cwd".to_string(),
    })?;
    Ok(wire.into_context(cwd))
}

fn handle(op: &str, data: &Value) -> Value {
    match op {
        "rt" => {
            let ty = data["type"].as_str().unwrap();
            let raw = data["json"].as_str().unwrap();
            match ty {
                "ProcessId" => roundtrip_type::<ProcessId>(raw),
                "ByteChunk" => roundtrip_type::<ByteChunk>(raw),
                "PluginReconcileParams" => roundtrip_type::<PluginReconcileParams>(raw),
                "PluginReconcileResponse" => roundtrip_type::<PluginReconcileResponse>(raw),
                "InitializeParams" => roundtrip_type::<InitializeParams>(raw),
                "InitializeResponse" => roundtrip_type::<InitializeResponse>(raw),
                "EnvironmentInfo" => roundtrip_type::<EnvironmentInfo>(raw),
                "EnvironmentCapabilities" => roundtrip_type::<EnvironmentCapabilities>(raw),
                "EnvironmentStatus" => roundtrip_type::<EnvironmentStatus>(raw),
                "EnvironmentConfigReadParams" => roundtrip_type::<EnvironmentConfigReadParams>(raw),
                "EnvironmentConfigReadResponse" => roundtrip_type::<EnvironmentConfigReadResponse>(raw),
                "NetworkPolicyRequestParams" => roundtrip_type::<NetworkPolicyRequestParams>(raw),
                "NetworkPolicyRequestResponse" => roundtrip_type::<NetworkPolicyRequestResponse>(raw),
                "NetworkPolicyDecisionNotification" => roundtrip_type::<NetworkPolicyDecisionNotification>(raw),
                "DiscoverV2CapabilitiesRequest" => roundtrip_type::<DiscoverV2CapabilitiesRequest>(raw),
                "DiscoverV2CapabilitiesResponse" => roundtrip_type::<DiscoverV2CapabilitiesResponse>(raw),
                "ExecParams" => roundtrip_type::<ExecParams>(raw),
                "ExecResponse" => roundtrip_type::<ExecResponse>(raw),
                "ProcessStartErrorData" => roundtrip_type::<ProcessStartErrorData>(raw),
                "ReadParams" => roundtrip_type::<ReadParams>(raw),
                "ReadResponse" => roundtrip_type::<ReadResponse>(raw),
                "WriteParams" => roundtrip_type::<WriteParams>(raw),
                "WriteResponse" => roundtrip_type::<WriteResponse>(raw),
                "SignalParams" => roundtrip_type::<SignalParams>(raw),
                "TerminateParams" => roundtrip_type::<TerminateParams>(raw),
                "TerminateResponse" => roundtrip_type::<TerminateResponse>(raw),
                "ExecOutputDeltaNotification" => roundtrip_type::<ExecOutputDeltaNotification>(raw),
                "ExecExitedNotification" => roundtrip_type::<ExecExitedNotification>(raw),
                "ExecClosedNotification" => roundtrip_type::<ExecClosedNotification>(raw),
                "FsReadFileParams" => roundtrip_type::<FsReadFileParams>(raw),
                "FileReadContext" => roundtrip_type::<FileReadContext>(raw),
                "FsOpenParams" => roundtrip_type::<FsOpenParams>(raw),
                "FsReadBlockParams" => roundtrip_type::<FsReadBlockParams>(raw),
                "FsReadBlockResponse" => roundtrip_type::<FsReadBlockResponse>(raw),
                "FsWriteBlockParams" => roundtrip_type::<FsWriteBlockParams>(raw),
                "FsCloseParams" => roundtrip_type::<FsCloseParams>(raw),
                "FsWriteFileParams" => roundtrip_type::<FsWriteFileParams>(raw),
                "FsCreateDirectoryParams" => roundtrip_type::<FsCreateDirectoryParams>(raw),
                "FsGetMetadataParams" => roundtrip_type::<FsGetMetadataParams>(raw),
                "FsGetMetadataResponse" => roundtrip_type::<FsGetMetadataResponse>(raw),
                "FsGetMetadataBatchParams" => roundtrip_type::<FsGetMetadataBatchParams>(raw),
                "FsGetMetadataBatchResponse" => roundtrip_type::<FsGetMetadataBatchResponse>(raw),
                "FsWatchMissingParams" => roundtrip_type::<FsWatchMissingParams>(raw),
                "FsWatchMissingResponse" => roundtrip_type::<FsWatchMissingResponse>(raw),
                "FsMissingChangedNotification" => roundtrip_type::<FsMissingChangedNotification>(raw),
                "FsCanonicalizeParams" => roundtrip_type::<FsCanonicalizeParams>(raw),
                "FsReadDirectoryParams" => roundtrip_type::<FsReadDirectoryParams>(raw),
                "FsReadDirectoryResponse" => roundtrip_type::<FsReadDirectoryResponse>(raw),
                "FsWalkParams" => roundtrip_type::<FsWalkParams>(raw),
                "FsRemoveParams" => roundtrip_type::<FsRemoveParams>(raw),
                "FsCopyParams" => roundtrip_type::<FsCopyParams>(raw),
                "CapabilityRootDiscoverRequest" => roundtrip_type::<CapabilityRootDiscoverRequest>(raw),
                "CapabilityRootsDiscoverParams" => roundtrip_type::<CapabilityRootsDiscoverParams>(raw),
                "CapabilityRootsDiscoverResponse" => roundtrip_type::<CapabilityRootsDiscoverResponse>(raw),
                "HttpRequestParams" => roundtrip_type::<HttpRequestParams>(raw),
                "HttpRequestResponse" => roundtrip_type::<HttpRequestResponse>(raw),
                "HttpRequestBodyDeltaNotification" => roundtrip_type::<HttpRequestBodyDeltaNotification>(raw),
                other => panic!("unknown type {other}"),
            }
        }
        "jsonrpc" => {
            let raw = data["json"].as_str().unwrap();
            match serde_json::from_str::<JSONRPCMessage>(raw) {
                Ok(msg) => json!({
                    "ok": true,
                    "encoded": serde_json::to_value(msg).unwrap(),
                }),
                Err(e) => {
                    let msg = e.to_string();
                    let kind = if msg.contains("exceeds the limit of 262144 JSON values") {
                        "limit"
                    } else if msg.contains("duplicate JSON object key") {
                        "duplicate_key"
                    } else if msg.contains("expected a JSON-RPC object") {
                        "not_object"
                    } else {
                        "other"
                    };
                    json!({"ok": false, "kind": kind})
                }
            }
        }
        "env_caps_network_proxy" => {
            let raw = data["json"].as_str().unwrap();
            let caps: EnvironmentCapabilities = serde_json::from_str(raw).unwrap();
            let np = caps.network_proxy();
            json!({
                "launch": np.launch,
                "credentialMasking": masking_name(np.credential_masking),
                "wire": serde_json::to_value(caps).unwrap(),
            })
        }
        "env_info_local" => {
            let info = EnvironmentInfo::local();
            json!({
                "executorVersion": info.executor_version,
                "platformOs": info.platform_os,
                "hasTempDir": info.temp_dir.is_some(),
                "hasUserHomeDir": info.user_home_dir.is_some(),
                "capabilities": serde_json::to_value(&info.capabilities).unwrap(),
            })
        }
        "wire_exec" => {
            let raw = data["json"].as_str().unwrap();
            match serde_json::from_str::<WireExecParams>(raw) {
                Ok(w) => {
                    let p: ExecParams = w.into();
                    json!({
                        "ok": true,
                        "transparentTcp": p.requests_transparent_tcp(),
                        "value": serde_json::to_value(p).unwrap(),
                    })
                }
                Err(_) => json!({"ok": false}),
            }
        }
        "wire_fs" => {
            let kind = data["kind"].as_str().unwrap();
            let raw = data["json"].as_str().unwrap();
            match kind {
                "readFile" => match serde_json::from_str::<WireFsReadFileParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "open" => match serde_json::from_str::<WireFsOpenParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "writeFile" => match serde_json::from_str::<WireFsWriteFileParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "createDirectory" => match serde_json::from_str::<WireFsCreateDirectoryParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "getMetadata" => match serde_json::from_str::<WireFsGetMetadataParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "canonicalize" => match serde_json::from_str::<WireFsCanonicalizeParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "readDirectory" => match serde_json::from_str::<WireFsReadDirectoryParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "walk" => match serde_json::from_str::<WireFsWalkParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "remove" => match serde_json::from_str::<WireFsRemoveParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "copy" => match serde_json::from_str::<WireFsCopyParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                "capabilityRoots" => match serde_json::from_str::<WireCapabilityRootsDiscoverParams>(raw) {
                    Ok(w) => match w.try_into_request(resolve_wire_sandbox) {
                        Ok(req) => json!({"ok": true, "value": serde_json::to_value(req).unwrap()}),
                        Err(e) => json!({"ok": false, "err": serde_json::to_value(e).unwrap()}),
                    },
                    Err(_) => json!({"ok": false}),
                },
                other => panic!("unknown wire_fs kind {other}"),
            }
        }
        "attach_start_err" => {
            let kind: ProcessStartErrorData = serde_json::from_str(data["kind"].as_str().unwrap()).unwrap();
            let err = kind.attach_to(JSONRPCErrorError {
                code: -32001,
                data: None,
                message: "boom".to_string(),
            });
            serde_json::to_value(err).unwrap()
        }
        other => panic!("unknown op {other}"),
    }
}

fn main() {
    let stdin = io::stdin();
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let (op, rest) = line.split_once(' ').unwrap();
        let data: Value = serde_json::from_str(rest).unwrap();
        let res = handle(op, &data);
        writeln!(out, "{}", serde_json::to_string(&res).unwrap()).unwrap();
    }
    out.flush().unwrap();
}
