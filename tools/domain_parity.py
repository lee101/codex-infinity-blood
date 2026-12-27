"""Exhaustively compare short ordered domain lists with the production Rust crate."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
blood = sys.argv[2]
source = root / "network-policy-types"
rust = r"""
use codex_network_policy_types::{
    NetworkDomainPermission as P, NetworkDomainPermissionEntry as Row,
    NetworkDomainPermissions as Rules,
};
fn main() {
    for length in 0..=5 {
        for mut code in 0..6usize.pow(length) {
            let mut rules=Rules::default();
            for _ in 0..length {
                let pattern=if code % 2 == 0 {"猫.example"} else {"*.a"};
                let permission=[P::None,P::Allow,P::Deny][(code/2)%3];
                rules.entries.push(Row{pattern:pattern.into(),permission});
                code/=6;
            }
            let resolved=rules.effective_entries();
            for row in resolved {
                print!("{}={:?}|",row.pattern,row.permission);
            }
            let json=serde_json::to_string(&rules).unwrap();
            let decoded:Rules=serde_json::from_str(&json).unwrap();
            println!("{} {}",json,serde_json::to_string(&decoded).unwrap());
        }
    }
}
"""
driver = r"""
namespace codex_infinity_blood

fn resolve(length: u64, id: u64) -> str {
    let rules = codex_network_policy_types.NetworkDomainPermissions.default()
    let code = id
    for _ in 0..length {
        let pattern = if code % 2 == 0 { "猫.example" } else { "*.a" }
        let values = [codex_network_policy_types.NetworkDomainPermission.VNone, codex_network_policy_types.NetworkDomainPermission.VAllow, codex_network_policy_types.NetworkDomainPermission.VDeny]
        rules.entries.push(codex_network_policy_types.NetworkDomainPermissionEntry { pattern: move pattern, permission: values[(code/2)%3] })
        code /= 6
    }
    let result = rules.effective_entries()
    let out = ""
    for row in result {
        let label = match row.permission { .VNone => "None", .VAllow => "Allow", .VDeny => "Deny" }
        out.push("${row.pattern}=$label|")
    }
    let json = std.json.encode(rules)
    let decoded = std.json.decode<codex_network_policy_types.NetworkDomainPermissions>(json) catch { std.json.Bad { .. } => { return "decode failed" } }
    out.push("$json ${std.json.encode(decoded)}")
    move out
}

pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let count: u64 = 1
    for length in 0..=5 {
        for id in 0..count {
            std.sys.Stdio.write_out("${resolve(length, id)}\n")?
        }
        count *= 6
    }
}
"""
base = {
    "allowUpstreamProxy": False,
    "dangerouslyAllowAllUnixSockets": False,
    "managedAllowedDomainsOnly": True,
}
cases = {
    "EnvironmentNetworkPolicy": [
        json.dumps(base | fields, ensure_ascii=False)
        for fields in [
            {},
            {"requiresProxy": True},
            {"requiresProxy": False},
            {"transparentTcp": True, "allowLocalBinding": False},
            {"reviewDomains": ["猫", "*.example"]},
            {"reviewDomains": []},
            {"domains": {"猫": "deny", "a": "none"}},
            {"domains": None},
            {"unixSockets": {"/z": "deny", "/a": "allow"}},
            {"unixSockets": {}},
            {"domains": {"x": "invalid"}},
            {"unixSockets": {"x": "none"}},
            {"transparentTcp": None},
            {"reviewDomains": None},
            {"allowLocalBinding": True},
            {"extra": 1},
        ]
    ]
    + ["{}", "null", "[]"],
    "CredentialProviderConfig": [
        "{}",
        '{"auth":["basic","header","bearer","token"]}',
        '{"env":["NAME"],"header":"x-example","prefix":"abc","url_prefixes":["https://example.org"]}',
        '{"extra":true}',
        '{"auth":["invalid"]}',
        '{"auth":null}',
        '{"header":null}',
        '{"prefix":"a","prefix":"b"}',
    ],
    "NetworkDomainPermissions": [
        '{"a":"deny","a":"allow"}',
        '{"a":"None"}',
        '{"a":null}',
    ],
    "NetworkUnixSocketPermissions": [
        '{"z":"allow","a":"deny","z":"deny"}',
        '{"a":null}',
    ],
    "NetworkPolicyDecision": ['"ask"', '"deny"', '"allow"'],
    "NetworkDecisionSource": [
        '"baseline_policy"',
        '"mode_guard"',
        '"proxy_state"',
        '"decider"',
        '"unknown"',
    ],
}
rust_checks = []
blood_checks = []
for name, inputs in cases.items():
    for raw in inputs:
        rust_checks.append(
            f'println!("{{}}",serde_json::from_str::<codex_network_policy_types::{name}>(r##"{raw}"##).map(|v|serde_json::to_string(&v).unwrap()).unwrap_or_else(|_|"invalid".to_owned()));'
        )
        blood_checks.append(f'    check_{name}(r##"{raw}"##)?')
    driver += """
fn check_NAME(text: str) needs { std.sys.Stdio } fails { std.sys.IoError } {
    let v = std.json.decode<codex_network_policy_types.NAME>(text) catch {
        std.json.Bad { .. } => { std.sys.Stdio.write_out("invalid\\n")?; return }
    }
    std.sys.Stdio.write_out("${std.json.encode(v)}\\n")?
}
""".replace("NAME", name)
for name in ["CredentialAuthMethod", "CredentialProviderConfig"]:
    rust_checks.append(
        f'println!("{{}}",serde_json::to_string(&schemars::schema_for!(codex_network_policy_types::{name})).unwrap());'
    )
    blood_checks.append(
        f'    std.sys.Stdio.write_out("${{codex_network_policy_types.{name}.json_schema()}}\\n")?'
    )
rust = rust.replace("    for length", "\n".join(rust_checks) + "\n    for length")
driver = driver.replace("    let count:", "\n".join(blood_checks) + "\n    let count:")

with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    (work / "Cargo.toml").write_text(
        '[package]\nname="domain-oracle"\nversion="0.0.0"\nedition="2024"\n'
        '[dependencies]\nschemars="0.8.22"\nserde_json="1"\ncodex-network-policy-types={path='
        + json.dumps(str(source))
        + "}\n"
    )
    (work / "src").mkdir()
    (work / "src/main.rs").write_text(rust)
    expected = subprocess.check_output(
        ["cargo", "run", "--quiet", "--offline", "--release"], cwd=work
    ).splitlines()
    (work / "package.blood").write_text(
        'Package { name: "codex_infinity_blood", version: "0.1.0", entry: "codex_infinity_blood.main", deps: [Dep { name: "codex_network_policy_types", caps: [] }] }\n'
    )
    shutil.copyfile("workspace.blood", work / "workspace.blood")
    shutil.copytree(
        "crates/codex_network_policy_types", work / "crates/codex_network_policy_types"
    )
    (work / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=work, check=True)
    actual = subprocess.check_output([work / "probe"], cwd=work).splitlines()
    if len(expected) != 9331 + len(rust_checks) or len(actual) != len(expected):
        raise SystemExit(
            f"Unexpected domain result counts {len(expected)} {len(actual)}"
        )
    for i, (left, right) in enumerate(zip(expected, actual, strict=True)):
        if len(rust_checks) - 2 <= i < len(rust_checks) and json.loads(
            left
        ) == json.loads(right):
            continue
        if left != right:
            raise SystemExit(f"Case {i} Rust {left!r} Blood {right!r}")
    print(
        f"9331 ordered domain lists and {len(rust_checks)} policy and schema results matched Rust"
    )
