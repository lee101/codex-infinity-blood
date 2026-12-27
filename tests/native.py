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
assert data['store'] is False
if data['stream']:
 import time
 assert '--no-buffer' in argv
 def emit(obj):
  body=('data: '+json.dumps(obj,ensure_ascii=False)+'\r\n\r\n').encode()
  part=body
  if b'\xe7' in part:
    cut=part.index(b'\xe7')+1
    os.write(1,part[:cut])
    time.sleep(0.01)
    part=part[cut:]
  os.write(1,part)
 os.write(1,b': ping\r\n\r\nevent: response.created\ndata: {"type":\ndata: "response.created"}\n\n')
 for delta in ['猫\x1b','[31','mhi\x1b]8;;https://example.com','\x07link\x1b]8;;\x1b','\\!']:
  emit({'type':'response.output_text.delta','delta':delta})
 if data['model']=='closed': sys.exit()
 if data['model']=='invalid':
  os.write(1,b'data: bad\n\n')
  sys.exit()
 emit({'type':data['model']})
 sys.exit()
assert data['stream'] is False
assert data['input'][-1]['role']=='user'
assert data['input'][-1]['content'] not in argv
model=data['model']
if model.startswith('edit-'):
 assert data['input'][0]['role']=='developer'
 assert 'Source:\nold\n' in data['input'][1]['content']
 assert len(data['input']) in (2,4)
 old='old' if model=='edit-good' else 'missing'
 if model=='edit-recover' and len(data['input'])==4:
  assert 'did not match' in data['input'][-1]['content']
  assert data['input'][-2]['role']=='assistant'
  old='old'
 target='elsewhere' if model=='edit-other' else 'input'
 text=f'*** Begin Patch\n*** Update File: {target}\n@@\n-{old}\n+new\n*** End Patch'
 print(json.dumps({'output':[{'type':'message','content':[{'type':'output_text','text':text}]}]}))
 sys.exit()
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

    def test_stream(self):
        r = self.call("--stream", "-m", "response.completed", "hi")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "猫hilink!\n", ""))
        for kind in ("response.incomplete", "response.failed", "closed", "invalid"):
            r = self.call("--stream", "-m", kind, "hi")
            self.assertEqual(r.returncode, 1)
            self.assertIn("incomplete", r.stderr)
        self.assertEqual(self.call("--raw-response", "--stream", "hi").returncode, 2)

    def test_edit(self):
        for model in ("edit-good", "edit-recover", "edit-stuck", "edit-other"):
            with self.subTest(model=model):
                r = subprocess.run(
                    [BINARY, "edit", "change old to new"],
                    env={**self.env, "OPENAI_MODEL": model},
                    input="old\n",
                    text=True,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                if model in ("edit-good", "edit-recover"):
                    self.assertEqual(
                        (r.returncode, r.stdout, r.stderr), (0, "new\n", "")
                    )
                else:
                    self.assertEqual((r.returncode, r.stdout), (1, ""))
                    self.assertIn("repeated", r.stderr)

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
