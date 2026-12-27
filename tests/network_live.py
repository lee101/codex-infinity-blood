"""Exercise in-flight policy updates with a stalled local transport."""
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

CIB = Path(__file__).resolve().parents[1] / "cib"
ALLOW = '{"requirements":null}'
DENY = '{"requirements":{"application":{"network":{"enabled":true,"domains":{}}}}}'
CURL = r"""#!/usr/bin/env python3
import os,sys,time
from pathlib import Path
stage = os.environ["STAGE"]
if stage != "upload":
    sys.stdin.buffer.read()
    if stage == "early":
        Path("ready").write_text(str(os.getpid()))
        Path(os.environ["CIB_CONFIG_REQUIREMENTS_FILE"]).write_text("{}")
    sys.stdout.write("HTTP/1.1 200 OK\r\n")
    if stage != "headers":
        sys.stdout.write("\r\n")
        if stage in ("early", "stream"):
            sys.stdout.write('data: {"type":"response.output_text.delta","delta":"early"}\n\n')
        else:
            sys.stdout.write('{"output":[{"type":"message","content":[{"type":"output_text","text":"pending"}]}]}')
    sys.stdout.flush()
    if stage == "exit":
        os.close(1)
if stage != "early":
    with Path("ready").open("a") as f:
        print(os.getpid(),file=f)
for _ in range(800):
    if Path("finish").exists(): break
    time.sleep(.01)
"""


class LivePolicy(unittest.TestCase):
    def exercise(self, stage):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = root / "policy"
            policy.write_text(ALLOW)
            curl = root / "curl"
            curl.write_text(CURL)
            curl.chmod(0o700)
            env = dict(PATH=tmp + os.pathsep + os.environ["PATH"], HOME=tmp,
                       CIB_HTTP_TRANSPORT="curl", OPENAI_API_KEY="test-private-key", STAGE=stage,
                       CIB_CONFIG_REQUIREMENTS_FILE=str(policy), CIB_CODEX="/missing")
            args = [CIB, "exec"]
            if stage in ("early", "stream"):
                args.append("--stream")
            prompt = root / "input"
            prompt.write_text("x" * (2097152 if stage == "upload" else 8))
            with prompt.open() as src, subprocess.Popen(
                [*args, "-"], stdin=src, cwd=root, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, start_new_session=True,
            ) as proc:
                try:
                    ready = root / "ready"
                    end = time.monotonic() + 6
                    while not ready.exists() and proc.poll() is None and time.monotonic() < end:
                        time.sleep(.01)
                    if not ready.exists():
                        self.fail(str(proc.communicate(timeout=1)))
                    time.sleep(.12)
                    if stage == "headers":
                        policy.unlink()
                    elif stage != "early":
                        new = root / "new"
                        new.write_text({"allow": ALLOW + " ", "stream": "{"}.get(stage, DENY))
                        new.replace(policy)
                    if stage == "allow":
                        time.sleep(.2)
                        (root / "finish").touch()
                    stdout, stderr = proc.communicate(timeout=3)
                    self.assertNotIn(env["OPENAI_API_KEY"], stderr + stdout)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(int(ready.read_text()), 0)
                    if stage == "allow":
                        self.assertEqual(proc.returncode, 0, stderr)
                        self.assertEqual(stdout, "pending\n")
                    else:
                        self.assertEqual(proc.returncode, 1, stderr)
                        self.assertIn("application network policy revoked", stderr)
                        self.assertNotIn("pending", stdout)
                        if stage == "early":
                            self.assertEqual(stdout, "")
                        elif stage == "stream":
                            self.assertEqual(stdout, "early")
                finally:
                    (root / "finish").touch()
                    if proc.poll() is None:
                        proc.kill()

    def test_live(self):
        for stage in ("upload", "headers", "body", "stream", "early", "exit", "allow"):
            with self.subTest(stage=stage):
                self.exercise(stage)


if __name__ == "__main__":
    unittest.main()
