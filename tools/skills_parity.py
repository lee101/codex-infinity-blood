"""Compare codex-skills against Rust codex-skills across bundled install, YAML parsing, mentions, and selection."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import caps_for
from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def cases(root: Path, stage: Path):
    # 1. Bundled system skills install + exact marker fingerprint + 58 file sizes!
    inst_dir = stage / "install_home"
    inst_dir.mkdir(exist_ok=True)
    yield ("install_system", {"home": str(inst_dir)})

    # 2. Frontmatter parsing (including every bundled SKILL.md + synthetic edge cases)
    samples_root = root / "skills" / "src" / "assets" / "samples"
    for skill_md in sorted(samples_root.rglob("SKILL.md")):
        yield (
            "parse_frontmatter",
            {"contents": skill_md.read_text(encoding="utf-8"), "default_name": skill_md.parent.name},
        )

    frontmatter_cases = [
        ("---\nname:  deploy  service\ndescription: Build for AWS: ECS\nmetadata:\n  short-description:  Deploy   safely\n---\n", "fallback"),
        ("---\ndescription: Demo skill\n---\n", "demo"),
        ("---\nname: demo\n---\n", "fallback"),
        ("no frontmatter", "fallback"),
        ("---\nname: unclosed\ndescription: oops\n", "fallback"),
        ("---\n---\n", "fallback"),
        ("---\nname: short\ndescription: Short skill\nmetadata:\n  short-description: What's included: builds and tests\n---\n", "fallback"),
        ("---\nname: unknown\ndescription: Unknown fields\nargument-hint: <duration: e.g. 7d, 2w>\ntags: [next,@supabase/ssr]\n---\n", "fallback"),
        ("---\nname: block\ndescription: |-\n  Build for AWS: ECS\nargument-hint: <duration: e.g. 7d>\n---\n", "fallback"),
        ("---\nname: folded\ndescription: >\n  Line one\n  line two\n\n  Paragraph two\n---\n", "fallback"),
        ("---\nname: " + "a" * 65 + "\ndescription: too long name\n---\n", "fallback"),
        ("---\nname: " + "💡" * 64 + "\ndescription: exact 64 emoji name\n---\n", "fallback"),
        ("---\nname: long\ndescription: " + "💡" * 1025 + "\nmetadata:\n  short-description: " + "x" * 1025 + "\n---\n", "fallback"),
        ("---\nname: quoted\ndescription: \"Line1\\nLine2\\t\\\"quoted\\\"\"\n---\n", "fallback"),
    ]
    for contents, default_name in frontmatter_cases:
        yield ("parse_frontmatter", {"contents": contents, "default_name": default_name})

    # 3. openai.yaml metadata + interface resolution (including every bundled openai.yaml!)
    for openai_yaml in sorted(samples_root.rglob("openai.yaml")):
        yield ("parse_metadata", {"contents": openai_yaml.read_text(encoding="utf-8"), "shared": False})

    meta_cases = [
        ("interface:\n  display_name: \"  Demo   Skill  \"\n  short_description: \"  Short  \"\n  icon_small: \"./assets/icon.svg\"\n  icon_large: \"assets/icon-lg.png\"\n  brand_color: \" #123ABC \"\n  default_prompt: \"  Run   demo  \"\n", False),
        ("interface:\n  icon_small: \"../outside.svg\"\n  icon_large: \"icon.png\"\n  brand_color: \"blue\"\n  default_prompt: \"" + "x" * 1025 + "\"\n", False),
        ("interface:\n  icon_small: \"/abs/outside.svg\"\n", False),
        ("interface:\n  icon_small: \"../../assets/shared.svg\"\n  icon_large: \"../../other/outside.svg\"\n", True),
        ("interface:\n  icon_small: \"../../assets/shared.svg\"\n", False),
        ("dependencies:\n  tools:\n    - type: env_var\n      value: OPENAI_API_KEY\n      description: API key\n    - type: \"\"\n      value: BAD\n    - type: mcp\n      value: docs\n      transport: streamable_http\n      url: https://example.com/mcp\n      oauth:\n        callbackPort: 9001\n    - type: mcp\n      value: docs2\n      oauth:\n        callback_port: 9002\n", False),
        ("policy:\n  allow_implicit_invocation: false\n  products:\n    - codex\n    - chatgpt\n", False),
        ("policy:\n  allow_implicit_invocation: true\n  products: [atlas]\n", False),
        ("policy:\n  allow_implicit_invocation: not_a_bool\n", False),
        ("", False),
    ]
    for contents, shared in meta_cases:
        yield ("parse_metadata", {"contents": contents, "shared": shared})

    # 4. Mentions & path helpers
    mention_cases = [
        ("use $alpha and [$beta](/tmp/beta)", "$"),
        ("$before\n\n> Re: Try $tool or [@app](plugin://id)?\n>\n> Next $hidden?\n\n[$first]\n\n> Re: $second?\n\n(app://not-a-link) $after", "$"),
        ("$before\n\n> Re: Try $tool or [@app](plugin://id)?\n>\n> Next $hidden?\n\n[$first]\n\n> Re: $second?\n\n(app://not-a-link) $after", "@"),
        ("> normal $quote\n\nUse [$other] (skill://path)", "$"),
        ("use $PATH and [$HOME](/tmp/skill) and $XDG_CONFIG_HOME and $beta", "$"),
        ("[beta](/tmp/beta) [$beta] /tmp/beta [$beta]()", "$"),
        ("use [$beta]   ( /tmp/beta )", "$"),
        ("use $alpha.skill and $beta_extra and $slack:search", "$"),
        ("use [$my-app](app://slack) and [$my-mcp](mcp://gh) and [$my-plug](plugin://p@1)", "$"),
        ("$" * 64 + " not-a-mention", "$"),
    ]
    for text, sigil in mention_cases:
        yield ("mentions", {"text": text, "sigil": sigil})

    for p in [
        "app://slack",
        "app://",
        "mcp://github",
        "plugin://sample@test",
        "plugin://sample@test?app=com.example.editor",
        "plugin://?app=com.example.editor",
        "skill:///tmp/demo/SKILL.md",
        "/tmp/demo/SKILL.md",
        "C:\\skills\\demo\\skill.md",
        "/tmp/demo/README.md",
    ]:
        yield ("path_helpers", {"path": p})

    # 5. Implicit skill accesses (POSIX & Windows)
    for cmd, workdir in [
        ("python3 -u scripts/fetch_comments.py", "file:///tmp/skill-test"),
        ("python3 -c 'print(1)'", "file:///tmp/skill-test"),
        ("node scripts/tool.js --flag", "file:///tmp/skill-test"),
        ("bash -- scripts/run.sh", "file:///tmp/skill-test"),
        ("cat /tmp/skill-test/SKILL.md | head", "file:///tmp"),
        ("nl -ba /tmp/skill-test/SKILL.md", "file:///tmp"),
        ("Get-Content C:\\skills\\demo\\SKILL.md", "file:///C:/skills"),
        ("get-content -Raw C:\\skills\\demo\\SKILL.md", "file:///C:/skills"),
        ("Get-Content -LiteralPath C:\\skills\\demo\\SKILL.md", "file:///C:/skills"),
        ("gc C:\\skills\\demo\\SKILL.md", "file:///C:/skills"),
        ("type C:\\skills\\demo\\SKILL.md", "file:///C:/skills"),
        ("pwsh.exe -NoProfile scripts\\run.ps1", "file:///C:/skills/demo"),
    ]:
        yield ("implicit_accesses", {"command": cmd, "workdir": workdir})

    for cmd, workdir in [
        ("python3 scripts/fetch_comments.py", "/tmp/skill-test"),
        ("python3 /tmp/skill-test/scripts/fetch_comments.py", "/tmp/other"),
        ("python3 -c 'print(1)'", "/tmp/skill-test"),
        ("cat /tmp/skill-test/SKILL.md | head", "/tmp"),
        ("nl -ba /tmp/skill-test/SKILL.md", "/tmp"),
        ("echo hello", "/tmp"),
    ]:
        yield ("detect_implicit", {"command": cmd, "workdir": workdir})

    # 6. Explicit selection + name counts
    yield (
        "explicit_selection",
        {
            "skills": [
                {"name": "beta-skill", "path": "/tmp/beta/SKILL.md"},
                {"name": "alpha-skill", "path": "/tmp/alpha/SKILL.md"},
            ],
            "disabled": [],
            "discovery": {},
            "inputs": [{"kind": "text", "text": "first $alpha-skill then $beta-skill"}],
            "connectors": {},
        },
    )
    yield (
        "explicit_selection",
        {
            "skills": [
                {"name": "alpha-skill", "path": "/tmp/alpha/SKILL.md"},
                {"name": "beta-skill", "path": "/tmp/beta/SKILL.md"},
            ],
            "disabled": [],
            "discovery": {},
            "inputs": [
                {"kind": "text", "text": "please run $alpha-skill"},
                {"kind": "skill", "name": "beta-skill", "path": "/tmp/beta/SKILL.md"},
            ],
            "connectors": {},
        },
    )
    yield (
        "explicit_selection",
        {
            "skills": [{"name": "linked-skill", "path": "/tmp/shared/linked-skill/SKILL.md"}],
            "disabled": [],
            "discovery": {"/tmp/shared/linked-skill/SKILL.md": "/tmp/project/.agents/skills/linked-skill/SKILL.md"},
            "inputs": [{"kind": "skill", "name": "linked-skill", "path": "/tmp/project/.agents/skills/linked-skill/SKILL.md"}],
            "connectors": {},
        },
    )
    yield (
        "explicit_selection",
        {
            "skills": [{"name": "alpha-skill", "path": "/tmp/alpha/SKILL.md"}],
            "disabled": [],
            "discovery": {},
            "inputs": [
                {"kind": "text", "text": "run $alpha-skill"},
                {"kind": "skill", "name": "alpha-skill", "path": "/tmp/missing/SKILL.md"},
            ],
            "connectors": {},
        },
    )
    yield (
        "explicit_selection",
        {
            "skills": [
                {"name": "demo-skill", "path": "/tmp/alpha/SKILL.md"},
                {"name": "demo-skill", "path": "/tmp/beta/SKILL.md"},
            ],
            "disabled": [],
            "discovery": {},
            "inputs": [{"kind": "text", "text": "use $demo-skill and [$demo-skill](/tmp/beta/SKILL.md)"}],
            "connectors": {},
        },
    )
    yield (
        "explicit_selection",
        {
            "skills": [
                {"name": "demo-skill", "path": "/tmp/alpha/SKILL.md"},
                {"name": "other-skill", "path": "/tmp/other/SKILL.md"},
            ],
            "disabled": ["/tmp/other/SKILL.md"],
            "discovery": {},
            "inputs": [{"kind": "text", "text": "use $demo-skill and $other-skill"}],
            "connectors": {"demo-skill": 1},
        },
    )

    # 7. Policy checks
    for has_policy, allow, prods, rest in [
        (False, None, [], None),
        (True, Some_f := False, [], "codex"),
        (True, True, ["codex"], "codex"),
        (True, None, ["codex"], "chatgpt"),
        (True, None, ["codex"], None),
        (True, None, ["codex", "atlas"], "atlas"),
    ]:
        yield (
            "policy_check",
            {"has_policy": has_policy, "allow": allow, "products": prods, "restriction": rest},
        )


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_skills").exists() and caps_for("codex_skills") != "[]":
        return build_consumer(
            stage,
            compiler,
            "skills_consumer.blood.in",
            "codex_skills",
            "codex_protocol",
            "codex_utils_absolute_path",
            "codex_utils_path_uri",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_sws"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace("members: [", 'members: [".", ')
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_skills", caps: [.Clock, .Env, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_protocol", caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }\n'
        '    Dep { name: "codex_utils_absolute_path", caps: [] }\n'
        '    Dep { name: "codex_utils_path_uri", caps: [] }\n'
        "] }\n"
    )
    shutil.copyfile(Path(__file__).parent / "skills_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="skills-parity-") as path:
        stage = Path(path).resolve()
        rows = [op + " " + compact(data) for op, data in cases(Path(root), stage)]
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-skills"],
            Path(__file__).resolve().with_name("skills_oracle.rs"),
            oracle,
            extra=("codex-protocol", "codex-utils-absolute-path", "codex-utils-path-uri", "serde_json"),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.environ.get("PATH", os.defpath))
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust: {expected[:320]}\nBlood: {result[:320]}", file=sys.stderr)
            raise ValueError(f"skills: {len(failures)} of {size} checks differ")
        accepted = sum(counts.values())
        print(f"skills: {size} Rust comparisons, {accepted} accepted, {size - accepted} rejected")


if __name__ == "__main__":
    main()
