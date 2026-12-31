"""Exercise both stores against separate on-disk databases with the real migration."""

import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from uuid import UUID

from agent_graph_oracle import compile_oracle


def consumer(stage, blood):
    crate = Path("crates/codex_agent_graph_store")
    shutil.copytree(crate, stage / crate, ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile(
        Path(__file__).with_name("agent_graph_consumer.blood.in"), stage / "main.blood"
    )
    (stage / "package.blood").write_text(
        'Package { name:"graph_probe", entry:"graph_probe.main", '
        'deps:[Dep { name:"codex_agent_graph_store", caps:[] }] }\n'
    )
    subprocess.run([blood, "build", "-o", "graph"], cwd=stage, check=True, timeout=120)
    return stage / "graph"


def run(binary, db, ops):
    return subprocess.check_output(
        [binary, db], text=True, input="\n".join(ops) + "\n", timeout=90
    ).splitlines()


def rows(db):
    with closing(sqlite3.connect(db)) as con:
        return con.execute(
            "SELECT * FROM thread_spawn_edges ORDER BY child_thread_id"
        ).fetchall()


def compare(root, stage, rust, blood):
    schema = (root / "state/migrations/0021_thread_spawn_edges.sql").read_text()
    databases = [stage / f"{name} %?#' test.db" for name in ("Rust", "Blood")]
    for db in databases:
        with closing(sqlite3.connect(db)) as con:
            con.executescript(schema)
    count = 0

    def check(ops, want=None):
        nonlocal count
        expected = run(rust, databases[0], ops)
        actual = run(blood, databases[1], ops)
        if want is not None and expected != want:
            raise AssertionError((ops, expected, want))
        for i, (op, a, b) in enumerate(zip(ops, expected, actual, strict=True)):
            if a != b or (want is None and a == "internal"):
                raise AssertionError((count + i, op, a, b))
        if rows(databases[0]) != rows(databases[1]):
            raise AssertionError("persisted edges differ")
        count += len(ops)

    ids = [str(UUID(int=i + 1)) for i in range(24)]
    a, b, c, d, e = ids[:5]
    check([f"set {e} closed", f"children {a} all"], ["ok", ""])
    check(
        [
            f"upsert {a} {c} closed",
            f"upsert {a} {b} open",
            f"upsert {b} {e} open",
            f"upsert {c} {d} open",
        ],
        ["ok"] * 4,
    )
    # A fresh process reads each store. The second level must sort globally,
    # and an open grandchild behind a closed edge must not be traversed.
    check(
        [
            f"children {a} all",
            f"descendants {a} all",
            f"descendants {a} open",
            f"descendants {a} closed",
        ],
        [f"{b},{c}", f"{b},{c},{d},{e}", f"{b},{e}", c],
    )
    check(
        [
            f"upsert {b} {d} closed",
            f"children {c} all",
            f"children {b} closed",
            f"set {d} open",
            f"descendants {a} open",
        ],
        ["ok", "", d, "ok", f"{b},{d},{e}"],
    )

    rng = random.Random(60)
    for _ in range(5):
        ops = []
        for _ in range(16):
            child = rng.randrange(1, len(ids))
            parent = rng.randrange(child)  # acyclic even across reparenting
            status = rng.choice(["open", "closed"])
            if rng.randrange(4):
                ops.append(f"upsert {ids[parent]} {ids[child]} {status}")
            else:
                ops.append(f"set {ids[child]} {status}")
        for node in [a, b, c, rng.choice(ids)]:
            for scope in ["children", "descendants"]:
                for mode in ["open", "closed", "all"]:
                    ops.append(f"{scope} {node} {mode}")
        check(ops)

    def seed(child):
        for db in databases:
            with closing(sqlite3.connect(db)) as con, con:
                con.execute("DELETE FROM thread_spawn_edges")
                con.execute(
                    "INSERT INTO thread_spawn_edges VALUES (?,?,?)",
                    (a, child, "future"),
                )

    value = UUID("abcdef01-0000-0000-0000-000000000002")
    for text in [value.hex, value.urn, "{" + str(value) + "}", str(value).upper()]:
        seed(text)
        check([f"children {a} all", f"descendants {a} open"], [str(value), ""])
    for text in ["", "not-a-uuid", value.urn.upper(), f"{b}\n{c}"]:
        seed(text)
        check([f"children {a} all", f"descendants {a} all"], ["internal", "internal"])
    for db in databases:
        with closing(sqlite3.connect(db)) as con:
            con.execute("DROP TABLE thread_spawn_edges")
    check_ops = [
        f"upsert {a} {b} open",
        f"set {b} open",
        f"children {a} all",
        f"descendants {a} all",
    ]
    for binary, db in zip([rust, blood], databases, strict=True):
        if run(binary, db, check_ops) != ["internal"] * 4:
            raise AssertionError("missing schema should report internal errors")
    count += len(check_ops)

    # Rust uses UNION ALL without cycle protection. Only probe the Blood guard.
    db = databases[1]
    with closing(sqlite3.connect(db)) as con:
        con.executescript(schema)
    if run(
        blood,
        db,
        [f"upsert {a} {b} open", f"upsert {b} {a} open", f"descendants {a} all"],
    ) != ["ok", "ok", "internal"]:
        raise AssertionError("cycle guard failed")
    missing = stage / "missing.db"
    if run(blood, missing, [f"children {a} all"]) != ["internal"] or missing.exists():
        raise AssertionError("read created a missing database")
    print(
        f"Matched {count} Rust SQLite operations, persisted rows, and two Blood-only guards"
    )


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        compare(root, stage, compile_oracle(stage, root), consumer(stage, sys.argv[2]))
