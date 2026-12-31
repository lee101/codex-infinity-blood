"""Compare native Blood adapters with functions from a trusted codex-rs checkout."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADERS = [
    [],
    [("x-ms-request-id", b"azure")],
    [("X-OAI-Request-Id", b"second"), ("x-request-id", b"first"), ("cf-ray", b"ray")],
    [
        ("x-request-id", b"\xff"),
        ("x-request-id", b"ignored"),
        ("x-oai-request-id", b"fallback"),
    ],
    [
        ("x-request-id", b""),
        ("x-openai-request-id", b"third"),
        ("x-ms-request-id", b"fourth"),
    ],
    [("cf-ray", b""), ("x-openai-authorization-error", b"")],
    [("cf-ray", b"\xff"), ("x-openai-authorization-error", b"\xff")],
    [("x-error-json", b"!?")],
    [("x-error-json", b"eyJlcnJvciI6eyJjb2RlIjoieCJ9fQ")],
    [("x-error-json", b"eyJlcnJvciI6eyJjb2RlIjoieCJ9fR==")],
]
for payload in (
    b'{"error":{"code":"token_expired"}}',
    b'{"error":{"code":""}}',
    b'{"error":{"code":null}}',
    b'{"error":{"code":7}}',
    b'{"error":{"code":"old","code":"new"}}',
    b'{"error":{"code":"old"},"error":{"code":"new"}}',
    b'{"error":{"code":"ok"}}trailing',
    b'{"error":{"code":"\xff"}}',
    b'{"code":"ignored"}',
):
    HEADERS.append(
        [
            ("x-openai-authorization-error", b"invalid"),
            ("x-error-json", base64.b64encode(payload)),
        ]
    )

CONFIGS = [
    "{}",
    '{"apps":{}}',
    '{"apps":null}',
    '{"apps":{"bad":{}}}',
    '{"apps":{"x":{"id":42}}}',
    '{"apps":{"b":{"id":" "},"a":{"id":" "}}}',
    '{"apps":{"a":{"id":"id","category":"  a  "},"b":{"id":"b","category":" "}}}',
    '{"apps":{"x":{"id":"1"},"y":{"id":"2"},"x":{"id":"3"}}}',
    '{"apps":{"a":{"id":"id","category":null}}}',
    '{"apps":{"a":{"id":"a","id":"b"}}}',
    '{"apps":{"a":{"id":"x","category":"abc","category":"def"}}}',
    '{"apps":{},"apps":{}}',
    '{"apps":{"a":{"id":"x","unknown":{"ignored":1}}},"ignored":true}',
    '{"apps":{"a":{"id":"x","category":false}}}',
    '{"apps":{"a":{"id":"x","category":"\\u2003abc\\u2003"}}}',
    '{"apps":{"a":{"id":"x"},"\\u0061":{"id":"y"}}}',
    '{"\\u0061pps":{"a":{"id":"ok"}}}',
    "not json",
    "{}{}",
]


def copy_cases():
    fields = {
        "source_environment_id": "local",
        "source_path": "/tmp/a b",
        "target_environment_id": "remote",
        "target_path": r"C:\out",
    }
    raw = json.dumps(fields)
    yield raw
    yield raw.replace("source_path", r"source\u005fpath")
    yield json.dumps(dict(reversed(list(fields.items()))))
    yield json.dumps(fields | {"target_environment_id": "local"})
    yield json.dumps(fields | {"other": "extra"})
    yield raw + " {}"
    for key in fields:
        yield json.dumps({k: v for k, v in fields.items() if k != key})
        yield raw[:-1] + f',"{key}":"duplicate"}}'
        for value in (None, 0, True, [], {}, ""):
            yield json.dumps(fields | {key: value})


COPY_CASES = list(copy_cases())


def constant(root, package, name):
    source = (root / package / "src/lib.rs").read_text()
    match = re.search(rf'pub const {name}: &str = ("[^"]+");', source)
    if not match:
        raise ValueError(f"Unexpected {name} in {package}")
    return match[1]


def oracle(root, stage):
    # Exercise the original matches with projected variants: payloads never
    # inspected by a match are unit values, not mocks of the whole API client.
    source = (root / "response-debug-context/src/lib.rs").read_text()
    matches = source[
        source.index("pub fn telemetry_transport_error_message") : source.index(
            "#[cfg(test)]"
        )
    ]
    api_source = (root / "codex-api/src/error.rs").read_text()
    ws = re.search(r'#\[error\(("[^"]+")\)\]\s+WebsocketMessageTooLarge,', api_source)[
        1
    ]
    variants = []
    cases = []
    for name, shape in re.findall(r"ApiError::(\w+)(\s*\{[^}]*\}|\([^)]*\))?", matches):
        if name == "Transport":
            variants.append("Transport(TransportError)")
            continue
        decl, init, blood = "", "", ""
        if name == "Api":
            decl, init, blood = "{ status: Status }", "{status: Status(429)}", "(429)"
        elif name == "RateLimitExceeded":
            decl = "{message:String,retry_after:Option<()>}"
            init = '{message:"private diagnostic".into(),retry_after:None}'
        elif name == "Stream":
            decl, init, blood = "(String)", '("stream".into())', '("stream")'
        elif shape.startswith("("):
            decl, init = "(())", "(())"
        elif shape.strip():
            decl = init = "{}"
        variants.append(name + decl)
        cases.append((name + init, name + blood))
    for name in ("Connection", "Network", "Build", "Policy"):
        cases.append(
            (
                f'Transport(TransportError::{name}("detail".into()))',
                f'Transport(.{name}("detail"))',
            )
        )
    for name in ("Timeout", "RetryLimit", "ResponseTooLarge{}"):
        cases.append(
            (f"Transport(TransportError::{name})", f"Transport(.{name.rstrip('{}')})")
        )
    cases.append(
        (
            "Transport(TransportError::Http{status:http::StatusCode::FORBIDDEN,headers:None,body:None,url:None,retry_after:None})",
            "Transport(.Http {status:403,headers:.None})",
        )
    )
    oss = (root / "utils/oss/src/lib.rs").read_text()
    defaults = oss[oss.index("pub fn get_default_model") : oss.index("#[cfg(test)]")]
    definitions = []
    for package in ("lmstudio", "ollama"):
        key = package.upper() + "_OSS_PROVIDER_ID"
        definitions.append(
            f"const {key}: &str = {constant(root, 'model-provider-info', key)};"
        )
        definitions.append(
            f"mod codex_{package} {{ pub const DEFAULT_OSS_MODEL: &str = {constant(root, package, 'DEFAULT_OSS_MODEL')}; "
            + (ROOT / f"tools/fixtures/{package}.rs").read_text()
            + "}"
        )
    (stage / "Cargo.toml").write_text("""[package]
name="cib-port-oracle"
version="0.0.0"
edition="2024"
[dependencies]
base64="0.22"
http="1"
ref-cast="1"
tracing="0.1"
serde={version="1",features=["derive"]}
serde_json="1"
indexmap={version="2",features=["serde"]}
[dev-dependencies]
pretty_assertions="1"
""")
    # Seed the isolated crate with the same dependency versions as the reference.
    (stage / "Cargo.lock").write_bytes((root / "Cargo.lock").read_bytes())
    src = stage / "src"
    src.mkdir()
    tool = (root / "ext/multi-env-copy-file/src/tool.rs").read_text()
    # The host resolves paths later. Project the transparent path strings
    # and compare the original Serde parser and same-environment rejection.
    args = tool[tool.index("#[derive(Deserialize)]") : tool.index("impl ToolExecutor")]
    guard = tool[tool.index("if args.source_environment_id") : tool.index("Ok(vec![")]
    (src / "copy_args.rs").write_text(
        "use serde::Deserialize;\ntype LegacyAppPathString = String;\n"
        "enum FunctionCallError { RespondToModel(String) }\n"
        + args
        + "fn parse(raw: &str) -> Result<[String;4],FunctionCallError> {\n"
        "let args = CopyFileArgs::parse(raw)?;\n"
        + guard
        + "Ok([args.source_environment_id,args.source_path,args.target_environment_id,args.target_path]) }\n"
        "pub fn check(raw: &str) -> Option<[String;4]> { parse(raw).ok() }\n"
    )
    (src / "header_map.rs").write_text(
        (root / "http-client/src/header_map.rs").read_text()
    )
    (src / "context.rs").write_text(source)
    for module in (
        "http-client/src/header_map_tests.rs",
        "connectors/src/plugin_config_tests.rs",
    ):
        (src / Path(module).name).write_bytes((root / module).read_bytes())
    (src / "plugin_config.rs").write_text(
        (root / "connectors/src/plugin_config.rs").read_text()
    )
    (src / "main.rs").write_text(
        """
#![allow(dead_code,private_interfaces)]
extern crate self as codex_plugin;
extern crate self as codex_http_client;
extern crate self as codex_api;
mod header_map;
mod copy_args;
pub use header_map::CodexHeaderMap;
mod context;
use context::*;
use std::io;
use std::task::{Context, Poll, Waker};
struct ModelProviderInfo { base_url: Option<String> }
struct HttpClientFactory;
#[derive(Debug,PartialEq)]
pub struct AppConnectorId(String);
#[derive(Debug,PartialEq)]
pub struct AppDeclaration { name:String, connector_id:AppConnectorId, category:Option<String> }
mod plugin_config;
struct Status(u16);
impl Status { fn as_u16(&self)->u16 { self.0 } }
pub enum TransportError { Http{status:http::StatusCode,headers:Option<http::HeaderMap>,
    body:Option<String>,url:Option<String>,retry_after:Option<()>},RetryLimit,ResponseTooLarge{},Timeout,
    Connection(String),Network(String),Build(String),Policy(String) }
pub enum ApiError { """
        + ",".join(variants)
        + """ }
impl std::fmt::Display for ApiError {
    fn fmt(&self,f:&mut std::fmt::Formatter)->std::fmt::Result { f.write_str("""
        + ws
        + """) }
}
"""
        + "\n".join(definitions)
        + defaults
        + """
fn main(){
    for e in ["""
        + ",".join("ApiError::" + rust for rust, _ in cases)
        + """] {
        println!("{}",serde_json::to_string(&telemetry_api_error_message(&e)).unwrap());
    }
    for id in ["lmstudio","ollama","other"] {
        println!("{}",serde_json::to_string(&get_default_model_for_oss_provider(id)).unwrap());
        for url in [None, Some(None), Some(Some("invalid")), Some(Some("local"))] {
            let provider = url.map(|value|ModelProviderInfo{base_url:value.map(str::to_owned)});
            let task = ensure_oss_provider_ready(id,provider.as_ref(),None,HttpClientFactory);
            let Poll::Ready(result)=std::pin::pin!(task).poll(&mut Context::from_waker(Waker::noop()))
                else { panic!("offline fixture yielded") };
            let error=result.err().map(|e| (format!("{:?}",e.kind()),e.to_string()));
            println!("{}",serde_json::to_string(&error).unwrap());
        }
    }
    let mut lines = std::io::stdin().lines();
    for line in lines.by_ref().take(HEADER_COUNT) {
        let pairs: Vec<(String, Vec<u8>)> = serde_json::from_str(&line.unwrap()).unwrap();
        let mut headers = http::HeaderMap::new();
        for (name, bytes) in pairs {
            headers.append(http::HeaderName::from_bytes(name.as_bytes()).unwrap(),
                http::HeaderValue::from_bytes(&bytes).unwrap());
        }
        let err = ApiError::Transport(TransportError::Http{ status:http::StatusCode::UNAUTHORIZED,
            headers:Some(headers),body:None,url:None,retry_after:None });
        let ctx = extract_response_debug_context_from_api_error(&err);
        println!("{}",serde_json::to_string(&(ctx.request_id,ctx.cf_ray,ctx.auth_error,ctx.auth_error_code)).unwrap());
    }
    for line in lines.by_ref().take(CONFIG_COUNT) {
        let apps = plugin_config::parse_plugin_app_config(&line.unwrap()).ok().map(|v|
            v.into_iter().map(|a|(a.name,a.connector_id.0,a.category)).collect::<Vec<_>>());
        println!("{}",serde_json::to_string(&apps).unwrap());
    }
    for line in lines {
        println!("{}",serde_json::to_string(&copy_args::check(&line.unwrap())).unwrap());
    }
}
""".replace("HEADER_COUNT", str(len(HEADERS))).replace("CONFIG_COUNT", str(len(CONFIGS)))
    )
    subprocess.run(
        ["cargo", "test", "--offline", "--quiet", "--target-dir", "target"],
        cwd=stage,
        check=True,
    )
    result = subprocess.run(
        ["cargo", "run", "--offline", "--quiet", "--target-dir", "target"],
        cwd=stage,
        check=True,
        text=True,
        input="\n".join(
            [json.dumps(case, default=list) for case in HEADERS] + CONFIGS + COPY_CASES
        )
        + "\n",
        stdout=subprocess.PIPE,
    )
    values = iter(map(json.loads, result.stdout.splitlines()))
    checks = []
    for _, variant in cases:
        checks.append(
            f"assert parity.ctx.telemetry_api_error_message(.{variant}) == {json.dumps(next(values))}"
        )

    def option(value):
        return ".None" if value is None else f".Some({json.dumps(value)})"

    for key in ("lmstudio", "ollama", "other"):
        checks.append(
            f'assert parity.oss.get_default_model_for_oss_provider("{key}") == {option(next(values))}'
        )
        for url in (False, None, "invalid", "local"):
            info = (
                ".None"
                if url is False
                else f".Some(parity.oss.ProviderInfo {{ base_url: {option(url)} }})"
            )
            call = f'parity.oss.ready("{key}", {info})'
            error = next(values)
            if error is None:
                checks.append(f"assert {call} is .None")
            else:
                kind, message = error
                kind = "Transport(.TimedOut)" if kind == "TimedOut" else kind
                label = f"error{len(checks)}"
                checks.extend(
                    [
                        f"let .Some({label}) = {call} else {{ assert false; return }}",
                        f"assert {label}.kind == .{kind} && {label}.message == {json.dumps(message)}",
                    ]
                )
    for i, pairs in enumerate(HEADERS):
        headers = ", ".join(
            f"parity.headers.Header {{ name: {json.dumps(name)}, bytes: {list(value)}, sensitive: false }}"
            for name, value in pairs
        )
        checks.append(
            f"let h{i} = parity.headers.CodexHeaderMap.from_http([{headers}])"
        )
        checks.append(
            f"let ctx{i} = parity.ctx.extract_response_debug_context_from_api_error(.Transport(.Http {{ status: 401, headers: .Some(move h{i}) }}))"
        )
        for field, value in zip(
            ("request_id", "cf_ray", "auth_error", "auth_error_code"),
            next(values),
            strict=True,
        ):
            checks.append(f"assert ctx{i}.{field} == {option(value)}")
    for i, config in enumerate(CONFIGS):
        expected = next(values)
        call = f"parity.apps.parse_plugin_app_config({json.dumps(config)})"
        if expected is None:
            checks.append(f"assert !valid({json.dumps(config)})")
        else:
            checks.append(f"let apps{i} = {call}?")
            checks.append(f"assert apps{i}.len() == {len(expected)}")
            for j, (name, connector, category) in enumerate(expected):
                checks.append(
                    f"assert apps{i}[{j}] == parity.apps.AppDeclaration {{ name:{json.dumps(name)}, connector_id:{json.dumps(connector)}, category:{option(category)} }}"
                )
    for raw in COPY_CASES:
        expected = next(values)
        call = f"copy_args({json.dumps(raw)})"
        if expected is None:
            checks.append(f"assert {call} is .None")
        else:
            checks.append(f"assert {call} == .Some({json.dumps(expected)})")
    if list(values):
        raise ValueError("unexpected extra oracle output")
    return checks


def main(root, blood):
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        checks = oracle(root, stage)
        package = stage / "blood"
        package.mkdir()
        (package / "package.blood").write_text(
            'Package { name: "parity", version: "0.1.0", caps: [] }\n'
        )
        for file, ns in [
            ("codex_connectors_extension/lib", "apps"),
            ("codex_multi_env_copy_file/lib", "transfer"),
            ("codex_utils_oss/lib", "oss"),
            ("codex_response_debug_context/lib", "ctx"),
            ("codex_http_client/request_ids", "headers"),
        ]:
            text = (ROOT / "crates" / (file + ".blood")).read_text()
            body = text.split("\n", 1)[1].replace(
                "codex_http_client.request_ids.", "parity.headers."
            )
            if ns == "oss":
                fixture = (ROOT / "crates/codex_utils_oss/tests.blood").read_text()
                body += fixture[
                    fixture.index("priv layer Offline") : fixture.index(
                        "priv fn failure"
                    )
                ]
                body += """
pub fn ready(id: str, info: Option<ProviderInfo>) -> Option<ProviderError> {
    provide { Offline } {
        ensure_oss_provider_ready(id, info, .None) catch { e => { return .Some(move e) } }
    }
    .None
}
"""
            (package / (ns + ".blood")).write_text(f"namespace parity.{ns}\n" + body)
        (package / "tests.blood").write_text(
            """namespace parity
priv fn copy_args(text: str) -> Option<Vec<str>> {
    let tool = parity.transfer.CopyFileTool {}
    let a = tool.environment_arguments(.Some(text.clone())) catch { _ => { return .None } }
    .Some([move a.source_environment_id,move a.source_path,move a.target_environment_id,move a.target_path])
}
priv fn valid(text: str) -> bool {
    let apps = parity.apps.parse_plugin_app_config(text) catch { _ => { return false } }
    true
}
test "Rust native library parity" {
    """
            + "\n    ".join(checks)
            + "\n}\n"
        )
        result = subprocess.run(
            [blood, "test"],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=package,
            env={
                **os.environ,
                "BLOOD_DAEMON": "0",
                "BLOOD_CACHE_DIR": str(stage / "cache"),
            },
        )
        print(result.stdout, end="")
        if result.returncode:
            lines = (package / "tests.blood").read_text().splitlines()
            for line in re.findall(r"tests\.blood:(\d+)", result.stdout):
                if 0 < int(line) <= len(lines):
                    print(lines[int(line) - 1])
            result.check_returncode()
        print(
            f"Compared model defaults, 12 offline readiness cases, telemetry labels, {len(HEADERS)} response headers, {len(CONFIGS)} plugin configs and {len(COPY_CASES)} copy arguments with Rust"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), sys.argv[2])
