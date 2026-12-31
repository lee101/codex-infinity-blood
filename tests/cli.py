"""Offline CLI checks. No real agent or API credentials needed."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

binary = Path(__file__).resolve().parents[1] / "cib"


def cli(*args, backend="/nonexistent/cib-test-backend", stdin=""):
    return subprocess.run(
        [binary, *args],
        check=False,
        env={**os.environ, "CIB_CODEX": str(backend)},
        text=True,
        input=stdin,
        capture_output=True,
        timeout=10,
    )


class Cli(unittest.TestCase):
    def test_context_id(self):
        result = cli("context-id", "01937C2B-3D16-78E1-A46D-A1A0C83E4139", "msg", stdin="example")
        self.assertEqual((result.returncode, result.stdout), (0, "msg_1eda3a1c-05ee-56d5-b8f6-7c0532f0caf8\n"))
        self.assertEqual(cli("context-id", "not-a-uuid", "msg").returncode, 2)
        self.assertEqual(cli("context-id").returncode, 2)

    def test_diagnostics(self):
        with subprocess.Popen([binary, "diagnostics"], stdout=subprocess.PIPE) as child:
            out, _ = child.communicate(timeout=10)
            self.assertEqual(child.returncode, 0)
        result = json.loads(out)
        process = result["process"]
        self.assertEqual(process["id"], child.pid)
        if sys.platform in ("darwin", "linux", "win32"):
            self.assertGreater(process["resident_memory_bytes"], 0)
        if sys.platform == "darwin":
            self.assertGreater(process["physical_footprint_bytes"], 0)
        else:
            self.assertIsNone(process.get("physical_footprint_bytes"))
        self.assertEqual(result["gauges"], [{"name": "cib.diagnostics.active", "value": 1}])
        self.assertEqual(cli("diagnostics", "extra").returncode, 2)

    def test_build_info(self):
        legacy = json.loads(cli("build-info", "--from-version", "1.2.3-rc.1").stdout)
        self.assertEqual(
            legacy["info"], {"version": "1.2.3-rc.1", "build_commit": "unknown"}
        )
        self.assertEqual(legacy["display_version"], "v1.2.3-rc.1")
        self.assertIsNone(legacy["build_id"])
        commit = "0123456789abcdef0123456789abcdef01234567"
        target = "aarch64-apple-darwin"
        expected = (
            "sha256:90138d7ee35f3f61cd61eb55e8d64105f856055641af175388b102dffa772594"
        )
        self.assertEqual(
            json.loads(cli("build-info", "--id", commit.upper(), target).stdout),
            expected,
        )
        self.assertIsNone(json.loads(cli("build-info", "--id", "dev", target).stdout))
        self.assertEqual(cli("build-info", "--id").returncode, 2)

    def test_command_visibility(self):
        names = cli("--help").stdout.split("Available through cib agent\n")[1].split()
        self.assertIn("app-server", names)
        self.assertIn("exec", names)
        self.assertNotIn("tcp-tunnel", names)
        self.assertNotIn("git-credential", names)
        self.assertEqual("app" in names, sys.platform in ("darwin", "win32"))
        self.assertEqual(len(names), len(set(names)))

    def test_plan_text(self):
        source = (
            "before\n<proposed_plan>\na\n</proposed_plan>\n"
            "<oai-mem-citation>hidden</oai-mem-citation>after\n"
            "<proposed_plan>\n猫\n</proposed_plan>\n"
        )
        result = cli("plan-text", stdin=source)
        self.assertEqual((result.returncode, result.stdout), (0, "猫\n"))
        self.assertEqual(cli("plan-text", "--visible", stdin=source).stdout, "before\nafter\n")
        self.assertEqual(cli("plan-text", stdin="plain").returncode, 1)
        self.assertEqual(cli("plan-text", stdin="<proposed_plan>").returncode, 0)
        self.assertEqual(cli("plan-text", "--bad").returncode, 2)

    def test_templates(self):
        output = cli("render", "key=a=b", stdin="🧪{{key}}/{{ key }}")
        self.assertEqual((output.returncode, output.stdout), (0, "🧪a=b/a=b"))
        for source, args, error in [
            ("🧪{{", [], "byte 4"),
            ("{{foo}}", ["foo=1", "foo=2"], "more than once"),
            ("{{foo}}", ["bar=1"], "missing a value"),
            ("literal", ["bar=1"], "is not used"),
        ]:
            result = cli("render", *args, stdin=source)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            self.assertIn(error, result.stderr)

    def test_local_plugins(self):
        for key in ("plugin", "acme@a.b", "a..b@market", "a@b@c", "../a@b", "@b"):
            result = cli("plugin-id", "local", key)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
        key = "acme.tools@marketplace-1"
        self.assertEqual(json.loads(cli("plugin-id", "local", key).stdout), key)

    def test_active_plugin_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def active():
                result = cli("plugin-id", "active", root)
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            self.assertIsNone(active())
            (root / "foo bar").mkdir()
            (root / "999.0.0").symlink_to(root)
            (root / "999.0.1").touch()
            self.assertIsNone(active())
            for name in ["1.2.0", "1.10.0-rc.2", "1.10.0-rc.10"]:
                (root / name).mkdir()
            self.assertEqual(active(), "1.10.0-rc.10")
            (root / "1.10.0").mkdir()
            self.assertEqual(active(), "1.10.0")
            (root / "local").mkdir()
            self.assertEqual(active(), "local")

    def test_plugin_manifest_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / ".codex-plugin" / "plugin.json"
            legacy.parent.mkdir()
            legacy.touch()
            main = root / "plugin.json"

            def found():
                result = cli("plugin-id", "manifest", root)
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            main.write_text('{"name":"unrelated"}')
            self.assertEqual(found(), str(legacy))
            main.write_text('{"$schema":"https://agent-plugins.org/schemas/future"}')
            self.assertEqual(found(), str(main))
            main.unlink()
            main.symlink_to(legacy)
            self.assertIsNone(found())

    def test_plugin_metadata_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metadata"
            row = b'[1,"ok"]'
            path.write_bytes(row.ljust(16384))
            self.assertEqual(json.loads(cli("plugin-id", "remote", path).stdout), "ok")
            for data in [row.ljust(16385), row+b"junk", b'[1,"ok",false]',
                         b'{"schema_version":1,"schema_version":1,"remote_plugin_id":"x"}']:
                path.write_bytes(data)
                self.assertEqual(cli("plugin-id", "remote", path).returncode, 1)
            path.unlink()
            os.mkfifo(path)
            self.assertEqual(cli("plugin-id", "remote", path).returncode, 1)

    def test_plugin_identity(self):
        self.assertEqual(json.loads(cli("plugin-id", "local", "a@b").stdout), "a@b")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metadata"
            alias = Path(tmp) / "link"
            alias.symlink_to(path)
            for version, value, valid in [
                (1, "  plugin 🦀  ", True),
                (1, "a" * 1024, True),
                (1, " ", False),
                (1, "猫" * 342, False),
                (2, "other", False),
            ]:
                path.write_text(
                    json.dumps({"schema_version": version, "remote_plugin_id": value})
                )
                result = cli("plugin-id", "remote", path)
                self.assertEqual(result.returncode, 0 if valid else 1)
                if valid:
                    self.assertEqual(json.loads(result.stdout), value.strip())
                    self.assertEqual(cli("plugin-id", "remote", alias).returncode, 1)
            for bad in [b"{}", b"\xff", b" " * 16385]:
                path.write_bytes(bad)
                self.assertEqual(cli("plugin-id", "remote", path).returncode, 1)

    def test_originator(self):
        for key in (
            "codex_work_cca",
            "codex_work_web",
            "codex_work_desktop",
            "codex_work_mobile",
            "chatgpt_cca",
            "orbit_cca",
            "orbit_cca_web",
            "orbit_cca_desktop",
            "orbit_cca_mobile",
            "unknown",
        ):
            expected = key if key != "unknown" else "default"
            self.assertEqual(
                cli("provider", "originator", key).stdout, f"catalog={expected}\n"
            )

    def test_endpoint_report(self):
        for url, kind, general, secure in [
            ("https://eu.api.openai.com/v1", "Supported", True, True),
            ("https://api.openai.com:8443", "Unsupported", True, True),
            ("https://user:secret@api.openai.com/", "Unsupported", False, False),
            ("http://[::1]/v1", "Other", True, False),
            ("http://127.not-loopback.test", "Other", False, False),
            ("https://api.openai.com.example.org", "Other", True, True),
            ("https://xn--a.chatgpt.com", "Other", False, False),
        ]:
            result = cli("provider", "endpoint", url)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(
                json.loads(result.stdout),
                {
                    "destination": kind,
                    "valid_endpoint": general,
                    "valid_https": secure,
                },
            )
            self.assertNotIn("secret", result.stdout + result.stderr)

    def test_oss_model_defaults(self):
        for provider, expected in (("lmstudio", "openai/gpt-oss-20b"), ("ollama", "gpt-oss:20b")):
            result = cli("provider", "default-model", provider)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected + "\n")
        self.assertEqual(cli("provider", "default-model", "other").returncode, 1)

    def test_provider(self):
        self.assertEqual(
            cli("provider", "host", "chatgpt.com.evil").stdout, "chatgpt_host=false\n"
        )
        self.assertEqual(
            cli("provider", "ollama", "http://localhost:11434/v1/").stdout,
            "openai_compatible=true host_root=http://localhost:11434\n",
        )
        result = subprocess.run(
            [binary, "provider", "key-marker"],
            env={"OPENAI_API_KEY": "sk-proj-fedramp-fake"},
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        self.assertEqual((result.stdout, result.stderr), ("fedramp_marker=true\n", ""))

    def test_binary_stream(self):
        data = bytes(range(256)) * 2049
        for n in (0, 1, 2, 9, 65537, 131072, len(data), len(data) + 1, 2**64 - 1):
            result = subprocess.run(
                [binary, "truncate", "stream", str(n)],
                input=data,
                timeout=10,
                check=True,
                capture_output=True,
            )
            expected = data
            if n < len(data):
                marker = f"\n... {len(data) - n} bytes omitted ...\n".encode()
                expected = data[: n // 2] + marker + data[len(data) - (n - n // 2) :]
            self.assertEqual(len(result.stdout), len(expected))
            self.assertTrue(result.stdout == expected)

    def test_fuzzy(self):
        self.assertEqual(
            cli("fuzzy", "is", "İstanbul").stdout, "score=-99 indices=[0,1]\n"
        )
        self.assertEqual(cli("fuzzy", "strasse", "straße").returncode, 1)
        self.assertEqual(cli("fuzzy", "i̇", "İ").stdout, "score=-100 indices=[0]\n")

    def test_native(self):
        self.assertEqual(cli("tokens", "é猫").stdout, "2\n")
        self.assertEqual(cli("tokens", "").stdout, "0\n")
        self.assertEqual(
            cli("budget", "7").stdout, "bytes=28 left_tokens=3 right_tokens=4\n"
        )
        self.assertEqual(
            cli("estimate", "5").stdout,
            "tokens=2 compaction_length=2 encrypted_output_length=3\n",
        )
        self.assertIn("exec_yield_ms=10000", cli("defaults").stdout)
        self.assertIn("1 line, 3 bytes", cli("inspect", "abc").stdout)
        self.assertIn("2 lines", cli("inspect", "one\ntwo").stdout)
        self.assertIn("default_tty=false", cli("defaults", "--all").stdout)
        self.assertIn("cib 0.1.0", cli("--version").stdout)

    def test_utilities(self):
        self.assertEqual(cli("truncate", "bytes", "5", "ab猫xyz").stdout, "a…z\n")
        self.assertEqual(
            cli("truncate", "tokens", "2", "abc猫猫xyzabc").stdout,
            "abc…2 tokens truncated…zabc\n",
        )
        self.assertEqual(cli("elapsed", "60000").stdout, "1m 00s\n")
        self.assertEqual(cli("elapsed", "-1").returncode, 2)

    def test_errors(self):
        for bad in ("-1", "18446744073709551616", "xyz"):
            self.assertEqual(cli("estimate", bad).returncode, 2)
        self.assertEqual(cli("budget").returncode, 2)
        self.assertEqual(cli("agent").returncode, 127)
        self.assertEqual(cli("agent", backend=binary).returncode, 2)

    def test_backend_alias_cannot_reenter_cib(self):
        with tempfile.TemporaryDirectory() as tmp:
            alias = Path(tmp) / "renamed-agent"
            alias.symlink_to(binary)
            # A native subcommand keeps this bounded even if the guard breaks.
            self.assertEqual(cli("agent", "--version", backend=alias).returncode, 2)
            result = subprocess.run(
                [binary, "agent", "--version"],
                env={"PATH": tmp, "CIB_CODEX": alias.name},
                capture_output=True, timeout=5, check=False,
            )
            self.assertEqual(result.returncode, 2)

    @unittest.skipUnless(os.name == "posix", "POSIX process replacement")
    def test_agent_inherits_pid_environment_and_signals(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = Path(tmp) / "fake-agent"
            backend.write_text('#!/bin/sh\nprintf "%s:%s\\n" "$$" "$MARKER"\nkill -TERM "$$"\n')
            backend.chmod(0o700)
            for command in ("resume", "exec"):
                with subprocess.Popen(
                    [binary, "agent", command],
                    env={"PATH": tmp, "MARKER": "a b 🍏", "CIB_CODEX": backend.name},
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                ) as child:
                    stdout, stderr = child.communicate(timeout=5)
                self.assertEqual(stdout, f"{child.pid}:a b 🍏\n", stderr)
                self.assertEqual(child.returncode, -signal.SIGTERM)

    def test_agent(self):
        with tempfile.TemporaryDirectory() as d:
            backend = Path(d) / "fake backend"
            backend.write_text(
                '#!/bin/sh\nprintf "<%s>\\n" "$@"\ncat\necho diagnostic >&2\nexit 17\n'
            )
            backend.chmod(0o700)
            for command in ("resume", "exec"):
                r = cli(
                    "agent",
                    command,
                    "a b",
                    "$(false)",
                    "",
                    backend=backend,
                    stdin="hello\n",
                )
                self.assertEqual(r.returncode, 17, r.stderr)
                self.assertEqual(
                    r.stdout,
                    f"<{command}>"
                    + "\n<a b>\n<$(false)>\n<>\nhello\n",
                )
                self.assertEqual(r.stderr, "diagnostic\n")


if __name__ == "__main__":
    unittest.main()
