"""Compare codex-execpolicy Starlark parsing, evaluation, JSON formatting, amendments, and sandbox migration against Rust."""

from native_parity import verify


def cases():
    # 1. Basic prefix rules, justifications, decisions, compact & pretty JSON
    for pretty in (False, True):
        yield "parse_check", [
            [("basic.rules", 'prefix_rule(pattern = ["git", "status"])')],
            ["git", "status"],
            False,
            "allow",
            pretty,
        ]
        yield "parse_check", [
            [("forbid.rules", 'prefix_rule(pattern = ["rm"], decision = "forbidden", justification = "destructive command")')],
            ["rm", "-rf", "/tmp/data"],
            False,
            "allow",
            pretty,
        ]
        yield "parse_check", [
            [("empty.rules", "# only comments\n")],
            ["python3", "script.py"],
            False,
            "prompt",
            pretty,
        ]

    # 2. Multi-file parsing, strictest decision, first-token & tail aliases
    yield "parse_check", [
        [
            ("first.rules", 'prefix_rule(pattern = ["git"], decision = "prompt")'),
            ("second.rules", 'prefix_rule(pattern = ["git", "commit"], decision = "forbidden")'),
        ],
        ["git", "commit", "-m", "hi"],
        False,
        "allow",
        False,
    ]
    yield "parse_check", [
        [("alias.rules", 'prefix_rule(pattern = [["bash", "sh"], ["-c", "-l"]])')],
        ["sh", "-l", "echo", "hi"],
        False,
        "prompt",
        False,
    ]
    yield "parse_check", [
        [("tail.rules", 'prefix_rule(pattern = ["npm", ["i", "install"], ["--legacy-peer-deps", "--no-save"]])')],
        ["npm", "install", "--no-save", "leftpad"],
        False,
        "prompt",
        True,
    ]

    # 3. Network rules & host_executable resolution
    yield "parse_check", [
        [(
            "net.rules",
            '\n'.join([
                'network_rule(host = "google.com", protocol = "http", decision = "allow")',
                'network_rule(host = "api.github.com", protocol = "https", decision = "allow")',
                'network_rule(host = "blocked.example.com", protocol = "https", decision = "deny")',
                'network_rule(host = "prompt-only.example.com", protocol = "https", decision = "prompt")',
            ]),
        )],
        ["curl", "https://api.github.com"],
        False,
        "prompt",
        False,
    ]
    for resolve in (False, True):
        for prog in ("/usr/bin/git", "/opt/homebrew/bin/git"):
            yield "parse_check", [
                [(
                    "host.rules",
                    'prefix_rule(pattern = ["git", "status"], decision = "prompt",\n'
                    '    match = [["/usr/bin/git", "status"]],\n'
                    '    not_match = [["/opt/homebrew/bin/git", "status"]])\n'
                    'host_executable(name = "git", paths = ["/usr/bin/git", "/usr/bin/git"])\n',
                )],
                [prog, "status"],
                resolve,
                "allow",
                False,
            ]
    # Explicit empty host_executable allowlist
    yield "parse_check", [
        [("empty_host.rules", 'prefix_rule(pattern = ["git"], decision = "prompt")\nhost_executable(name = "git", paths = [])')],
        ["/usr/bin/git", "status"],
        True,
        "allow",
        False,
    ]
    # Last host_executable definition wins across files
    yield "parse_check", [
        [
            ("shared.rules", 'host_executable(name = "git", paths = ["/usr/bin/git"])'),
            ("user.rules", 'host_executable(name = "git", paths = ["/opt/homebrew/bin/git"])\nprefix_rule(pattern = ["git"], decision = "prompt")'),
        ],
        ["/opt/homebrew/bin/git", "status"],
        True,
        "allow",
        False,
    ]
    # Exact path match takes precedence over basename fallback
    yield "parse_check", [
        [(
            "exact.rules",
            'prefix_rule(pattern = ["/usr/bin/git"], decision = "allow")\n'
            'prefix_rule(pattern = ["git"], decision = "prompt")\n'
            'host_executable(name = "git", paths = ["/usr/bin/git"])\n',
        )],
        ["/usr/bin/git", "status"],
        True,
        "prompt",
        False,
    ]

    # 4. Canonical matching + Unicode escapes + Starlark expressions/f-strings/loops/defs
    yield "parse_check", [
        [(
            "unicode.rules",
            'prefix_rule(pattern=[["Tool", "bash"], "Run", ["ONE", "two", "set"]], canonical_matching=True,\n'
            '    match=["TOOL rUn Two extra", "bA\u017fh RUN one", "bash run \u017fet"],\n'
            '    not_match=["TOOL run three", "tool runner two"])\n'
            'prefix_rule(pattern=["stra\u00dfe"], canonical_matching=True, match=["STRASSE"], not_match=["STRAS SE"])\n'
            'prefix_rule(pattern=["\u03b1\\u0345\\u0301"], canonical_matching=True, match=["\u03ac\u03b9"], not_match=["\u03b1\u03af"])\n',
        )],
        ["TOOL", "rUn", "Two", "extra"],
        False,
        "prompt",
        False,
    ]
    yield "parse_check", [
        [(
            "starlark.rules",
            'DECISIONS = {"ok": "allow", "no": "forbidden"}\n'
            'def add_git(sub):\n'
            '    prefix_rule(pattern=["git", sub], decision=DECISIONS["ok"], justification=f"allow git {sub}", match=[f"git {sub} --stat"])\n'
            'for s in ["status", "diff", "log"]:\n'
            '    add_git(s)\n'
            'safe = [t for t in ["cat", "head", "rm"] if t != "rm"]\n'
            'prefix_rule(pattern=[safe], decision="allow")\n',
        )],
        ["git", "diff", "--stat"],
        False,
        "prompt",
        False,
    ]

    # 5. Parse and validation errors (exact error kind + 1-based start line/col)
    for ident, bad_src in [
        ("empty_just.rules", 'prefix_rule(pattern = ["ls"], decision = "prompt", justification = "   ")'),
        ("empty_pat.rules", 'prefix_rule(pattern = [])'),
        ("empty_alt.rules", 'prefix_rule(pattern = [[]])'),
        ("bad_dec.rules", 'prefix_rule(pattern = ["ls"], decision = "deny")'),
        ("wildcard_net.rules", 'network_rule(host = "*", protocol = "http", decision = "allow")'),
        ("rel_host.rules", 'host_executable(name = "git", paths = ["git"])'),
        ("sep_host.rules", 'host_executable(name = "/usr/bin/git", paths = ["/usr/bin/git"])'),
        ("base_host.rules", 'host_executable(name = "git", paths = ["/usr/bin/rg"])'),
        ("bad_shlex.rules", 'prefix_rule(pattern = ["git"], match = ["git \\"unterminated"])'),
        ("empty_ex.rules", 'prefix_rule(pattern = ["git"], match = [""])'),
        ("miss_match.rules", '\n\nprefix_rule(pattern = ["git"], match = ["ls -la"])\n'),
        ("hit_not_match.rules", '\nprefix_rule(pattern = ["git"], not_match = ["git status"])\n'),
    ]:
        yield "parse_check", [[(ident, bad_src)], ["git"], False, "prompt", False]

    # 6. Multi-command evaluation
    yield "parse_multi", [
        'prefix_rule(pattern = ["git"], decision = "prompt")\nprefix_rule(pattern = ["git", "commit"], decision = "forbidden")\n',
        [["git", "status"], ["git", "commit", "-m", "hi"]],
        False,
    ]

    # 7. Amendments (prefix & network rules, dedupe, newline insertion, error strings)
    yield "amend_prefix", [None, [["echo", "Hello, world!"], ["echo", "Hello, world!"]]]
    yield "amend_prefix", ['prefix_rule(pattern=["ls"], decision="allow")', [["echo", "hi"]]]
    yield "amend_prefix", ['prefix_rule(pattern=["ls"], decision="allow")\n', [["pwd"]]]
    yield "amend_prefix", [None, [[]]]
    yield "amend_network", [
        None,
        [
            ["Api.GitHub.com", "https", "allow", "Allow https_connect access to api.github.com"],
            ["Api.GitHub.com", "https", "allow", "Allow https_connect access to api.github.com"],
            ["blocked.example.com", "http", "forbidden", None],
        ],
    ]
    yield "amend_network", [None, [["*.example.com", "https", "allow", None]]]
    yield "amend_network", [None, [["api.github.com", "https", "prompt-user", None]]]
    yield "amend_network", [None, [["api.github.com", "https", "allow", "   "]]]

    # 8. Sandbox migration (strips banned allow rules once, writes v1 marker, no-op on rerun, missing file ok)
    banned = [["cmd.exe", "/k"], ["git"], ["pwsh", "-ec"], ["pwsh", "-f"]]
    seed_mig = (
        'prefix_rule(pattern=["git"], decision="allow")\n'
        'prefix_rule(pattern=["git"], decision="prompt")\n'
        'prefix_rule(pattern=["git"], decision="deny")\n'
        'prefix_rule(pattern=["git", "status"], decision="allow")\n'
        'prefix_rule(pattern=["CMD.EXE", "/K"], decision="allow")\n'
        'prefix_rule(pattern=["PWSH", "-EC"], decision="allow")\n'
        'prefix_rule(pattern=["PwSh", "-F"], decision="allow")\n'
        'network_rule(host="api.github.com", protocol="https", decision="allow")\n'
    )
    yield "migrate", [seed_mig, banned, 'prefix_rule(pattern=["git"], decision="allow")\n']
    yield "migrate", [None, banned, None]
    yield "migrate", ['prefix_rule(pattern=["ls"], decision="allow")\n', banned, None]

    # 9. Requirements preservation with parsed policies
    managed_src = 'prefix_rule(pattern = ["git", ["push", "send-pack"]], canonical_matching=True, decision = "forbidden")'
    for extra_prefix, extra_dec in [
        (["/usr/bin/git", "status"], "allow"),
        (["/usr/bin/git"], "allow"),
        (["/usr/bin/git", "send-pack", "origin"], "allow"),
        (["/usr/bin/git", "PU\u017fH"], "allow"),
        (["/usr/bin/git", "push"], "forbidden"),
    ]:
        yield "requirements", [managed_src, "", extra_prefix, extra_dec]
    for insensitive in ("True", "False"):
        overlay_src = f'prefix_rule(pattern=["/usr/bin/git", ["push", "send-pack"]], canonical_matching={insensitive}, decision="forbidden")'
        yield "requirements", [managed_src, overlay_src, ["/usr/bin/git"], "allow"]


if __name__ == "__main__":
    verify(
        "codex_execpolicy",
        "codex-execpolicy",
        cases(),
        direct=("codex_execpolicy_rules", "codex_utils_absolute_path"),
        extra=("codex-execpolicy-rules", "codex-utils-absolute-path", "tokio"),
    )
