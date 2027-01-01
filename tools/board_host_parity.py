"""Compare the original host's backend selection and notification code offline."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def oracle(root, stage):
    host = (root / "agent-message-board-host/src/lib.rs").read_text()
    types = (root / "message-board/src/types.rs").read_text()
    connection = (root / "message-board/src/local/connection.rs").read_text()
    start = connection.index(
        "pub fn same_board(", connection.index("impl LocalBoardConnection")
    )
    membership = connection[start : connection.index("\n    }", start) + 6]
    start = host.index("let in_memory = config.multi_agent_v2")
    selection = host[start : host.index("Some((", start)]
    start = host.index("    fn notify(", host.index("impl MessageBoardHost"))
    notify = host[start : host.index("\n}", start)]
    start = types.index("pub fn notification_text(", types.index("impl PostPreview"))
    notice = types[start : types.index("\n}", start)]
    source = (TOOLS / "board_host_oracle.rs").read_text()
    for name, body in (
        ("SELECTION", selection),
        ("NOTIFY", notify),
        ("TEXT", notice),
        ("SAME_BOARD", membership),
    ):
        source = source.replace(f"// INSERT_{name}", body)
    (stage / "oracle.rs").write_text(source)
    subprocess.run(["rustc", "--edition=2024", "oracle.rs"], cwd=stage, check=True)
    result = subprocess.check_output([stage / "oracle"], cwd=stage, text=True)
    rows = iter(result.splitlines())
    members = [json.loads(next(rows)) for _ in range(16)]
    backends = []
    for _ in range(128):
        name = next(rows)
        backends.append(".None" if name == "None" else f".Some(.{name})")
    notices = []
    routes = []
    for _ in range(5):
        notices.append(next(rows).replace("\\n", "\n"))
        routes.append(next(rows))
    routes.extend(rows)
    if len(routes) != 160:
        raise ValueError("unexpected oracle output")
    return members, backends, notices, routes


def main(root, blood):
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        members, backends, notices, routes = oracle(root, stage)
        package = stage / "board"
        shutil.copytree(TOOLS.parent / "crates/codex_agent_message_board_host", package)
        checks = (TOOLS / "board_host_parity.blood.in").read_text()
        checks = checks.replace("@MEMBERS@", json.dumps(members))
        checks = checks.replace("@BACKENDS@", ",".join(backends))
        checks = checks.replace("@TEXT@", json.dumps(notices, ensure_ascii=False))
        checks = checks.replace("@ROUTES@", json.dumps(routes))
        (package / "parity.blood").write_text(checks)
        subprocess.run([blood, "test"], cwd=package, check=True)
        print(
            "Matched 16 membership cases, 128 board configurations, 5 previews and 160 notification decisions"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
