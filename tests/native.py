"""Exercise the real Blood subprocess and JSON paths without network access."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

BINARY = Path(__file__).resolve().parents[1] / "cib"
CURL = r"""#!/usr/bin/env python3
import json,os,sys
argv=sys.argv[1:]
assert argv[0]=='--disable'
assert argv[-1]=='https://api.openai.com/v1/responses'
assert argv[argv.index('--data-binary')+1]=='@-'
assert '--expand-header' in argv
assert os.environ["OPENAI_API_KEY"] not in " ".join(argv)
data=json.load(sys.stdin)
assert data['stream'] is False and data['store'] is False
assert data['input'][-1]['role']=='user'
assert data['input'][-1]['content'] not in argv
model=data['model']
if model=='turns':
 model=str(len(data['input']))
 if len(data['input'])>1: assert data['input'][-2]['role']=='assistant'
if model=='fail':
 print("test-secret",file=sys.stderr)
 sys.exit(22)
if model=='malformed':
 print('not JSON');sys.exit()
if model=='incomplete':
 print('{"status":"incomplete"}');sys.exit()
print(json.dumps({'output':[{'type':'message','content':[{'type':'output_text','text':model+' '+data['input'][-1]['content']}]}]}))
"""


class Native(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        fake = Path(temp.name) / "curl"
        fake.write_text(CURL)
        fake.chmod(0o700)
        self.env = {
            "PATH": temp.name + os.pathsep + os.environ["PATH"],
            "OPENAI_API_KEY": "test-secret",
            "CIB_CODEX": "/missing/backend",
            "OPENAI_MODEL": "default-test",
        }

    def call(self, *args, stdin=""):
        return subprocess.run(
            [BINARY, "exec", *args],
            env=self.env,
            text=True,
            input=stdin,
            capture_output=True,
            timeout=10,
            check=False,
        )

    def test_input(self):
        prompt = 'line "one"\n猫💡'
        for args in [(prompt,), ("-",)]:
            r = self.call(*args, stdin=prompt)
            self.assertEqual(
                (r.returncode, r.stdout, r.stderr),
                (0, "default-test " + prompt + "\n", ""),
            )

    def test_chat(self):
        r = subprocess.run(
            [BINARY, "chat", "-m", "turns"],
            input="one\ntwo\n/clear\nthree\n/quit\nignored\n",
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        self.assertEqual(
            (r.returncode, r.stdout, r.stderr), (0, "1 one\n3 two\n1 three\n", "")
        )

    def test_raw(self):
        r = self.call("-m", "override", "--raw-response", "hello")
        self.assertEqual(
            json.loads(r.stdout)["output"][0]["content"][0]["text"], "override hello"
        )

    def test_errors(self):
        for model in ["fail", "malformed", "incomplete"]:
            r = self.call("-m", model, "hello")
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("test-secret", r.stderr + r.stdout)
        self.assertEqual(self.call("--invalid", "hello").returncode, 2)
        self.assertEqual(self.call("").returncode, 2)
        self.env.pop("OPENAI_API_KEY")
        self.assertIn("OPENAI_API_KEY", self.call("hello").stderr)


if __name__ == "__main__":
    unittest.main()
