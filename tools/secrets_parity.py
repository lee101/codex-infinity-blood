"""Compare codex-secrets against Rust codex-secrets including bidirectional age-scrypt interop."""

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
from rust_oracle import compile_oracle


def build_fixtures(root: Path) -> dict:
    fx = {}
    plain = root / "plain_dir"
    plain.mkdir(parents=True)
    fx["plain_dir"] = str(plain)

    repo = root / "my-cool-repo"
    (repo / "nested" / "sub").mkdir(parents=True)
    subprocess.run(
        ["git", "init", "-q", "-b", "main"],
        cwd=repo,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    fx["repo"] = str(repo)
    fx["repo_sub"] = str(repo / "nested" / "sub")

    for ns in ("managed", "codex_auth", "mcp_oauth", "gateway_oauth"):
        h = root / f"home_{ns}"
        h.mkdir()
        fx[f"home_{ns}"] = str(h)

    fx["interop_r2b"] = str(root / "interop_r2b")
    fx["interop_b2r"] = str(root / "interop_b2r")
    (root / "interop_r2b").mkdir()
    (root / "interop_b2r").mkdir()
    return fx


def cases(fx: dict):
    for raw in [
        "GITHUB_TOKEN",
        "  API_KEY_2  ",
        "A",
        "0_9_Z",
        "",
        "   ",
        "lowercase",
        "BAD-DASH",
        "BAD SPACE",
        "BAD/SLASH",
        "ÉCLAIR",
    ]:
        yield ("secret_name", {"raw": raw})

    for env_id in ["prod", "  staging-1 ", "", "   ", "org/sub"]:
        yield ("secret_scope", {"env_id": env_id})

    for cwd in [fx["plain_dir"], fx["repo"], fx["repo_sub"], "/nonexistent/codex/test/path"]:
        yield ("env_id", {"cwd": cwd})

    for ns in ("managed", "codex_auth", "mcp_oauth", "gateway_oauth"):
        yield ("keyring_account", {"home": fx["plain_dir"], "ns": ns})

    for text in [
        "Bearer abcde+fghijklmnopqrstuvwxyz012345",
        "Bearer abcdefghijklmnop+secret_suffix",
        "Bearer sk-abcdefghijklmnopqrst+secret_suffix",
        "Bearer AKIAABCDEFGHIJKLMNOP/~secret_suffix",
        "Bearer AbcdefghijklMN09._~+/-==; echo done",
        "authorization: bEaReR\tabcdefghijklmnop",
        "Bearer   abcdefghijklmnop",
        "Bearer of good news",
        "Bearer abcdefghijklmno",
        "NotABearer abcdefghijklmnop",
        "Bearerabcdefghijklmnop",
        "Bearer\nabcdefghijklmnop",
        "Bearer\u00a0abcdefghijklmnop",
        "Bearer abcdefghijklmno\u212a",
        "sk-1234567890abcdefghij",
        "sk-1234567890abcdefghi",
        "prefix sk-1234567890abcdefghijXYZ suffix",
        "AKIA0123456789ABCDEF",
        "XAKIA0123456789ABCDEF",
        "AKIA0123456789ABCDEFX",
        "AKIA0123456789abcdef",
        "api_key=12345678",
        "api-key: '12345678'",
        "APIKEY = \"abcdefghij\"",
        "token = short77",
        "password: mysecretpassword next",
        "mysecret=12345678",
        "secret: 12345678 and token=abcdefgh9",
        "normal text with nothing sensitive",
    ]:
        yield ("redact_secrets", {"text": text})

    for cmd in [
        "curl -H 'Authorization: Bearer secret' https://example.com",
        "curl -H 'Cookie: sid=12345' https://example.com",
        "sshpass -p hunter2 ssh host",
        "mysql --password=secret db",
        "cli --token abcdef",
        "cli '--api-key' secret",
        "cli \"--token\" secret",
        "cmd --user=alice:pw",
        "curl -u alice:pw https://example.com",
        "curl -b session=xyz https://example.com",
        "curl --cookie=session=xyz https://example.com",
        "curl --user alice https://example.com",
        "echo -u not-curl https://example.com",
        "git clone https://alice:secret@github.com/org/repo.git",
        "git clone https://github.com/org/repo.git",
        "curl https://example.com/path?a=b@c",
        "echo sk-1234567890abcdefghij123",
        "echo github_pat_1234567890abcdefghij123",
        "echo ghp_1234567890abcdefghij123",
        "echo gho_1234567890abcdefghij123",
        "echo ghu_1234567890abcdefghij123",
        "echo ghs_1234567890abcdefghij123",
        "echo ghr_1234567890abcdefghij123",
        "echo ghx_1234567890abcdefghij123",
        "printf 'line1\\nsk-1234567890abcdefghij123'",
        "printf 'line1\\tghp_1234567890abcdefghij123'",
        "OPENAI_API_KEY=my secret with spaces\nPATH=/usr/bin",
        "AWS_SECRET_ACCESS_KEY=abcd1234efgh\nNEXT=ok",
        "PGPASSWORD=hunter2 psql",
        "NPM_AUTH_TOKEN=xyz123",
        "MY_AUTH=xyz123",
        "\"api_key\": \"secret-val\"",
        "Bearer abcdefghijklmnop1234 and AKIA0123456789ABCDEF",
        "ls -la /tmp/work",
    ]:
        yield ("redact_cmd", {"text": cmd})

    for ns in ("managed", "codex_auth", "mcp_oauth", "gateway_oauth"):
        yield ("local_roundtrip", {"home": fx[f"home_{ns}"], "ns": ns})


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_secrets").exists() and caps_for("codex_secrets") != "[]":
        return build_consumer(
            stage,
            compiler,
            "secrets_consumer.blood.in",
            "codex_secrets",
            "codex_keyring_store",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_sws"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace("members: [", 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_secrets", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_keyring_store", caps: [] }\n'
        "] }\n"
    )
    shutil.copyfile(Path(__file__).parent / "secrets_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def run_single(binary, row, env):
    out = subprocess.check_output([str(binary)], input=(row + "\n").encode(), env=env)
    return json.loads(out.decode().strip())


def main():
    root, compiler = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="secrets-parity-") as path:
        stage = Path(path).resolve()
        fx = build_fixtures(stage / "fixtures")
        rows = [op + " " + compact(data) for op, data in cases(fx)]
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-secrets"],
            Path(__file__).resolve().with_name("secrets_oracle.rs"),
            oracle,
            extra=("anyhow", "codex-keyring-store", "serde_json"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.environ.get("PATH", os.defpath))
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"secrets: {len(failures)} of {size} checks differ")

        # Bidirectional age-scrypt interop: Rust -> Blood and Blood -> Rust!
        interop_val = "cross-lang-age-payload-💡-0123456789"
        interop_pp = "c2VjcmV0LXBhc3NwaHJhc2UtMzItYnl0ZXM="
        r2b_write = run_single(
            oracle,
            "interop_write " + compact({"home": fx["interop_r2b"], "passphrase": interop_pp, "value": interop_val}),
            env,
        )
        assert r2b_write == {"ok": True}, r2b_write
        r2b_read = run_single(
            blood,
            "interop_read " + compact({"home": fx["interop_r2b"], "passphrase": interop_pp}),
            env,
        )
        assert r2b_read == {"value": interop_val}, f"Rust->Blood age interop failed: {r2b_read}"

        b2r_write = run_single(
            blood,
            "interop_write " + compact({"home": fx["interop_b2r"], "passphrase": interop_pp, "value": interop_val}),
            env,
        )
        assert b2r_write == {"ok": True}, b2r_write
        b2r_read = run_single(
            oracle,
            "interop_read " + compact({"home": fx["interop_b2r"], "passphrase": interop_pp}),
            env,
        )
        assert b2r_read == {"value": interop_val}, f"Blood->Rust age interop failed: {b2r_read}"

        accepted = sum(counts.values()) + 2
        total = size + 2
        print(f"secrets: {total} Rust comparisons (incl. 2 bidirectional age-scrypt interop), {accepted} accepted, {total - accepted} rejected")


if __name__ == "__main__":
    main()
