"""Exercise original HTTP permit transitions and the TUI requirements projection offline."""

import itertools
import json
import random
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
code = subprocess.check_output([compiler, "network-policy", root, "probe"])
if (
    code.replace(b"namespace probe", b"namespace codex_http_client.network_policy")
    != Path("crates/codex_http_client/network_policy.blood").read_bytes()
):
    raise SystemExit("stale HTTP network policy")
urls = [
    f"{scheme}://{host}/path?a=1"
    for scheme, host in itertools.product(
        ["http", "https", "ftp", "ws", "wss"],
        [
            "example.com",
            "EXAMPLE.com.:8443",
            "sub.example.com",
            "example.com.evil.test",
            "example.com@evil.test",
            "example.com..",
            "127.1",
            "[::1]",
            "é.test",
            "EXAMPLE.COM:443",
            "evil.test@example.com",
        ],
    )
]
servers = [
    {},
    {"requirements": None},
    {"requirements": {}},
    {"requirements": {"application": None}},
    {"requirements": {"application": {}}},
]
for network in [
    None,
    {},
    True,
    {"enabled": False},
    {"enabled": True, "domains": None},
] + [
    {"enabled": enabled, "domains": domains}
    for domains, enabled in itertools.product(
        [
            {},
            {"example.com": "allow"},
            {"example.com": "deny"},
            {"evil.test": "allow"},
            {"example.com": "ask"},
            {"example.com": "allow", "evil.test": "allow"},
            {"EXAMPLE.COM": "allow"},
        ],
        [False, True],
    )
]:
    servers.append({"requirements": {"application": {"network": network}}})
rng = random.Random(239)
cases = []
for url, server in itertools.product(urls, servers):
    for steps in [
        "pakuuapkrrpkdapufkapxsoaupk",
        "umpkmmparkfmapxomsap",
        "".join(rng.choices("pkrudmsfxoa", k=32)),
    ]:
        cases.append([url, steps, json.dumps(server)])
payload = json.dumps(cases, ensure_ascii=False)


def run(args):
    rows = subprocess.check_output(args, input=payload, text=True, cwd=wd, timeout=180)
    return [json.loads(line) for line in rows.splitlines()]


with tempfile.TemporaryDirectory() as tmp:
    wd = Path(tmp)
    (wd / "package.blood").write_text('Package { name: "probe", entry:"probe.main" }\n')
    (wd / "main.blood").write_bytes(Path("tools/network_probe.blood.in").read_bytes())
    (wd / "policy.blood").write_bytes(code)
    subprocess.run([blood, "build", "-o", "probe"], check=True, cwd=wd)
    (wd / "src").mkdir()
    source = root / "http-client/src/network_policy.rs"
    (wd / "src/main.rs").write_text(
        f"#[path={json.dumps(str(source))}] mod policy;\n"
        + Path("tools/network_oracle.rs").read_text()
    )
    server = (root / "tui/src/app_server_session/network_policy.rs").read_text()
    contract = (
        "impl Snapshot {\n"
        + server[
            server.index("    fn destinations(") : server.index(
                "    pub(crate) fn refresh("
            )
        ]
        + "}\n"
    )
    for module, item in [
        ("config", "pub enum NetworkDomainPermission {"),
        ("application", "pub struct ApplicationNetworkRequirements {"),
    ]:
        s = (root / f"app-server-protocol/src/protocol/v2/{module}.rs").read_text()
        i = s.index(item)
        # Keep the actual Serde attributes, omitting TS and schema-only derives.
        attributes = s[s.rindex("#[derive(", 0, i) : i]
        contract += "#[derive(Deserialize,PartialEq,Eq)]\n"
        contract += "".join(
            line + "\n"
            for line in attributes.splitlines()
            if line.startswith("#[serde(")
        )
        contract += s[i : s.index("\n}", i) + 2] + "\n"
    (wd / "src/requirements.rs").write_text(contract)
    packages = tomllib.loads((root / "Cargo.lock").read_text())["package"]

    def version(name):
        matches = [
            p["version"]
            for p in packages
            if p["name"] == name
            and (name != "thiserror" or p["version"].startswith("2."))
        ]
        if len(matches) != 1:
            raise ValueError(f"Expected one locked version for {name}")
        return "=" + matches[0]

    (wd / "Cargo.toml").write_text(f"""[package]
name="cib-permit-oracle"
version="0.0.0"
edition="2024"
[dependencies]
serde={{version="{version("serde")}",features=["derive"]}}
serde_json="{version("serde_json")}"
thiserror="{version("thiserror")}"
tokio={{version="{version("tokio")}",features=["sync","rt","macros","time"]}}
url="{version("url")}"
[dev-dependencies]
pretty_assertions="{version("pretty_assertions")}"
""")
    flags = ["--offline", "--quiet", "--target-dir", Path("target/permits").resolve()]
    subprocess.run(["cargo", "test", *flags], cwd=wd, check=True, timeout=180)
    expected = run(["cargo", "run", *flags])
    actual = run(["./probe"])
    mismatches = [
        (row, a, b) for row, a, b in zip(cases, expected, actual, strict=True) if a != b
    ]
    if mismatches:
        for row, a, b in mismatches[:4]:
            i = next(i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y)
            print(row, i, a[i], b[i])
        raise SystemExit(f"{len(mismatches)} mismatched network policy sequences")
    print(
        f"{len(cases)} network policy sequences and {sum(len(r[1]) for r in cases)} transitions matched Rust"
    )
