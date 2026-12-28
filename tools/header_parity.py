"""Compare the generated resolver with Rust's build_header_map and http crate."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root = Path(sys.argv[1]).resolve()
blood = sys.argv[2]
source = (root / "model-provider-info/src/lib.rs").read_text()
start = source.index("    pub fn build_header_map(")
method = source[start : source.index("\n    }", start) + 6]
versions = [
    p["version"]
    for p in tomllib.loads((root / "Cargo.lock").read_text())["package"]
    if p["name"] == "http" and p["version"].startswith("1.")
]
if len(versions) != 1:
    raise ValueError("Expected one locked http 1.x version")
values = [
    "",
    " ",
    "\t",
    " \t ",
    " \ttext\t ",
    "猫",
    "\u00a0",
    "\u0085",
    "\u200b",
    "\u3000",
    "bad\r\nnext: bad",
    "a\x7f",
    "a\x01b",
    "a\tb",
    "{{literal}}",
]
env = {"PATH": os.environ["PATH"]}
for i, value in enumerate(values):
    env[f"R2B_HEADER_{i}"] = value
rust = r"""
#[allow(dead_code)]
mod header_map;
use std::collections::HashMap;
use codex_utils_redacted_string::RedactedString;
use http::{HeaderMap,header::{HeaderName,HeaderValue}};
type CodexResult<T> = Result<T,()>;
struct Inputs {
    http_headers:Option<HashMap<String,RedactedString>>,
    env_http_headers:Option<HashMap<String,String>>,
}
impl Inputs {
METHOD
}
fn run(key:String,value:String,variable:String) {
    let input = Inputs {
        http_headers: Some(HashMap::from([(key,RedactedString::from(value))])),
        env_http_headers: Some(HashMap::from([("X-VAL".into(),variable)])),
    };
    let map=input.build_header_map().unwrap();
    let output=map.iter().map(|(k,v)|(k.as_str(),std::str::from_utf8(v.as_bytes()).unwrap())).collect::<HashMap<_,_>>();
    println!("{}",serde_json::to_string(&output).unwrap());
}
fn main(){
    for n in 0..=255u8 {
        let mut map=HeaderMap::new();
        let value=HeaderValue::from_str(&char::from(n).to_string()).unwrap_or_else(|_|HeaderValue::from_static(""));
        map.append("x-request-id", value);
        map.append("x-request-id", HeaderValue::from_static("duplicate"));
        map.append("x-oai-request-id", HeaderValue::from_static("backup"));
        let ids=header_map::CodexHeaderMap::from(map);
        println!("{}",serde_json::to_string(&ids.preferred_request_id()).unwrap());
    }
    for n in 0..=255u8 {
        for sensitive in [false,true] {
            let mut map=HeaderMap::new();
            let mut value=HeaderValue::from_bytes(&[n]).unwrap_or_else(|_|HeaderValue::from_static(""));
            value.set_sensitive(sensitive);
            map.append("x-request-id",value);
            map.append("x-request-id",HeaderValue::from_static("duplicate"));
            map.append("x-ms-request-id",HeaderValue::from_static("ms"));
            map.append("cf-ray",HeaderValue::from_static("ray"));
            map.append("authorization",HeaderValue::from_static("excluded"));
            let ids=header_map::CodexHeaderMap::from(map);
            let summary=ids.request_id_summary();
            let copy=ids.copy_request_id_headers().into_http();
            let values=copy.get_all("x-request-id").iter().map(|v|(v.as_bytes(),v.is_sensitive())).collect::<Vec<_>>();
            println!("{}",serde_json::json!([ids.preferred_request_id(),summary.to_string(),format!("{summary:?}"),copy.len(),values]));
        }
    }
    for n in 0..=255u8 {
        let c=char::from(n);
        run(format!("x{c}key"),"ok".into(),"MISSING".into());
        run("X-Key".into(),format!("a{c}b"),"MISSING".into());
    }
    for i in 0..COUNT {run("x-val".into(),"fallback".into(),format!("R2B_HEADER_{i}"));}
    for n in [0,65535,65536] {run("a".repeat(n),"".into(),"MISSING".into());}
}
""".replace("METHOD", method).replace("COUNT", str(len(values) + 1))
driver = r"""
namespace codex_http_client

fn run(key:str, value:str, variable:str) needs { std.sys.Env, std.sys.Stdio } fails { std.sys.IoError } {
    let extra = Map.new<str,str>()
    extra.insert(key.clone(), value.clone())
    let variables = Map.new<str,str>()
    variables.insert("X-VAL",variable.clone())
    let output = codex_http_client.provider_headers.build_header_map(extra,variables)
    std.sys.Stdio.write_out("${std.json.encode(output)}\n")?
}

pub fn main() needs { std.sys.Env, std.sys.Stdio } fails { std.sys.IoError } {
    for n in 0..=255 {
        let first = Map.new<str,str>()
        let c = ""
        std.text.push_scalar(mut c,n.to_u32())
        first.insert("x-request-id", move c)
        first.insert("x-oai-request-id","backup")
        let .Some(id) = codex_http_client.request_ids.preferred_request_id(first) else { return }
        std.sys.Stdio.write_out("${std.json.encode(id)}\n")?
    }
    for n in 0..=255 {
        for k in 0..2 {
            let h = codex_http_client.request_ids.CodexHeaderMap.default()
            let bytes = Vec.new<u8>()
            if n == 9 || (n >= 32 && n != 127) { bytes.push(n.to_u8()) }
            h.append(codex_http_client.request_ids.Header { name:"X-Request-ID",bytes:move bytes,sensitive:k==1 })
            h.append(codex_http_client.request_ids.Header { name:"x-request-id",bytes:std.bytes.of_str("duplicate"),sensitive:false })
            h.append(codex_http_client.request_ids.Header { name:"x-ms-request-id",bytes:std.bytes.of_str("ms"),sensitive:false })
            h.append(codex_http_client.request_ids.Header { name:"cf-ray",bytes:std.bytes.of_str("ray"),sensitive:false })
            h.append(codex_http_client.request_ids.Header { name:"authorization",bytes:std.bytes.of_str("excluded"),sensitive:false })
            let summary = h.request_id_summary()
            let copy = codex_http_client.request_ids.CodexHeaderMap.into_http(h.copy_request_id_headers())
            let w = std.json.Writer.new()
            w.begin_array()
            w.value(h.preferred_request_id() ?? "")
            w.value("$summary")
            w.value(summary.debug())
            w.value(copy.len())
            w.begin_array()
            for v in copy {
                if std.text.eq_ignore_ascii_case(v.name,"x-request-id") {
                    w.begin_array()
                    w.value(v.bytes)
                    w.value(v.sensitive)
                    w.end_array()
                }
            }
            w.end_array()
            w.end_array()
            std.sys.Stdio.write_out("${std.json.Writer.finish(move w)}\n")?
        }
    }
    for n in 0..=255 {
        let c = ""
        std.text.push_scalar(mut c,n.to_u32())
        run("x${c}key","ok","MISSING")?
        run("X-Key","a${c}b","MISSING")?
    }
    for i in 0..COUNT { run("x-val","fallback","R2B_HEADER_$i")? }
    let name = ""
    run(name,"","MISSING")?
    for _ in 0..65535 { name.push("a") }
    run(name,"","MISSING")?
    name.push("a")
    run(name,"","MISSING")?
}
""".replace("COUNT", str(len(values) + 1))
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "Cargo.toml").write_text(
        '[package]\nname="header-oracle"\nversion="0.0.0"\nedition="2024"\n[dependencies]\n'
        + f'http="={versions[0]}"\nserde_json="1"\ncodex-utils-redacted-string={{path='
        + json.dumps(str(root / "utils/redacted-string"))
        + '}\nref-cast="1"\ntracing="0.1"\n'
    )
    (stage / "src").mkdir()
    shutil.copyfile(root / "http-client/src/header_map.rs", stage / "src/header_map.rs")
    shutil.copyfile(
        root / "http-client/src/header_map_tests.rs", stage / "src/header_map_tests.rs"
    )
    with (stage / "Cargo.toml").open("a") as f:
        f.write('[dev-dependencies]\npretty_assertions="1"\n')
    (stage / "src/main.rs").write_text(rust)
    subprocess.run(["cargo", "test", "--offline", "--quiet"], cwd=stage, check=True)
    shutil.copyfile("crates/codex_http_client/request_ids.blood", stage / "request_ids.blood")
    target = stage / "target"
    subprocess.run(
        ["cargo", "build", "--release", "--offline", "--target-dir", target],
        cwd=stage,
        check=True,
    )
    (stage / "package.blood").write_text(
        'Package { name: "codex_http_client", version: "0.1.0", entry: "codex_http_client.main" }\n'
    )
    (stage / "main.blood").write_text(driver)
    shutil.copyfile("crates/codex_http_client/provider_headers.blood", stage / "provider_headers.blood")
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)

    def results(binary):
        return [
            json.loads(line)
            for line in subprocess.check_output([binary], cwd=stage, env=env).split(
                b"\n"
            )
            if line
        ]

    expected = results(target / "release/header-oracle")
    actual = results(stage / "probe")
    if len(expected) != 1280 + len(values) + 4:
        raise ValueError("unexpected fixture size")
    for i, (a, b) in enumerate(zip(expected, actual, strict=True)):
        if a != b:
            raise ValueError(
                f"header case {i} Rust {str(a)[:100]} Blood {str(b)[:100]}"
            )
    print(f"{len(expected)} header resolutions matched Rust http {versions[0]}")
