"""Compare the generated LRU with the original Rust crate inside and outside Tokio."""

import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

root, compiler, blood = sys.argv[1:]
source = Path(root).resolve() / "utils/cache/src"
ns = "codex_utils_cache"
package = Path("crates", ns)
fresh = subprocess.check_output([compiler, "package", root, "codex-utils-cache", ns])
if fresh != (package / "lib.blood").read_bytes():
    raise SystemExit("Stale cache package")

rust = r"""
use codex_utils_cache::{BlockingLruCache, sha1_digest};
fn run() {
    for cap in [1,2,7,32] {
        let c = BlockingLruCache::<u64,u64>::try_with_capacity(cap).unwrap();
        let mut x = 87u64;
        for i in 0..4096 {
            x = (x * 48271) % 2147483647;
            let k = (x / 32) % (cap as u64 + 4);
            let result = match x % 32 {
                0 => {c.clear();None},
                1 => c.with_mut(|l|l.pop_lru().map(|(_,v)|v)),
                2 => c.blocking_lock().map(|l|l.len() as u64),
                3..=6 => c.remove(&k),
                7..=12 => c.get(&k),
                13..=16 => Some(c.get_or_insert_with(k,||i)),
                17..=21 => c.get_or_try_insert_with(k,||if i%2==0 {Ok(i)} else {Err(())}).ok(),
                22 => c.with_mut(|l|l.get_mut(&k).map(|v|{*v+=1;*v})),
                _ => c.insert(k,i),
            };
            print!("{}", result.unwrap_or(99999));
            c.with_mut(|l| for (key,value) in l.iter() { print!(" {key}:{value}"); });
            println!();
        }
    }
}
fn main() {
    for n in [0usize,1,20,55,56,63,64,65,1024,4096] {
        let input: Vec<_>=(0..n).map(|i| i as u8).collect();
        for b in sha1_digest(&input) { print!("{b:02x}"); }
        println!();
    }
    run();
    tokio::runtime::Builder::new_multi_thread().worker_threads(2).build().unwrap().block_on(async {run()});
}
"""
driver = r"""
namespace probe
priv fn run(rt: codex_utils_cache.Runtime) needs { std.sys.Stdio } fails { std.sys.IoError } {
    let sizes: Vec<u64> = [1,2,7,32]
    for cap in sizes {
        let c = codex_utils_cache.BlockingLruCache.new<u64,u64>(cap)
        defer codex_utils_cache.BlockingLruCache.close(move c)
        let x: u64 = 87
        for i in 0..4096u64 {
            x = (x * 48271) % 2147483647
            let k = (x / 32) % (cap + 4)
            let op = x % 32
            let result: Option<u64> = .None
            if op == 0 { c.clear(rt) }
            else if op == 1 {
                result = c.with_mut(rt) { (mut lru: codex_utils_cache.LruCache<u64,u64>) -> Option<u64> =>
                    if lru.pop_lru() is .Some(pair) { return .Some(pair.1) }
                    .None
                }
            } else if op == 2 { result = c.blocking_lock(rt) { mut lru => lru.len() } }
            else if op <= 6 { result = c.remove(rt,k) }
            else if op <= 12 { result = c.get(rt,k) }
            else if op <= 16 { result = .Some(c.get_or_insert_with(rt,k) { => i }) }
            else if op <= 21 {
                let v: Result<u64,u64> = c.get_or_try_insert_with(rt,k) { =>
                    if i%2 == 0 { .Ok(i) } else { .Err(0) }
                }
                if v is .Ok(value) { result = .Some(value) }
            } else if op == 22 {
                result = c.with_mut(rt) { mut lru => lru.get_mut(k) { mut v => v += 1; v } }
            } else { result = c.insert(rt,k,i) }
            let line = "${result ?? 99999}"
            c.with_mut(rt) { mut lru =>
                lru.for_each { key, value => line.push(" $key:$value") }
            }
            std.sys.Stdio.write_out("$line\n")?
        }
    }
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let sizes: Vec<u64> = [0,1,20,55,56,63,64,65,1024,4096]
    for n in sizes {
        let data = Vec.new<u8>()
        for i in 0..n { data.push((i % 256).to_u8()) }
        let digest = codex_utils_cache.sha1_digest(data)
        std.sys.Stdio.write_out("${std.enc.hex_str(digest)}\n")?
    }
    run(.Outside)?
    run(.Active)?
}
"""
packages = tomllib.loads((Path(root) / "Cargo.lock").read_text())["package"]


def version(name, prefix):
    [v] = [
        p["version"]
        for p in packages
        if p["name"] == name and p["version"].startswith(prefix)
    ]
    return v


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    shutil.copytree(source, stage / "src")
    (stage / "src/main.rs").write_text(rust)
    (stage / "Cargo.toml").write_text(f"""[package]
name="codex-utils-cache"
version="0.0.0"
edition="2024"
[dependencies]
lru="={version("lru", "0.18.")}"
sha1="={version("sha1", "0.10.")}"
tokio={{version="={version("tokio", "1.")}",features=["sync","rt","rt-multi-thread","macros"]}}
""")
    shutil.copytree(package, stage / package)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    (stage / "package.blood").write_text(
        'Package { name: "probe", version: "0.1.0", entry: "probe.main", deps: [Dep { name: "codex_utils_cache", caps: [] }] }\n'
    )
    (stage / "main.blood").write_text(driver)
    subprocess.run([blood, "build", "--release", "-o", "probe"], cwd=stage, check=True)
    actual = subprocess.check_output(
        [stage / "probe"], cwd=stage, timeout=30
    ).splitlines()
    subprocess.run(
        ["cargo", "test", "--offline", "--quiet", "--lib"],
        cwd=stage,
        check=True,
        timeout=120,
    )
    expected = subprocess.check_output(
        ["cargo", "run", "--offline", "--quiet"], cwd=stage, timeout=120
    ).splitlines()
    if len(expected) != 32778:
        raise SystemExit("Incomplete Rust trace")
    for row, (left, right) in enumerate(zip(expected, actual, strict=True)):
        if left != right:
            raise SystemExit(f"Mismatch at row {row}: Rust {left!r}, Blood {right!r}")
    print("32768 cache transitions and 10 content digests matched Rust")
