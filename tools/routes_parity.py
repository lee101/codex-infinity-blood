"""Run original Rust helpers on synthetic data. Never read credentials."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(sys.argv[1]).resolve()
names = [
    "",
    " -- ",
    "🔥猫",
    "a_b",
    "A...B",
    "@GitHub PRs!",
    "WiFi 6E",
    "Ælpha-42",
    "a" * 512,
]
keys = re.findall(
    r'"([a-z0-9_.*-]*)"\s*(?=\||=>)',
    (src / "utils/cli/src/legacy_fields.rs").read_text(),
)
assert len(keys) > 100
prompt_examples = re.findall(
    r'let instructions = ("(?:[^"\\]|\\.)*");',
    (src / "prompts/src/update_plan_instructions_tests.rs").read_text(),
)
assert len(prompt_examples) >= 3
cases = [
    (
        "prompts",
        "prompts/src/update_plan_instructions.rs",
        "without_update_plan_instructions",
        [json.loads(v) for v in prompt_examples]
        + [
            "",
            "Keep this line",
            "## Planning\r\nOrdinary planning\r\n",
            "Progress visibility:\n",
            "## Plan tool\nExample\n## Work\n猫",
            "- Use the plan tool here\n\tSkip this\nKeep this.\n",
        ],
    ),
    ("legacy", "utils/cli/src/legacy_fields.rs", "fields", keys + ["unknown.path"]),
    ("connector", "utils/plugins/src/mcp_connector.rs", "sanitize_name", names),
    ("connector", "utils/plugins/src/mcp_connector.rs", "sanitize_slug", names),
    (
        "hosts",
        "http-client/src/chatgpt_hosts.rs",
        "is_allowed_chatgpt_host",
        [
            "",
            "chatgpt.com",
            "a.chatgpt.com",
            "a.b.chatgpt.com",
            "evilchatgpt.com",
            "chatgpt.com.evil",
            "chatgpt.com.",
            "CHATGPT.COM",
            "chat.openai.com",
            "x.chat.openai.com",
            "chatgpt-staging.com",
            "a.chatgpt-staging.com",
        ],
    ),
    (
        "api_key",
        "login/src/auth/api_key.rs",
        "is_fedramp_api_key",
        [
            "",
            "sk-proj-",
            "sk-proj-fedramp-foo",
            "sk-svcacct-fedramp-x",
            " sk-proj-fedramp-",
            "sk-proj-fedramp",
        ],
    ),
    (
        "ollama",
        "ollama/src/url.rs",
        "is_openai_compatible_base_url",
        [
            "",
            "/v1",
            "/v1///",
            "http://localhost:11434/v1",
            "/v11",
            "/v1?foo",
            "/v1/v1",
            "猫/v1/",
        ],
    ),
    (
        "ollama",
        "ollama/src/url.rs",
        "base_url_to_host_root",
        [
            "",
            "/",
            "/v1",
            "/v1///",
            "http://localhost:11434/v1",
            "/v11",
            "/v1?foo",
            "/v1/v1",
            "猫/v1/",
            "http://localhost:11434////",
        ],
    ),
    (
        "terminal",
        "utils/cli/src/terminal_text.rs",
        "sanitize_terminal_text",
        [
            "",
            "hello\t世界\n",
            "a\r\nb",
            "a\x00b",
            "a\x1b[31mred\x1b[0m",
            "\x1b[999",
            "\x9b1;4mhello",
            "a\x1b]8;;url\x07link\x1b]8;;\x1b\\b",
            "\x9d8;;url\x9clink\x9d8;;\x07",
            "\x1b]8;unterminated",
            "a\x1b]0;title\x07b",
            "\x9d0;title\x07",
            "\x1b]8",
            "\x9d8",
            "👩‍💻\x7f\x80猫",
            "\x1b]8;;foo\x1b\\ok",
        ],
    ),
]
mods = {name: file for name, file, _, _ in cases}
mods["headers"] = "http-client/src/openai_headers.rs"
header_names = [
    "CHATGPT_ACCOUNT_ID_HEADER",
    "OPENAI_AGENT_ASSERTION_HEADER",
    "OPENAI_FEDRAMP_HEADER",
    "OPENAI_ORGANIZATION_HEADER",
    "OPENAI_PROJECT_HEADER",
]
program = (
    "".join(
        f"#[path={json.dumps(str(src / file))}] mod {name};\n"
        for name, file in mods.items()
    )
    + "fn main(){\n"
)
for name, _, fn, inputs in cases:
    for val in inputs:
        arg = f"String::from_utf8(vec!{list(val.encode())}).unwrap()"
        arg = arg + ".into()" if name == "terminal" else "&" + arg
        program += f'println!("{{:?}}",{name}::{fn}({arg}).to_string().as_bytes());\n'
for field in [*header_names, "RUNTIME_AUTH_HEADERS"]:
    program += f'println!("{{:?}}",headers::{field});\n'
with tempfile.TemporaryDirectory() as d:
    exe = Path(d) / "reference"
    subprocess.run(
        ["rustc", "--edition=2021", "-o", exe, "-"],
        input=program + "}",
        text=True,
        check=True,
    )
    results = iter(subprocess.check_output([exe], text=True).splitlines())


def literal(s):
    if any((ord(c) < 32 and c not in "\n\r\t") or 127 <= ord(c) < 160 for c in s):
        return (
            '"'
            + "".join("$" + "{std.text.from_scalar(" + str(ord(c)) + ")}" for c in s)
            + '"'
        )
    return json.dumps(s, ensure_ascii=False).replace("$", "$$")


lines = ["namespace codex_infinity_blood"]
for name, _, fn, inputs in cases:
    lines += ["", f'test "Rust parity for {fn}" {{']
    prefix = "" if name == "terminal" else "codex_infinity_blood." + name + "."
    if name == "hosts":
        prefix = "codex_http_client.hosts."
    for val in inputs:
        exp = bytes(json.loads(next(results))).decode()
        if not fn.startswith("is_"):
            exp = literal(exp)
        lines.append(f"    assert {prefix}{fn}({literal(val)}) == {exp}")
    lines += ["}"]
lines += ["", 'test "Rust runtime authorization and resource header tables" {']
for field in header_names:
    expected = literal(json.loads(next(results)))
    lines.append(f"    assert codex_http_client.headers.rust_const_{field}() == {expected}")
headers = json.loads(next(results))
lines.append("    let reserved = codex_http_client.headers.rust_const_RUNTIME_AUTH_HEADERS()")
lines.append(f"    assert reserved.len() == {len(headers)}")
for index, name in enumerate(headers):
    lines.append(f"    assert reserved[{index}] == {literal(name)}")
lines.append("}")
Path("routes_parity.blood").write_text("\n".join(lines) + "\n")
