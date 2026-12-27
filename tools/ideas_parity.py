"""Check the generated scheduler and every strategy against the original Rust."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
source = Path(root) / "tui/src/chatwidget/idea_prompts.rs"
translated = subprocess.check_output(
    [compiler, "module", source, "codex_infinity_blood.ideas"]
)
if translated != Path("ideas.blood").read_bytes():
    raise SystemExit("Stale ideas.blood. Run make generate first.")
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text(
        'Package { name: "codex_infinity_blood", version: "0.1.0", caps: [] }\n'
    )
    (stage / "ideas.blood").write_bytes(translated)
    cases = []
    for phase, count in enumerate([8, 6, 4], 1):
        cases.extend(f"idea_prompt({phase}, {i})" for i in range(count))
    for attempt in range(1, 5):
        cases.extend(f"recovery_prompt({attempt}, {i})" for i in range(3))
    cases.append("recovery_limit()")
    for reply in [
        "",
        "Still open",
        "猫🦀",
        "A" * 512 + "B",
        "Done [priorities-verified] ",
        "[auto-next-stop]",
    ]:
        literal = json.dumps(reply, ensure_ascii=False)
        cases.extend([f"idea_seed({literal})", f"stop_requested({literal})"])
        cases.extend(f"next_phase({phase}, {literal})" for phase in range(4))
    rust = source.read_text() + "\nfn main() {\n"
    for case in cases:
        rust += 'println!("{}", ' + case + ");\n"
    (stage / "ref.rs").write_text(rust + "}\n")
    subprocess.run(
        ["rustc", "--edition=2024", "ref.rs", "-o", "reference"], cwd=stage, check=True
    )
    outputs = subprocess.check_output([stage / "reference"], text=True).splitlines()
    if len(set(outputs[:30])) != 30:
        raise SystemExit("Duplicate discovery, execution, review or recovery strategy")
    lengths = [len(line.encode()) for line in outputs[:30]]
    if max(lengths) > 480 or any("[auto-next-stop]" not in line for line in outputs[:30]):
        raise SystemExit("Prompt over 480 bytes or missing the stop instruction")
    print(f"30 scheduler prompts: {sum(lengths)} bytes, maximum {max(lengths)}")
    checks = [
        "namespace codex_infinity_blood.ideas",
        'test "auto next strategy parity" {',
    ]
    for i, (case, result) in enumerate(zip(cases, outputs, strict=True)):
        wanted = json.dumps(result, ensure_ascii=False) if i < 30 else result
        checks.append(f"    assert {case} == {wanted}")
    (stage / "checks.blood").write_text("\n".join(checks) + "\n}\n")
    for action in ["check", "test"]:
        subprocess.run([blood, action], cwd=stage, check=True)
    print(f"{len(cases)} Rust/Blood scheduler comparisons, 30 distinct strategies")
