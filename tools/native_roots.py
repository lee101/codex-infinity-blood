"""Exercise the shared root store in a separate process with isolated trust inputs."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import HTTP_DIR

source, blood = sys.argv[1:]
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    shutil.copytree(HTTP_DIR, stage / HTTP_DIR, ignore=shutil.ignore_patterns("*_tests.blood"))
    for filename in ("workspace.blood", "package.lock"):
        shutil.copyfile(filename, stage / filename)
    dep = next(line for line in Path("package.blood").read_text().splitlines()
               if 'name: "codex_http_client"' in line)
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main", deps: [' + dep + '] }\n'
    )
    (stage / "main.blood").write_text(r"""namespace probe

pub fn main() needs { std.sys.Env, std.sys.Fs, std.sys.TlsRoots, std.sys.Stdio } fails { std.sys.IoError, std.tasks.Cancelled } {
    let loader = codex_http_client.native_roots.NativeRootsLoader.new<codex_http_client.native_roots.RootStore>()
    defer codex_http_client.native_roots.NativeRootsLoader.close(move loader)
    let roots = codex_http_client.native_roots.system(loader)?
    defer std.sync.Shared.release(move roots)
    let n = roots.with { store => store.anchors.len() }
    let errors = roots.with { store => store.errors }
    std.sys.Stdio.write_out("$n $errors\n")?
}
""")
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    cert = (Path(source) / "http-client/tests/fixtures/test-ca.pem").read_bytes()
    bundle = stage / "bundle.pem"
    bundle.write_bytes(cert)
    directory = stage / "roots"
    directory.mkdir()
    (directory / "cert.pem").write_bytes(cert)
    (directory / "nested").mkdir()
    other = stage / "other"
    other.mkdir()
    (other / "duplicate").write_bytes(cert)
    env = {k:v for k,v in os.environ.items() if k not in {"SSL_CERT_FILE","SSL_CERT_DIR"}}

    def read(**overrides):
        data = subprocess.check_output([stage / "probe"], env={**env, **overrides}, cwd=stage, timeout=20)
        return tuple(map(int, data.split()))

    assert read(SSL_CERT_FILE=str(bundle)) == (1, 0)
    assert read(SSL_CERT_DIR=str(directory)) == (1, 0)
    dirs = os.pathsep.join([str(directory), str(other)])
    assert read(SSL_CERT_FILE=str(bundle), SSL_CERT_DIR=dirs) == (1, 0)
    assert read(SSL_CERT_FILE="")[0] == 0
    assert read(SSL_CERT_DIR="")[0] == 0
    assert read(SSL_CERT_FILE="missing", SSL_CERT_DIR=dirs) == (1, 1)
    bundle.write_bytes(b"-----BEGIN CERTIFICATE-----\n%%%\n-----END CERTIFICATE-----\n" + cert)
    assert read(SSL_CERT_FILE=str(bundle)) == (1, 1)
    count, skipped = read()
    print(f"7 isolated trust inputs passed. Platform read returned {count} anchors and {skipped} diagnostics.")
