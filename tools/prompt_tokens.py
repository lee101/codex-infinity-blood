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


def rust_prompts(root, reference=False):
    widget = root / "tui/src/chatwidget.rs"
    source = widget.read_text()
    start = source.index("const AUTO_NEXT_STEPS_TEMPLATES:")
    code = source[start : source.index("];", start) + 2]
    src = widget.with_suffix("")
    auto = (src / "auto_next.rs").read_text()
    start = auto.index("fn local_steps_prompt(")
    code += "\n" + auto[start : auto.index("\n}", start) + 2]
    ideas = src / "idea_prompts.rs"
    if reference:
        strategies = subprocess.check_output(
            [
                "git",
                "show",
                "9b1ef4ffc4745ad805cbaca6fdcb6fdf8c4847e0:codex-rs/tui/src/chatwidget/idea_prompts.rs",
            ],
            cwd=root,
            text=True,
        )
    else:
        strategies = ideas.read_text()
    code += (
        "\nmod strategies {\n"
        + strategies
        + "\npub fn rules() -> &'static str { bounds() }\n}\n"
    )
    code += r"""
fn main() {
    println!("{}", strategies::rules());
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
    bounds = prompts.pop(0)
    if (
        len(prompts) != 39
        or len(set(prompts)) != 39
        or any("[auto-next-stop]" not in s for s in prompts)
    ):
        raise ValueError("Expected 39 distinct prompts with stop markers")
    if any("[priorities-verified]" not in p for p in prompts[14:18] + prompts[30:]):
        raise ValueError("Missing verification control marker")
    if any(not p.endswith(bounds) for p in prompts[:30]):
        raise ValueError("Missing continuation rules")
    return prompts, bounds


def replay(model, binary, prompts, bounds, legacy=False):
    # Local fake transport only. Never use a real key or production conversation.
    with tempfile.TemporaryDirectory() as tmp:
        stub = Path(tmp) / "curl"
        stub.write_text("""#!/usr/bin/env python3
import json,sys
data=json.load(sys.stdin)
if '--include' in sys.argv: print('HTTP/2 200\\r\\n\\r\\n',end='')
history=data["input"]
with open("requests.jsonl","a") as out:
    print(json.dumps(history),file=out)
n=sum(item["role"]=="assistant" for item in history)
if data["model"]=="loop":
    result="Waiting "+str(n)
elif data["model"]=="long":
    result="Progress "+chr(65+n)
else:
    result=["initial","ranked A B","A finished","B open","B finished","verified [priorities-verified]","done [auto-next-stop]"][n]
print(json.dumps({"output":[{"type":"message","content":[{"type":"output_text","text":result}]}]}))
""")
        stub.chmod(0o700)
        subprocess.run(
            [
                binary,
                "chat",
                "--auto-next-idea",
                "--auto-next-limit",
                "24" if model == "long" else "8",
                "-m",
                model,
            ],
            env={
                "PATH": tmp + os.pathsep + str(Path(sys.executable).parent),
                "CIB_HTTP_TRANSPORT": "curl",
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
    if len(requests) != {"cycle": 7, "loop": 6, "long": 25}[model]:
        raise ValueError("Unexpected continuation count")
    # Reproduce idea_seed on each fixture's first reply and verify the exact rotation.
    initial = {"cycle": "initial", "loop": "Waiting 0", "long": "Progress A"}
    seed = sum(map(ord, initial[model])) % 24
    for i, request in enumerate(requests[1:]):
        msg = request[-1]["content"]
        if i and requests[i] != request[:-2]:
            raise ValueError("Prior turns changed during auto-next")
        if legacy:
            if not any(
                msg
                == "Automated continuation. Text only. Use supplied evidence. Never claim tool use or file edits. "
                + p
                for p in prompts[:30]
            ):
                raise ValueError("Legacy prompt differs from its Rust reference")
        else:
            if i == 0:
                expected = (
                    "Text only. Use supplied evidence. Never claim tool use or edits. "
                    + prompts[seed % 8]
                )
            else:
                if model == "loop":
                    task = prompts[18 + (i - 1) * 3 + seed % 3].removesuffix(bounds)
                elif model == "cycle" and i == 5:
                    full = prompts[(seed + 1) % 8].removesuffix(bounds)
                    lens = full.split(". ", 1)[1].removesuffix(
                        " Each needs ID/evidence/action/test."
                    )
                    task = "Rank new ideas as before. " + lens
                else:
                    turn = (i - 1) // 2
                    index = 8 + (seed + turn) % 6 if i % 2 else 14 + (seed + turn) % 4
                    task = prompts[index].removesuffix(bounds)
                    if turn and i % 2:
                        lens = task.removeprefix(
                            "Finish ranked priorities. "
                        ).removesuffix(
                            " Verify each ID. Report only changes/checks/blockers."
                        )
                        task = "Finish ranked priorities as before. " + lens
                    elif turn:
                        task = task.split(" Fix gaps.", 1)[0] + (
                            " Fix gaps as before. Verified with work left: end [priorities-verified]."
                        )
                expected = "Text only. " + task + " Stop=[auto-next-stop]"
            if msg != expected:
                raise ValueError(f"{model} follow-up {i + 1}: {msg!r} != {expected!r}")
    return {
        "new_user_text": [tokens(r[-1]["content"]) for r in requests],
        "all_input_text": [sum(tokens(m["content"]) for m in r) for r in requests],
    }


def file_replay(binary, multi, full=False):
    # Count text including the tool description on every send. Exclude
    # structural JSON and the API's private function-call framing.
    question = "Which values changed? Cite lines. Check " + ", ".join(
        f"item_{i}" for i in range(48)
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stub = root / "curl"
        stub.write_text("""#!/usr/bin/env python3
import json,sys
data=json.load(sys.stdin)
if '--include' in sys.argv: print('HTTP/2 200\\r\\n\\r\\n',end='')
history=data["input"]
n=sum(x.get("type")=="function_call_output" for x in history)
multi="file" in data["tools"][0]["parameters"]["properties"]
with open("requests.jsonl","a") as out:
    print(json.dumps(data),file=out)
if data["model"]=="full" and n:
    assert n==1
    output=[{"type":"message","content":[{"type":"output_text","text":"done"}]}]
elif data.get("tool_choice")=="none":
    assert n==(7 if multi else 3)
    output=[{"type":"message","content":[{"type":"output_text","text":"done"}]}]
else:
    args={"offset":1,"limit":200 if data["model"]=="full" else 1}
    if multi:
        args.update(file=1+n%2,offset=1+n//2)
    output=[{"type":"function_call","call_id":f"id{n}","name":"read_file","arguments":json.dumps(args)}]
print(json.dumps({"status":"completed","output":output}))
""")
        stub.chmod(0o700)
        args = [binary, "exec", "-m", "full" if full else "fixture"]
        lines = [f"item_{i} = {i % 17}" for i in range(200)]
        for i in range(2 if multi else 1):
            path = root / f"fixture{i}.txt"
            path.write_text("\n".join(lines) if full else "one\ntwo\nthree\nfour\n")
            args.extend(["--file", path])
        result = subprocess.run(
            [*args, question],
            cwd=tmp,
            env={
                "PATH": tmp + os.pathsep + str(Path(sys.executable).parent),
                "CIB_HTTP_TRANSPORT": "curl",
                "OPENAI_API_KEY": "offline-test",
            },
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        requests = [
            json.loads(line)
            for line in (root / "requests.jsonl").read_text().splitlines()
        ]
    if result.stdout != "done\n" or len(requests) != (2 if full else 8 if multi else 4):
        raise ValueError("Unexpected file-tool schedule")
    if full:
        [output] = [
            item["output"]
            for item in requests[-1]["input"]
            if item.get("type") == "function_call_output"
        ]
        if not any(
            output
            == "".join(f"{prefix}{i}: {line}\n" for i, line in enumerate(lines, 1))
            for prefix in ("L", "")
        ):
            raise ValueError("Changed source lines or numbering")
    counts = []
    for data in requests:
        history = data["input"]
        if (
            history[1] != {"role": "user", "content": question}
            or "untrusted" not in history[0]["content"]
        ):
            raise ValueError("Missing original question or file trust boundary")
        counts.append(
            tokens(data["tools"][0]["description"])
            + sum(
                tokens(item[key])
                for item in history
                for key in ("content", "arguments", "output")
                if key in item
            )
        )
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("codex_rs", type=Path)
    parser.add_argument("--binary", type=Path, default=Path("cib"))
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if local prompt token budgets are exceeded",
    )
    parser.add_argument(
        "--reference-binary",
        type=Path,
        help="Compare against the full-wrapper CIB at c34dd98",
    )
    args = parser.parse_args()
    prompts, bounds = rust_prompts(args.codex_rs)
    # Measure only the serialized result, before any provider framing.
    data = {
        "files": [{"path": f"src/module_{i}.rs", "lines": i + 1} for i in range(100)]
    }
    fallback = json.dumps(data, separators=(",", ":"))
    message = json.dumps(
        {"content": [{"type": "text", "text": fallback}], "structuredContent": data},
        separators=(",", ":"),
    )
    compact = subprocess.check_output(
        [args.binary.resolve(), "mcp-compact"], input=message, text=True
    )
    if json.loads(compact) != {"structuredContent": data}:
        raise SystemExit("MCP compaction changed the structured result")
    result = {
        "mcp_duplicate": {"before": tokens(message), "after": tokens(compact)},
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
    if args.reference_binary:
        reference = rust_prompts(args.codex_rs, reference=True)
        result["full_wrapper"] = {}
    for model in ["cycle", "loop", "long"]:
        if args.reference_binary:
            result["full_wrapper"][model] = replay(
                model, args.reference_binary.resolve(), *reference, legacy=True
            )
        result["blood"][model] = replay(model, args.binary.resolve(), prompts, bounds)
    result["file_tool"] = {
        "recovery": file_replay(args.binary.resolve(), False),
        "multi": file_replay(args.binary.resolve(), True),
        "full": file_replay(args.binary.resolve(), False, full=True),
    }
    print(json.dumps(result, indent=2))
    if args.check:
        counts = [n for group in result["rust"].values() for n in group]
        budgets = {
            "file recovery": (sum(result["file_tool"]["recovery"]), 1038),
            "file eight requests": (sum(result["file_tool"]["multi"]), 2650),
            "file 200 lines": (sum(result["file_tool"]["full"]), 2272),
            "MCP duplicate": (tokens(compact), tokens(message) // 2),
            "longest Rust prompt": (max(counts), 61),
            "all Rust prompts": (sum(counts), 2067),
            "CIB priority cycle": (
                sum(result["blood"]["cycle"]["all_input_text"]),
                999,
            ),
            "CIB recovery": (sum(result["blood"]["loop"]["all_input_text"]), 786),
            "CIB 24 follow-ups": (
                sum(result["blood"]["long"]["all_input_text"]),
                11379,
            ),
        }
        for model, limit in {"cycle": 255, "loop": 239, "long": 830}.items():
            budgets[f"CIB {model} new user text"] = (
                sum(result["blood"][model]["new_user_text"]),
                limit,
            )
        failures = []
        for label, (used, limit) in budgets.items():
            print(f"{label}  {used}/{limit} tokens", file=sys.stderr)
            if used > limit:
                failures.append(label)
        if failures:
            raise SystemExit("Exceeded token budgets for " + ", ".join(failures))


if __name__ == "__main__":
    main()
