# /// script
# requires-python = ">=3.10"
# dependencies = ["tiktoken==0.14.0"]
# ///
"""Count local auto-next prompts and offline CIB request text, excluding API framing."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import tiktoken

encoding = tiktoken.get_encoding("o200k_base")


def tokens(text):
    return len(encoding.encode_ordinary(text))


def rust_prompts(root):
    widget = root / "tui/src/chatwidget.rs"
    source = widget.read_text()
    start = source.index("const AUTO_NEXT_STEPS_TEMPLATES:")
    code = source[start : source.index("];", start) + 2]
    src = widget.with_suffix("")
    auto = (src / "auto_next.rs").read_text()
    start = auto.index("fn local_steps_prompt(")
    code += "\n" + auto[start : auto.index("\n}", start) + 2]
    code += "\nmod strategies {\n" + (src / "idea_prompts.rs").read_text() + "\n}\n"
    code += r"""
fn main() {
    for (phase, count) in [(1,8),(2,6),(3,4)] {
        for i in 0..count { println!("{}",strategies::idea_prompt(phase,i)); }
    }
    for attempt in 1..=strategies::recovery_limit() {
        for i in 0..3 { println!("{}",strategies::recovery_prompt(attempt,i)); }
    }
    for i in 0..AUTO_NEXT_STEPS_TEMPLATES.len() { println!("{}",local_steps_prompt(i,false)); }
    println!("{}",local_steps_prompt(0,true));
}"""
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "prompts"
        subprocess.run(
            ["rustc", "--edition=2024", "-Adead_code", "-", "-o", binary],
            input=code,
            text=True,
            check=True,
        )
        prompts = subprocess.check_output([binary], text=True).splitlines()
    if (
        len(prompts) != 39
        or len(set(prompts)) != 39
        or any("[auto-next-stop]" not in s for s in prompts)
    ):
        raise ValueError("Expected 39 distinct prompts with stop markers")
    if any("[priorities-verified]" not in p for p in prompts[14:18] + prompts[30:]):
        raise ValueError("Missing verification control marker")
    return prompts


def replay(model, binary, prompts):
    # Local fake transport only. Never use a real key or production conversation.
    with tempfile.TemporaryDirectory() as tmp:
        stub = Path(tmp) / "curl"
        stub.write_text("""#!/usr/bin/env python3
import json,sys
data=json.load(sys.stdin)
history=data["input"]
with open("requests.jsonl","a") as out:
    print(json.dumps(history),file=out)
n=sum(item["role"]=="assistant" for item in history)
if data["model"]=="loop":
    result="Waiting "+str(n)
else:
    result=["initial","ranked A B","A finished","B open","B finished","verified [priorities-verified]","done [auto-next-stop]"][n]
print(json.dumps({"output":[{"type":"message","content":[{"type":"output_text","text":result}]}]}))
""")
        stub.chmod(0o700)
        subprocess.run(
            [binary, "chat", "--auto-next-idea", "--auto-next-limit", "8", "-m", model],
            env={
                "PATH": tmp + os.pathsep + str(Path(sys.executable).parent),
                "OPENAI_API_KEY": "offline-test",
            },
            input="work\n/quit\n",
            cwd=tmp,
            text=True,
            check=True,
            timeout=30,
            capture_output=True,
        )
        requests = [
            json.loads(line)
            for line in (Path(tmp) / "requests.jsonl").read_text().splitlines()
        ]
    if len(requests) != (6 if model == "loop" else 7):
        raise ValueError("Unexpected continuation count")
    for request in requests[1:]:
        msg = request[-1]["content"]
        if not any(msg.endswith(p) for p in prompts[:30]):
            raise ValueError("CIB scheduler differs from Rust. Regenerate and rebuild.")
    return {
        "new_user_text": [tokens(r[-1]["content"]) for r in requests],
        "all_input_text": [sum(tokens(m["content"]) for m in r) for r in requests],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("codex_rs", type=Path)
    parser.add_argument("--binary", type=Path, default=Path("cib"))
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if local prompt token budgets are exceeded",
    )
    args = parser.parse_args()
    prompts = rust_prompts(args.codex_rs)
    result = {
        "encoding": encoding.name,
        "tiktoken": tiktoken.__version__,
        "rust": {},
        "blood": {},
    }
    for name, start, end in [
        ("rank", 0, 8),
        ("execute", 8, 14),
        ("verify", 14, 18),
        ("recover", 18, 30),
        ("steps", 30, 39),
    ]:
        result["rust"][name] = [tokens(p) for p in prompts[start:end]]
    for model in ["cycle", "loop"]:
        result["blood"][model] = replay(model, args.binary.resolve(), prompts)
    print(json.dumps(result, indent=2))
    if args.check:
        counts = [n for group in result["rust"].values() for n in group]
        budgets = {
            "longest Rust prompt": (max(counts), 68),
            "all Rust prompts": (sum(counts), 2270),
            "CIB priority cycle": (
                sum(result["blood"]["cycle"]["all_input_text"]),
                1700,
            ),
            "CIB recovery": (sum(result["blood"]["loop"]["all_input_text"]), 1250),
        }
        failures = []
        for label, (used, limit) in budgets.items():
            print(f"{label}  {used}/{limit} tokens", file=sys.stderr)
            if used > limit:
                failures.append(label)
        if failures:
            raise SystemExit("Exceeded token budgets for " + ", ".join(failures))


if __name__ == "__main__":
    main()
