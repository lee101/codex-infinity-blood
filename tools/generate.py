"""Only replace generated.blood after the entire manifest succeeds."""

import pathlib
import subprocess
import sys
import tempfile

out = pathlib.Path("generated.blood")
with tempfile.TemporaryDirectory(dir=".") as stage:
    tmp = pathlib.Path(stage) / out.name
    module = "utils/string/src/truncate.rs"
    selection = pathlib.Path(stage) / "selected.tsv"
    rows = pathlib.Path("port.tsv").read_text().splitlines()
    selection.write_text("\n".join(r for r in rows if not r.startswith(module + "\t")))
    with tmp.open("w") as sink:
        subprocess.run(
            [sys.argv[2], "port", sys.argv[1], selection, "codex_infinity_blood"],
            stdout=sink,
            check=True,
        )
        subprocess.run(
            [
                sys.argv[2],
                "module",
                pathlib.Path(sys.argv[1]) / module,
                "codex_infinity_blood.utils_string_src_truncate",
            ],
            stdout=sink,
            check=True,
        )
    elapsed = pathlib.Path(stage) / "elapsed.blood"
    with elapsed.open("w") as sink:
        subprocess.run(
            [
                sys.argv[2],
                "module",
                pathlib.Path(sys.argv[1]) / "utils/elapsed/src/lib.rs",
                "codex_infinity_blood.elapsed",
            ],
            stdout=sink,
            check=True,
        )
    routes = pathlib.Path(stage) / "routes.blood"
    with routes.open("w") as sink:
        for source, name in [
            ("login/src/auth/api_key.rs", "api_key"),
            ("ollama/src/url.rs", "ollama"),
            ("http-client/src/chatgpt_hosts.rs", "hosts"),
            ("apply-patch/src/seek_sequence.rs", "patch"),
            ("utils/cli/src/legacy_fields.rs", "legacy"),
            ("utils/plugins/src/mcp_connector.rs", "connector"),
        ]:
            subprocess.run(
                [
                    sys.argv[2],
                    "module",
                    pathlib.Path(sys.argv[1]) / source,
                    "codex_infinity_blood." + name,
                ],
                stdout=sink,
                check=True,
            )
    routes.replace("routes.blood")
    elapsed.replace("elapsed.blood")
    tmp.replace(out)
