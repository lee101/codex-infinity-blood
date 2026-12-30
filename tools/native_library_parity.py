"""Compare three native Blood adapters with functions from a trusted codex-rs checkout."""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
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
    "not json",
    "{}{}",
]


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
            "Transport(TransportError::Http{status:Status(403)})",
            "Transport(.Http {status:403,headers:.None})",
        )
    )
    oss = (root / "utils/oss/src/lib.rs").read_text()
    defaults = oss[oss.index("pub fn get_default_model") : oss.index("/// Ensures")]
    definitions = []
    for package in ("lmstudio", "ollama"):
        key = package.upper() + "_OSS_PROVIDER_ID"
        definitions.append(
            f"const {key}: &str = {constant(root, 'model-provider-info', key)};"
        )
        definitions.append(
            f"mod codex_{package} {{ pub const DEFAULT_OSS_MODEL: &str = {constant(root, package, 'DEFAULT_OSS_MODEL')}; }}"
        )
    (stage / "Cargo.toml").write_text("""[package]
name="cib-port-oracle"
version="0.0.0"
edition="2024"
[dependencies]
serde={version="1",features=["derive"]}
serde_json="1"
indexmap={version="2",features=["serde"]}
""")
    src = stage / "src"
    src.mkdir()
    (src / "plugin_config.rs").write_text(
        (root / "connectors/src/plugin_config.rs").read_text()
    )
    (src / "main.rs").write_text(
        """
#![allow(dead_code,private_interfaces)]
extern crate self as codex_plugin;
pub struct AppConnectorId(String);
pub struct AppDeclaration { name:String, connector_id:AppConnectorId, category:Option<String> }
mod plugin_config;
struct Status(u16);
impl Status { fn as_u16(&self)->u16 { self.0 } }
enum TransportError { Http{status:Status},RetryLimit,ResponseTooLarge{},Timeout,
    Connection(String),Network(String),Build(String),Policy(String) }
enum ApiError { """
        + ",".join(variants)
        + """ }
impl std::fmt::Display for ApiError {
    fn fmt(&self,f:&mut std::fmt::Formatter)->std::fmt::Result { f.write_str("""
        + ws
        + """) }
}
"""
        + matches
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
    }
    for line in std::io::stdin().lines() {
        let apps = plugin_config::parse_plugin_app_config(&line.unwrap()).ok().map(|v|
            v.into_iter().map(|a|(a.name,a.connector_id.0,a.category)).collect::<Vec<_>>());
        println!("{}",serde_json::to_string(&apps).unwrap());
    }
}
"""
    )
    result = subprocess.run(
        ["cargo", "run", "--offline", "--quiet", "--target-dir", "target"],
        cwd=stage,
        check=True,
        text=True,
        input="\n".join(CONFIGS) + "\n",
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
            ("codex_connectors_extension/plugin_app", "apps"),
            ("codex_utils_oss/provider", "oss"),
            ("codex_response_debug_context/context", "ctx"),
            ("codex_http_client/request_ids", "headers"),
        ]:
            text = (ROOT / "crates" / (file + ".blood")).read_text()
            body = text.split("\n", 1)[1].replace(
                "codex_http_client.request_ids.", "parity.headers."
            )
            (package / (ns + ".blood")).write_text(f"namespace parity.{ns}\n" + body)
        (package / "tests.blood").write_text(
            """namespace parity
priv fn valid(text: str) -> bool {
    let apps = parity.apps.parse_plugin_app_config(text) catch { _ => { return false } }
    true
}
test "Rust native library parity" {
    """
            + "\n    ".join(checks)
            + "\n}\n"
        )
        subprocess.run(
            [blood, "test"],
            check=True,
            cwd=package,
            env={
                **os.environ,
                "BLOOD_DAEMON": "0",
                "BLOOD_CACHE_DIR": str(stage / "cache"),
            },
        )
        print(
            f"Compared model defaults, telemetry labels and {len(CONFIGS)} plugin configs with Rust"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), sys.argv[2])
