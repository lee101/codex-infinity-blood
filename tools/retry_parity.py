"""Compare Codex's RetryAfter against generated Blood with two fixed clocks."""

import calendar
import datetime
import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
source = root / "http-client/src/retry_after.rs"
generated = subprocess.check_output(
    [compiler, "retry-after", source, "codex_http_client.retry_after"]
)
if generated != Path("crates/codex_http_client/retry_after.blood").read_bytes():
    raise SystemExit("Stale retry_after.blood")
errors = subprocess.check_output(
    [compiler, "http-errors", source.parent, "codex_http_client.http_errors"]
)
if errors != Path("crates/codex_http_client/http_errors.blood").read_bytes():
    raise SystemExit("Stale http_errors.blood")
packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]


def version(name, major="1."):
    [result] = [
        p["version"]
        for p in packages
        if p["name"] == name and p["version"].startswith(major)
    ]
    return result


cases = [
    "",
    " ",
    "0",
    "00000000000000000000000001",
    "2",
    "4",
    "30",
    "  3\t",
    "\u20030\u3000",
    "猫",
    "-1",
    "+1",
    "1.5",
    "1_0",
    "7s",
    "١٢",
    "0x7",
    "1\0",
    "18446744074",
    str(2**62),
    str(2**63),
    str(2**64 - 1),
    str(2**64),
    "9" * 512,
    "Thu, 01 Jan 1970 00:00:00 GMT",
    "Sun, 31 Dec 2023 23:59:60 GMT",
    "Mon, 01 Jan 2024 00:00:01 GMT",
    "Mon, 01 Jan 2024 00:00:04 GMT",
    "Tue, 29 Feb 2100 12:00:00 GMT",
    "Fri, 31 Dec 9999 23:59:59 GMT",
]
for year in [1969, 1970, 1994, 1999, 2000, 2024, 2069, 2070, 2100, 2263, 2400, 9999]:
    for month in range(1, 13):
        for day in [1, calendar.monthrange(year, month)[1]]:
            dt = datetime.datetime(year, month, day, 8, 49, 37)
            dates = [
                dt.strftime("%a, %d %b %Y %H:%M:%S GMT"),
                dt.strftime("%a %b %e %H:%M:%S %Y"),
            ]
            if 1970 <= year < 2070:
                dates.append(dt.strftime("%A, %d-%b-%y %H:%M:%S GMT"))
            cases.extend(dates)
for example in [
    "Sun, 06 Nov 1994 08:49:37 GMT",
    "Sunday, 06-Nov-94 08:49:37 GMT",
    "Sun Nov  6 08:49:37 1994",
]:
    for i in range(len(example)):
        for c in [" ", "9", "X", "é"]:
            cases.append(example[:i] + c + example[i + 1 :])
payload = json.dumps(cases, ensure_ascii=False).encode()
# Replace only the wall-clock read. Tokio supplies the frozen monotonic clock.
reference = source.read_text()
if reference.count("SystemTime::now()") != 1:
    raise ValueError("expected one wall time sample")
reference = reference.replace(
    "SystemTime::now()",
    "SystemTime::UNIX_EPOCH + Duration::new(1704067200, 875000000)",
)
# The oracle exercises actual error.rs and retry_after.rs. No requests or
# policy errors are constructed. Model the two unrelated error owners locally.
oracle = r"""
mod client { pub type HttpError = std::io::Error; }
mod retry_after { pub use super::RetryAfter; }
type NetworkPolicyDenied = std::fmt::Error;
#[allow(dead_code)]
mod error;
fn main(){
    let runtime=tokio::runtime::Builder::new_current_thread().enable_time().start_paused(true).build().unwrap();
    runtime.block_on(async {
        let values:Vec<String>=serde_json::from_reader(std::io::stdin()).unwrap();
        let base=Instant::now();
        let advice=values.iter().map(|v|error::TransportError::Http {
            status: http::StatusCode::TOO_MANY_REQUESTS, url: None, headers: None, body: None,
            retry_after: RetryAfter::from_header(v),
        }).collect::<Vec<_>>();
        tokio::time::advance(Duration::from_millis(2750)).await;
        for item in advice {
            if let Some(t)=item.retry_after() {
                let d=t.deadline().duration_since(base);
                let r=t.remaining_delay();
                println!("{} {} {} {}",d.as_secs(),d.subsec_nanos(),r.as_secs(),r.subsec_nanos());
            }else{println!("none");}
        }
    });
}
"""
driver = r"""
namespace codex_http_client.retry_after
pub fn main() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    let bytes = std.sys.Stdio.read_all_bytes(1048576)?
    let raw = bytes.to_str() catch { _ => { return 1 } }
    let cases = std.json.decode<Vec<str>>(raw) catch { _ => { return 2 } }
    let base: u64 = 9800000000
    for value in cases {
        let failure: codex_http_client.http_errors.TransportError = .Http {
            status: 429, url: .None, headers: .None, body: .None,
            retry_after: from_header_at(value, 1704067200875000000i64, base),
        }
        if failure.retry_after() is .Some(t) {
            let d = remaining_at(t, base)
            let r = remaining_at(t, base+2750000000)
            std.sys.Stdio.write_out("${d.seconds} ${d.nanos} ${r.seconds} ${r.nanos}\n")?
        } else { std.sys.Stdio.write_out("none\n")? }
    }
    0
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "src").mkdir()
    (stage / "Cargo.toml").write_text(f"""
[package]
name="retry-oracle"
version="0.1.0"
edition="2024"
[dependencies]
tokio={{version="={version("tokio")}",features=["time","test-util","rt"]}}
http="={version("http")}"
httpdate="={version("httpdate")}"
thiserror="={version("thiserror", "2.")}"
serde_json="1"
""")
    (stage / "src/error.rs").write_bytes((source.parent / "error.rs").read_bytes())
    (stage / "src/main.rs").write_text(reference + "\n" + oracle)
    subprocess.run(
        ["cargo", "build", "--offline", "--target-dir", "target"], cwd=stage, check=True
    )
    (stage / "package.blood").write_text(
        'Package { name: "codex_http_client", version: "0.1.0", entry: "codex_http_client.retry_after.main" }\n'
    )
    (stage / "library.blood").write_bytes(generated)
    (stage / "errors.blood").write_bytes(errors)
    for name in ("network_policy.blood", "request_ids.blood"):
        (stage / name).write_bytes(Path("crates/codex_http_client", name).read_bytes())
    (stage / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)

    def run(path):
        return subprocess.check_output(
            [stage / path], input=payload, timeout=20
        ).splitlines()

    for case, expected, actual in zip(
        cases, run("target/debug/retry-oracle"), run("probe"), strict=True
    ):
        if expected != actual:
            raise ValueError(f"Retry-After {case!r} Rust {expected!r} Blood {actual!r}")
    print(f"{len(cases)} matched deadlines and remaining delays after 2.75 seconds")
