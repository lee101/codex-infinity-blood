"""Compare structured provider errors and fallback formatting against codex-protocol."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def section(source, start, stop):
    if source.count(start) != 1 or source.count(stop) != 1:
        raise ValueError(f"unexpected codex-protocol source layout: {start}")
    begin = source.index(start)
    return source[begin : source.index(stop, begin)]


def oracle(stage, root):
    project = stage / "rust"
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(
        Path(__file__).with_name("protocol_error_oracle.rs"), project / "src/main.rs"
    )
    # Compile the exact definition, extraction, Display, UTF-8 cutoff and
    # upstream tests without linking unrelated protocol transport services.
    src = root / "protocol/src"
    code = (src / "error.rs").read_text()
    definition = section(
        code,
        "#[derive(Clone, Debug)]\npub struct UnexpectedResponseError {",
        "/// Runtime denial cannot be repaired",
    )
    methods = section(
        code, "const UNEXPECTED_RESPONSE_BODY_MAX_BYTES:", "fn truncate_text("
    )
    tests = section(
        (src / "error_tests.rs").read_text(),
        "#[test]\nfn unexpected_status_non_html_is_unchanged()",
        "#[test]\nfn usage_limit_reached_includes_hours_and_minutes()",
    )
    if tests.count("#[test]\nfn unexpected_status_") != 6:
        raise ValueError("unexpected upstream status test inventory")
    (project / "src/unexpected.rs").write_text(definition + methods + tests)
    (project / "Cargo.toml").write_text("""[package]
name="protocol-error-probe"
version="0.1.0"
edition="2024"
[dependencies]
http="1"
serde_json={version="1",features=["arbitrary_precision"]}
[profile.dev]
debug=0
""")
    target = project / "target"
    for command in ("test", "build"):
        subprocess.run(
            ["cargo", command, "--quiet", "--offline", "--target-dir", target],
            cwd=project,
            check=True,
            timeout=180,
        )
    return target / "debug/protocol-error-probe"


def consumer(stage, blood):
    project = stage / "consumer"
    for name in ("codex_protocol", "codex_utils_model_facing_id"):
        crate = Path("crates", name)
        shutil.copytree(
            crate, project / crate, ignore=shutil.ignore_patterns("*tests.blood")
        )
    (project / "workspace.blood").write_text(
        'Workspace { members: [".","crates/*"], toolchain: "0.0.24" }\n'
    )
    shutil.copyfile(
        Path(__file__).with_name("protocol_error_consumer.blood.in"),
        project / "main.blood",
    )
    (project / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", '
        'deps: [Dep { name: "codex_protocol", caps: [] }], caps: [.Stdio] }\n'
    )
    subprocess.run(
        [blood, "build", "-o", "probe"], cwd=project, check=True, timeout=180
    )
    return project / "probe"


def cases():
    for status in range(100, 1000):
        yield {"status": status, "body": " failure "}
    for body in (
        "",
        "\t\u3000",
        " x " * 340,
        "a" * 1000,
        "a" * 1001,
        "a" * 999 + "猫",
        "😀" * 251,
        "null",
        '{"error":null}',
        '{"message":"ignored"}',
        '{"error":{"message":40}}',
        '{"error":{"message":"   "}}',
        '{"error":{"message":"first","message":"second"}}',
        r'{"error":{"message":"ok"},"other":"\udfff"}',
        r'{"error":{"message":"\ud83d\ude00"}}',
        json.dumps({"error": {"message": " \n\u3000busy\u00a0\t"}}),
        json.dumps({"error": {"message": "猫" * 500}}),
    ):
        yield {"status": 503, "body": body}
    for override in (None, "", "custom"):
        for mask in range(32):
            row = {
                "user_message": override,
                "status": 403,
                "body": '{"error":{"message":"  provider  "}}',
            }
            for i, name in enumerate(
                (
                    "url",
                    "cf_ray",
                    "request_id",
                    "identity_authorization_error",
                    "identity_error_code",
                )
            ):
                if mask & (1 << i):
                    row[name] = "" if name == "cf_ray" else name
            yield row


def main(stage, root, blood):
    rows = list(cases())
    payload = json.dumps(rows).encode()

    def run(binary):
        out = subprocess.check_output([binary], input=payload, timeout=30)
        return [json.loads(line) for line in out.splitlines()]

    expected = run(oracle(stage, root))
    actual = run(consumer(stage, blood))
    for row, want, got in zip(rows, expected, actual, strict=True):
        if want != got:
            raise AssertionError((row, want, got))
    print(f"Matched {len(rows)} Rust unexpected response extraction and display cases")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
