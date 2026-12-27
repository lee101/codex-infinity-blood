# /// script
# requires-python = ">=3.10"
# dependencies = ["tiktoken==0.14.0"]
# ///
"""Render identical generator fixtures in Rust and Blood, counting each message separately."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from prompt_tokens import encoding, tiktoken, tokens

BASE = "4ec2de16db526d43d6f3487590b404b21714dd7d"
CASES = [
    ("Steps", False, "1. Reproduce a user-visible bug.\n2. Verify an untested path."),
    ("Steps", True, "1. Reproduce a user-visible bug.\n2. Verify an untested path."),
    ("Idea", False, "1. Trace a common user input to its first wrong result."),
    (
        "Goal",
        False,
        "1. Identify the highest-value follow-up after fixing fast travel.",
    ),
]
TRANSCRIPT = "user: Fix fast travel in 猫 village.\nassistant: Added a route.\ntool: test failed at map.rs:42"
CWD = "/tmp/game"


def measure(root, blood, baseline):
    src = (root / "core/src/auto_next_prompt.rs").read_text()
    code = src[
        src.index("pub enum AutoNextMode") : src.index("#[derive(Debug, Deserialize)]")
    ]
    code += src[
        src.index("fn generator_instructions(") : src.index("/// Generate a contextual")
    ]
    if baseline:
        old = subprocess.check_output(
            ["git", "show", BASE + ":codex-rs/core/src/auto_next_prompt.rs"],
            cwd=root,
            text=True,
        )
        code += old[
            old.index("const INSTRUCTIONS:") : old.index("#[derive(Clone, Copy")
        ]
        body = old[old.index("    let mode_label") : old.index("    let auth_manager")]
        body = body.replace("config.cwd.display().to_string()", "cwd")
        code += (
            """
fn original(mode: AutoNextMode, review_prompt: bool, cwd: &str, examples_joined: &str, recent_context: String) -> String {
"""
            + body
            + "user_message\n}\n"
        )
    code += "fn main(){\n"
    program = "namespace fixture\npub fn main() {\n"
    labels = []
    for mode, review, examples in CASES:
        for transcript in ["", TRANSCRIPT]:
            labels.append(
                mode.lower()
                + ("_review" if review else "")
                + ("_history" if transcript else "_empty")
            )
            flag = str(review).lower()
            args = ", ".join(
                json.dumps(s, ensure_ascii=False) for s in [CWD, examples, transcript]
            )
            if baseline:
                code += f'print!("{{}}\\0{{}}\\0", INSTRUCTIONS, original(AutoNextMode::{mode}, {flag}, {args}.to_owned()));\n'
            else:
                code += f'print!("{{}}\\0{{}}\\0", generator_instructions(AutoNextMode::{mode}, {flag}), generator_input({args}));\n'
            program += f"    assert fixture.gen.generator_instructions(.V{mode}, {flag}) == @expected@\n"
            program += f"    assert fixture.gen.generator_input({args}) == @expected@\n"
    with tempfile.TemporaryDirectory() as d:
        stage = Path(d)
        subprocess.run(
            ["rustc", "--edition=2024", "-Adead_code", "-", "-o", stage / "ref"],
            input=code + "}",
            text=True,
            check=True,
        )
        values = subprocess.check_output([stage / "ref"], text=True).split("\0")
        if values.pop() or len(values) != 2 * len(labels):
            raise ValueError("Unexpected renderer output")
        if not baseline:
            for value in values:
                program = program.replace(
                    "@expected@", json.dumps(value, ensure_ascii=False), 1
                )
            (stage / "package.blood").write_text(
                'Package { name: "fixture", version: "0.1.0", entry: "fixture.main" }\n'
            )
            (stage / "main.blood").write_text(program + "}\n")
            (stage / "gen.blood").write_text(
                Path("continuation.blood")
                .read_text()
                .replace("codex_infinity_blood.continuation", "fixture.gen")
            )
            subprocess.run(
                [blood, "build", "-o", "verify"],
                cwd=stage,
                stdout=sys.stderr,
                check=True,
            )
            subprocess.run([stage / "verify"], check=True)
    return {
        label: tokens(a) + tokens(b)
        for label, a, b in zip(labels, values[::2], values[1::2], strict=True)
    }


root, blood, action = sys.argv[1:]
record = Path("benchmarks/generator-tokens.json")
current = measure(Path(root), blood, False)
if action == "--record":
    report = {
        "baseline": BASE,
        "encoding": encoding.name,
        "tiktoken": tiktoken.__version__,
        "before": measure(Path(root), blood, True),
        "after": current,
    }
    record.write_text(json.dumps(report, indent=2) + "\n")
elif action == "--check":
    budgets = json.loads(record.read_text())["after"]
    for key, count in current.items():
        print(f"{key}  {count}/{budgets[key]} tokens")
        if count > budgets[key]:
            raise SystemExit("Generator token budget exceeded")
else:
    raise SystemExit("Use --record or --check")
