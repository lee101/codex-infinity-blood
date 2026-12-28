"""Exercise the header helper in a separate consumer, optionally against Rust."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def oracle(root, stage):
    build = subprocess.check_output([
        "cargo", "build", "-j2", "--offline", "--locked", "--message-format=json",
        "-p", "codex-http-headers-helper",
    ], cwd=root, text=True)
    artifacts = {}
    for msg in map(json.loads, build.splitlines()):
        name = msg.get("target", {}).get("name")
        if name in ("tokio", "codex_http_headers_helper"):
            [artifacts[name]] = [Path(p) for p in msg["filenames"] if p.endswith(".rlib")]
    source = stage / "reference.rs"
    source.write_text(r"""
use codex_http_headers_helper as helper;
fn main() {
    let args:Vec<_> = std::env::args().collect();
    let mut cmd = if args.len()==3 {
        let mut c = helper::executable_command("/bin/cat");
        c.current_dir(&args[2]).arg("headers.json");
        c
    } else { helper::shell_command(&args[1]) };
    cmd.env_clear().env("HEADER_NAME", "X-Tag");
    let runtime=tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    match runtime.block_on(helper::run(cmd)) {
        Ok(h) => {
            assert!(h.values().all(|v| v.is_sensitive()));
            if let Some(v)=h.get("X-Tag") { assert!(v=="ok"); }
            println!("ok {}", h.len());
        },
        Err(e) => {
            assert!(!e.to_string().contains("fixture-value"));
            std::process::exit(1);
        }
    }
}
""")
    exe = stage / "reference"
    subprocess.run([
        "rustc", "--edition=2024", source, "-L", f"dependency={artifacts['tokio'].parent}",
        *[arg for k, v in artifacts.items() for arg in ("--extern", f"{k}={v}")], "-o", exe,
    ], cwd=root, check=True)
    return exe


def stopped(pid):
    for _ in range(30):
        state = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True)
        if state.returncode == 1 or state.stdout.strip().startswith("Z"):
            return
        time.sleep(0.05)
    raise AssertionError("helper descendant survived")


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp).resolve()
    for name in ("codex_utils_process", "codex_http_headers_helper"):
        dep = Path("crates", name)
        shutil.copytree(dep, stage / dep)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile("tools/headers_consumer.blood.in", stage / "main.blood")
    (stage / "package.blood").write_text(
        'Package { name:"consumer", entry:"consumer.main", '
        'deps:[Dep { name:"codex_http_headers_helper", caps:[] }] }\n'
    )
    probe = stage / "probe"
    subprocess.run([shutil.which(sys.argv[1]), "build", "-o", probe], cwd=stage, check=True)
    binaries = [probe]
    if len(sys.argv) > 2 and sys.argv[2] != "--deadline":
        binaries.append(oracle(Path(sys.argv[2]).resolve(), stage))
    data = stage / "headers.json"
    marker = stage / "descendant"
    cases = []

    def check(cmd, want, *args, child=False, cancel=False):
        for binary in ([probe] if cancel else binaries):
            marker.unlink(missing_ok=True)
            start = time.monotonic()
            result = subprocess.run([binary, cmd, *args], cwd=stage, capture_output=True,
                                    timeout=14, text=True, env={"PATH": "/usr/bin:/bin"})
            elapsed = time.monotonic() - start
            if child:
                stopped(int(marker.read_text()))
            assert "fixture-value" not in result.stdout + result.stderr
            assert result.stderr == ""
            failed = want.startswith("HelperError.")
            assert result.returncode == int(failed), (want, result.returncode)
            expected = "" if failed and binary != probe else want
            assert result.stdout.strip() == expected, (want, result.stdout[:48])
            if cancel or want == "HelperError.ExcessOutput":
                assert elapsed < 4
            if want == "HelperError.TimedOut":
                assert 9.5 <= elapsed <= 13
        cases.append(want)

    check('printf \'{"%s":"ok"}\' "$HEADER_NAME"; echo fixture-value >&2; cat', "ok 1")
    check("printf '{'; sleep 0.15; printf '}'", "ok 0")
    check("printf '{}'; exec 1>&-; sleep 0.15; exit 7", "HelperError.Exit")
    for raw, want in [
        (b'{"Authorization":"fixture-value","X-Tag":"ok"}', "ok 2"),
        ('{"X":"猫"}'.encode(), "ok 1"),
        (b'{"X":"a","x":"b"}', "HelperError.Duplicate"),
        (b'{"X":"a","X":"b"}', "HelperError.Duplicate"),
        (br'{"X":"a","\u0058":"b"}', "HelperError.Duplicate"),
        (b'{"bad name":"fixture-value"}', "HelperError.InvalidName"),
        (br'{"Authorization":"fixture-value\r\nX: bad"}', "HelperError.InvalidValue"),
        (b'{"x":"fixture-value","b":4}', "HelperError.InvalidJson"),
        (b'{"x":"fixture-value"} {}', "HelperError.InvalidJson"),
        (b"\xff", "HelperError.NonUtf8"),
        (b"{}" + b" " * 65534, "ok 0"),
        (b"{}" + b" " * 65535, "HelperError.ExcessOutput"),
    ]:
        data.write_bytes(raw)
        check("", want, stage)
    spawn = "sleep 20 >/dev/null & echo $! >descendant; "
    check(spawn + "printf '{}'", "ok 0", child=True)
    check(spawn + "exit 5", "HelperError.Exit", child=True)
    check(spawn + "yes a", "HelperError.ExcessOutput", child=True)
    check(spawn + "wait", "", "cancel", child=True, cancel=True)
    if len(binaries) > 1 or "--deadline" in sys.argv:
        check(spawn + "sleep 1; printf '{}'; exec 1>&-; wait", "HelperError.TimedOut", child=True)
        check("sleep 20 & echo $! >descendant; printf '{}'", "HelperError.TimedOut", child=True)
    print(f"{len(cases)} header helper checks passed; Rust comparison: {len(binaries) > 1}")
