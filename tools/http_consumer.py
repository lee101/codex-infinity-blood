"""Compile the HTTP package with no CLI sources, C adapters or other Codex crates."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import HTTP_DIR

with tempfile.TemporaryDirectory() as folder:
    stage = Path(folder)
    shutil.copytree(HTTP_DIR, stage / HTTP_DIR, ignore=shutil.ignore_patterns("*_tests.blood"))
    for filename in ("workspace.blood", "package.lock"):
        shutil.copyfile(filename, stage / filename)
    dep = next(line for line in Path("package.blood").read_text().splitlines()
               if 'name: "codex_http_client"' in line)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [' + dep + '] }\n'
    )
    (stage / "main.blood").write_text("""namespace consumer

pub fn main() -> u8 {
    if !codex_http_client.hosts.is_allowed_chatgpt_host("chatgpt.com") { return 1 }
    if codex_http_client.hosts.is_allowed_chatgpt_host("fakechatgpt.com") { return 2 }
    if !codex_http_client.redirect.is_redirect(307) { return 3 }
    if codex_http_client.redirect.is_redirect(304) { return 4 }
    if !codex_http_client.cookies.is_allowed_cloudflare_cookie_name("__cf_bm") { return 5 }
    if codex_http_client.cookies.is_allowed_cloudflare_cookie_name("session") { return 6 }
    0
}
""")
    subprocess.run([sys.argv[1], "build", "-o", "consumer"], cwd=stage, check=True)
    subprocess.run([stage / "consumer"], cwd=stage, check=True)
