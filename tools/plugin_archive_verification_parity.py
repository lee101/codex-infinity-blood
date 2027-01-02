"""Compare codex-plugin-archive-verification metadata, RSA-2048 SPKI verification, key-cache validation, and telemetry against Rust."""

import base64
import copy
import hashlib
import itertools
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


def compile_rust_oracle(root, packages, src, oracle, extra):
    artifacts = subprocess.check_output(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--message-format=json",
            *itertools.chain.from_iterable(("-p", name) for name in packages),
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
        if any(path.suffix == ".rlib" for path in files):
            name = event["target"]["name"]
            libs[name] = [path for path in files if path.suffix in {".rlib", ".rmeta"}]

    cmd = ["rustc", "--edition=2024", src, "-o", oracle]
    for path in sorted(paths):
        cmd += ["-L", f"dependency={path}"]
    for package in (*packages, *extra):
        name = package.replace("-", "_")
        for file in libs[name]:
            cmd += ["--extern", f"{name}={file}"]
    subprocess.run(cmd, cwd=root, check=True)


def cases(root):
    fixture = json.loads(
        (Path(root) / "plugin-archive-verification/testdata/plugin_archive_signing_v1.json").read_text()
    )
    archive_b64 = fixture["archive_base64"]
    archive_bytes = base64.b64decode(archive_b64)
    tampered_bytes = bytes([archive_bytes[0] ^ 1]) + archive_bytes[1:]
    tampered_b64 = base64.b64encode(tampered_bytes).decode("ascii")
    tampered_sha256 = hashlib.sha256(tampered_bytes).hexdigest()

    auth = [["authorization", "Bearer user-token"], ["chatgpt-account-id", "account"]]

    # 1. RemotePluginArchiveDownload JSON decoding, redaction, and persistence
    for dl in [
        {},
        {"bundle_download_url": "https://example.com/plugin.tar.gz?token=secret", "id": "pluginrel_123", "bundle_size_bytes": 4096, "signing": fixture["signing"]},
        {"bundle_download_url": None, "bundle_size_bytes": 0, "id": ""},
        {"bundle_size_bytes": -5, "id": {"bad": "obj"}, "signing": {}},
        {"bundle_size_bytes": "123", "signing": None},
        {"bundle_size_bytes": 1.5, "signing": True},
        {"bundle_download_error": "unsigned_blocked"},
        {"bundle_download_error": "signature_rejected"},
        {"bundle_download_error": "invalid_metadata"},
        {"bundle_download_error": "url_unavailable"},
        {"bundle_download_error": "future_unknown_error"},
        {"bundle_download_error": {"nested": None}},
        {"bundle_download_error": None},
        {"bundle_download_url": 42},  # rejected by both
    ]:
        yield "decode_download", dl

    # 2. End-to-end archive verification (RSA-2048 SPKI + SHA-256 + signing-keys validation)
    keys_ok = copy.deepcopy(fixture["signing_keys_response"])
    eval_in_keys = copy.deepcopy(keys_ok["keys"][0])
    eval_in_keys["key_id"] = "old-eval-key"
    eval_in_keys["purpose"] = "EVAL_PLUGIN_RELEASE_ARCHIVE_SIGNING"
    keys_ok["keys"].append(eval_in_keys)
    scoped_eval = copy.deepcopy(eval_in_keys)
    scoped_eval["key_id"] = "scoped-eval-key"
    keys_ok["eval_keys"] = [scoped_eval]
    keys_ok_json = json.dumps(keys_ok)

    # Valid marketplace release
    yield "verify_live", {
        "download": {"signing": fixture["signing"]},
        "archive_base64": archive_b64,
        "scope": "marketplace",
        "headers": auth,
        "status": 200,
        "keys_body": keys_ok_json,
    }

    # Valid scoped eval release
    eval_signing = copy.deepcopy(fixture["signing"])
    eval_signing["key_id"] = "scoped-eval-key"
    yield "verify_live", {
        "download": {"signing": eval_signing},
        "archive_base64": archive_b64,
        "scope": "eval",
        "headers": auth,
        "status": 200,
        "keys_body": keys_ok_json,
    }

    # Eval key in legacy `keys` list -> UnsupportedKeyPurpose
    old_eval_signing = copy.deepcopy(fixture["signing"])
    old_eval_signing["key_id"] = "old-eval-key"
    yield "verify_live", {
        "download": {"signing": old_eval_signing},
        "archive_base64": archive_b64,
        "scope": "marketplace",
        "headers": auth,
        "status": 200,
        "keys_body": keys_ok_json,
    }

    # Tampered archive -> DigestMismatch
    yield "verify_live", {
        "download": {"signing": fixture["signing"]},
        "archive_base64": tampered_b64,
        "scope": "marketplace",
        "headers": auth,
        "status": 200,
        "keys_body": "",
    }

    # Recomputed sha256 + original sig -> SignatureMismatch
    recomputed_signing = copy.deepcopy(fixture["signing"])
    recomputed_signing["sha256"] = tampered_sha256
    yield "verify_live", {
        "download": {"signing": recomputed_signing},
        "archive_base64": tampered_b64,
        "scope": "marketplace",
        "headers": auth,
        "status": 200,
        "keys_body": keys_ok_json,
    }

    # Absent / null / malformed signing metadata
    for dl in [{}, {"signing": None}, {"signing": {}}, {"signing": True}, {"signing": "abc"}]:
        yield "verify_live", {
            "download": dl,
            "archive_base64": archive_b64,
            "scope": "marketplace",
            "headers": auth,
            "status": 200,
            "keys_body": "",
        }

    # Malformed signing fields & unsupported algorithm
    for field, val in [
        ("sha256", "A" * 64),
        ("sha256", "abcd"),
        ("signature", "not base64"),
        ("signature", ""),
        ("key_id", ""),
        ("algorithm", "RSA_PSS_SHA256"),
    ]:
        s = copy.deepcopy(fixture["signing"])
        s[field] = val
        yield "verify_live", {
            "download": {"signing": s},
            "archive_base64": archive_b64,
            "scope": "marketplace",
            "headers": auth,
            "status": 200,
            "keys_body": "",
        }

    # Redirected key fetch -> SigningKeysUnavailable
    yield "verify_live", {
        "download": {"signing": fixture["signing"]},
        "archive_base64": archive_b64,
        "scope": "marketplace",
        "headers": auth,
        "status": 307,
        "redirect_to": json.dumps(fixture["signing_keys_response"]),
        "keys_body": "",
    }

    # HTTP 403 / 503 -> SigningKeysUnavailable
    for code in (403, 503):
        yield "verify_live", {
            "download": {"signing": fixture["signing"]},
            "archive_base64": archive_b64,
            "scope": "marketplace",
            "headers": auth,
            "status": code,
            "keys_body": "",
        }

    # Unknown key_id -> UnknownSigningKey
    unknown_s = copy.deepcopy(fixture["signing"])
    unknown_s["key_id"] = "missing-key"
    yield "verify_live", {
        "download": {"signing": unknown_s},
        "archive_base64": archive_b64,
        "scope": "marketplace",
        "headers": auth,
        "status": 200,
        "keys_body": keys_ok_json,
    }

    # Bad key purpose / algorithm / SPKI material
    for field, val in [
        ("purpose", "OTHER_PURPOSE"),
        ("algorithm", "RSA_PSS_SHA256"),
        ("public_key_spki_der_base64", "invalid"),
        ("public_key_spki_der_base64", base64.b64encode(b"\x30\x03\x02\x01\x00").decode("ascii")),
    ]:
        k = copy.deepcopy(fixture["signing_keys_response"])
        k["keys"][0][field] = val
        yield "verify_live", {
            "download": {"signing": fixture["signing"]},
            "archive_base64": archive_b64,
            "scope": "marketplace",
            "headers": auth,
            "status": 200,
            "keys_body": json.dumps(k),
        }

    # Invalid key response shapes (empty keys, duplicate key_id, negative TTL, malformed JSON)
    dup_resp = copy.deepcopy(fixture["signing_keys_response"])
    dup_eval = copy.deepcopy(dup_resp["keys"][0])
    dup_eval["purpose"] = "EVAL_PLUGIN_RELEASE_ARCHIVE_SIGNING"
    dup_resp["eval_keys"] = [dup_eval]
    for bad_body in [
        json.dumps({"keys": [], "cache_ttl_seconds": 600}),
        json.dumps(dup_resp),
        json.dumps({"keys": fixture["signing_keys_response"]["keys"], "cache_ttl_seconds": -1}),
        "not json",
    ]:
        yield "verify_live", {
            "download": {"signing": fixture["signing"]},
            "archive_base64": archive_b64,
            "scope": "marketplace",
            "headers": auth,
            "status": 200,
            "keys_body": bad_body,
        }

    # 3. PluginInstallTelemetry constructors & serialization
    for t in [
        {"kind": "installed", "verification": "verified", "scope": "marketplace"},
        {"kind": "installed", "verification": "not_required", "scope": None},
        {"kind": "missing_download_url", "reason": "unsigned_blocked", "release_id": "rel_1"},
        {"kind": "missing_download_url", "reason": None, "release_id": None},
        {"kind": "archive_failed", "failure": "signature_mismatch", "release_id": "rel_2"},
        {"kind": "archive_failed", "failure": "digest_mismatch", "release_id": None},
        {"kind": "remote_plugin_id", "requested": "req-id", "catalog": "cat-id"},
        {"kind": "remote_plugin_id", "requested": "req-id", "catalog": None},
    ]:
        yield "install_telemetry", t

    # 4. All enum labels & error display strings
    yield "failure_labels", {}


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_plugin_archive_verification").exists() and caps_for("codex_plugin_archive_verification") != "[]":
        return build_consumer(
            stage,
            compiler,
            "plugin_archive_verification_consumer.blood.in",
            "codex_plugin_archive_verification",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_cm_pav"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace("members: [", 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package {\n'
        '    name: "consumer"\n'
        '    entry: "consumer.main"\n'
        '    deps: [\n'
        '        Dep { name: "codex_plugin_archive_verification", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    ]\n'
        '    caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio]\n'
        '}\n'
    )
    shutil.copyfile(
        Path(__file__).parent / "plugin_archive_verification_consumer.blood.in",
        stage / "main.blood",
    )
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    rows = list(dict.fromkeys(op + " " + compact(data) for op, data in cases(root)))
    with tempfile.TemporaryDirectory(prefix="pav-parity-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_rust_oracle(
            root,
            ["codex-plugin-archive-verification", "codex-http-client"],
            Path(__file__).resolve().with_name("plugin_archive_verification_oracle.rs"),
            oracle,
            extra=("base64", "http", "serde", "serde_json", "tokio"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.defpath)
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:8]:
                print(f"{row[:200]}\nRust:  {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"plugin_archive_verification: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"plugin_archive_verification: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
