"""Exercise the real Blood subprocess and JSON paths without network access."""

import base64
import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import tempfile
import termios
import time
import unittest
import zlib
from pathlib import Path

BINARY = Path(__file__).resolve().parents[1] / "cib"
CURL = r"""#!/usr/bin/env python3
import json,os,sys
argv=sys.argv[1:]
assert argv[0]=='--disable'
assert argv[-1]==os.environ.get('EXPECTED_ENDPOINT','https://api.openai.com/v1/responses')
assert '--location' not in argv and '--location-trusted' not in argv
assert argv[argv.index('--data-binary')+1]=='@-'
assert '--expand-header' in argv
assert os.environ["OPENAI_API_KEY"] not in " ".join(argv)
assert [v.lower() for v in argv if v.lower().startswith('content-type:')] == ['content-type: application/json']
assert not any(v.lower().startswith('content-encoding:') for v in argv)
data=json.load(sys.stdin)
assert '--include' in argv and '--suppress-connect-headers' in argv
os.write(1,b'HTTP/2 200\r\n\r\n')
assert data['store'] is False
if data['model']=='refresh-global':
 from pathlib import Path
 path=Path(__file__).with_name('AGENTS.md')
 turns=data['input']
 latest=turns[-1]['content']
 expected={'one':'original','two':'original','three':'original','four':'updated','five':None,'resume':None}[latest]
 prefixes=[t for t in turns if t['content'].startswith('# AGENTS.md instructions')]
 if expected:
  prefix={'role':'user','content':'# AGENTS.md instructions\n\n<INSTRUCTIONS>\n'+expected+'\n</INSTRUCTIONS>'}
  assert prefixes==[prefix] and turns[0]==prefix
 else:
  assert not prefixes
 if latest=='one':
  path.unlink()
  path.symlink_to(path.name)
 elif latest=='three':
  path.unlink()
  path.write_text('updated')
 elif latest=='four':
  path.unlink()
 print(json.dumps({'output':[{'type':'message','content':[{'type':'output_text','text':'ok'}]}]}))
 sys.exit()
if data['model'] in ('global-on', 'global-off'):
 turns = [{'role':'user', 'content':'hello'}]
 if data['model']=='global-on':
  turns.insert(0, {'role':'user', 'content':'# AGENTS.md instructions\n\n<INSTRUCTIONS>\nlocal guidance\n</INSTRUCTIONS>'})
 if 'tools' in data:
  assert data['input'][0]['role']=='developer'
  assert data['input'][1:]==turns
 else:
  assert data['input']==turns
 print(json.dumps({'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'ok'}]}]}))
 sys.exit()
for key,header in [('OPENAI_ORGANIZATION','openai-organization'),('OPENAI_PROJECT','openai-project')]:
 value=os.environ.get(key,'')
 enabled=bool(value.strip()) and all(c=='\t' or (ord(c)>=32 and ord(c)!=127) for c in value)
 assert argv.count('%'+key)==int(enabled)
 assert argv.count(header+': {{'+key+'}}')==int(enabled)
 if enabled:
  assert argv[argv.index('%'+key)-1]=='--variable'
  assert argv[argv.index(header+': {{'+key+'}}')-1]=='--expand-header'
  assert value not in ' '.join(argv) and value not in json.dumps(data,ensure_ascii=False)
assert argv[argv.index('--max-filesize')+1]=='16777216'
if data['model']=='image-check':
 import base64,struct
 assert 'private-name' not in json.dumps(data) and 'private-name' not in str(argv)
 items=data['input'][-1]['content']
 assert items[-1]=={'type':'input_text','text':'inspect'}
 for part,spec in zip(items[:-1],os.environ['EXPECTED_IMAGES'].split(','),strict=True):
  assert part['type']=='input_image'
  prefix,raw=part['image_url'].split(',',1)
  encoded=base64.b64decode(raw,validate=True)
  assert b'private-comment' not in encoded
  if spec=='jpeg':
   assert prefix=='data:image/jpeg;base64' and encoded.startswith(b'\xff\xd8') and encoded.endswith(b'\xff\xd9')
  else:
   assert prefix=='data:image/png;base64' and encoded.startswith(b'\x89PNG\r\n\x1a\n')
   assert struct.unpack('>II',encoded[16:24])==(int(spec),1)
 if data['stream']:
  print('data: {"type":"response.output_text.delta","delta":"accepted"}\n\ndata: {"type":"response.completed"}\n')
 else:
  print('{"output":[{"type":"message","content":[{"type":"output_text","text":"accepted"}]}]}')
 sys.exit()
if data['model'].startswith('bounded-'):
 # Deliberately ignore --max-filesize and return an unknown-length body.
 if data['stream']:
  body=b'data: {"type":"response.output_text.delta","delta":"ok"}\n\ndata: {"type":"response.completed"}\n\n'
 else:
  body=b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
 size=16777216+int(data['model']=='bounded-over')
 sys.stdout.buffer.write(body)
 sys.stdout.buffer.write(b' '*(size-len(body)))
 sys.exit()
if 'tools' in data:
 assert data['tools'][0]['name']=='read_file'
 assert data['parallel_tool_calls'] is False
 assert data['include']==['reasoning.encrypted_content']
 model=data['model']
 history=data['input']
 n=sum(x.get('type')=='function_call_output' for x in history)
 if model.startswith('multi-'):
  spec=data['tools'][0]['parameters']
  assert 'file' in spec['required'] and spec['properties']['file']['maximum']==2
  assert all(x not in str(history) for x in ('first-private.txt','second-private.txt'))
  assert history[0]['content'].endswith('Lines by file in order: 2,3')
  assert n<=4
  outputs=[x['output'] for x in history if x.get('type')=='function_call_output']
  if n>=1:assert outputs[0]=='File 1\n2: first\n'
  if n>=2:assert outputs[1]=='File 2\n2: second\n3: last\n'
  if n>=3:assert 'file 1, line 1' in outputs[2]
  if n==4:
   assert data['tool_choice']=='none'
   assert 'No new evidence' in outputs[3]
   output=[{'type':'message','content':[{'type':'output_text','text':'reviewed both'}]}]
  else:
   args={'file':1+n%2,'offset':2,'limit':200}
   if model=='multi-escape':args['file']=3
   if model=='multi-zero':args['file']=0
   if model=='multi-path':args['path']='/tmp/not-selected'
   if model=='multi-missing':del args['file']
   payload=json.dumps(args)
   if model=='multi-duplicate':payload=payload[:-1]+',"file":2}'
   if model=='multi-trailing':payload+=' false'
   output=[{'type':'function_call','name':'read_file','arguments':payload,'call_id':f'id{n}'}]
  print(json.dumps({'status':'completed','output':output}))
  sys.exit()
 assert n<=3
 if n and model=='file-recover':
  assert n==1 and data['tool_choice']=='none'
  assert 'original question' in history[-1]['content']
  assert history[-2]['output']=='1: private-first-line\n2: 猫\n3: last\n'
  print(json.dumps({'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'recovered'}]}]}))
  sys.exit()
 if n==3:
  assert data['tool_choice']=='none'
  assert 'original question' in history[-1]['content']
  assert history[1]['content']=='check line two'
  assert history[1]['content'] not in history[-1]['content']
  assert 'No new evidence' in history[-2]['output']
  history=history[:-1]
 if n:
  assert history[-3]['encrypted_content']=='opaque'
  assert history[-2]['call_id']==history[-1]['call_id']
  if n==1 and model!="file-recover":
   assert history[0]['content'].endswith('3 lines.')
   assert history[-1]['output']=='2: 猫\n'
   assert 'private-first-line' not in str(history)
  elif n==2:
   assert 'already returned' in history[-1]['output']
 if n and (model=='file-success' or model.startswith('file-ns-')):
  output=[{'type':'message','content':[{'type':'output_text','text':'line two verified'}]}]
 else:
  args={'offset':2,'limit':1 if n==0 or model!='file-bad-range' else 0}
  if model=='file-recover':
   args={'offset':1,'limit':3}
  name='shell' if model=='file-other' else 'read_file'
  output=[{'type':'reasoning','encrypted_content':'opaque','summary':[]},{'type':'function_call','name':name,'arguments':json.dumps(args),'call_id':f'id{n}'}]
 reply={'status':'completed','output':output}
 if not n and model.startswith('file-ns-'):
  if model=='file-ns-duplicate':
   print(json.dumps(reply).replace('"name": "read_file"',r'"name":"read_file","namespace":"functions","name\u0073pace":"other"'))
   sys.exit()
  output[-1]['namespace']={'null':None,'empty':'','default':'functions','foreign':'other','malformed':42}[model[8:]]
 if model=='file-success':
  reply['usage']={'input_tokens':20+n,'output_tokens':3,'total_tokens':23+n}
 print(json.dumps(reply))
 sys.exit()
usage={'input_tokens':20,'output_tokens':8,'total_tokens':28,'input_tokens_details':{'cached_tokens':12},'output_tokens_details':{'reasoning_tokens':3}}
if data['model']=='plan-exec':
 assert data['input'][0]['role']=='developer' and 'Plan Mode' in data['input'][0]['content']
 parts=['<oai-mem-citation>\n<proposed_plan>\nsecret</oai-mem-citation>','<prop','osed_plan>\nstep 1\n</proposed_', 'plan>\nend']
 if data['stream']:
  for part in parts:
   print('data: '+json.dumps({'type':'response.output_text.delta','delta':part})+'\n')
  print('data: '+json.dumps({'type':'response.completed','response':{'usage':usage}})+'\n')
 else:
  print(json.dumps({'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':''.join(parts)}]}],'usage':usage}))
 sys.exit()
if data['stream']:
 import time
 assert '--no-buffer' in argv
 if data['model']=='split-bom':
  os.write(1,b'\xef')
  time.sleep(0.01)
  os.write(1,b'\xbb\xbfdata: {"type":"response.output_text.delta","delta":"first"}\r')
  os.write(1,b'\n\r\ndata: {"type":"response.completed"}\n\n')
  sys.exit()
 if data['model'] in ('bad-byte','partial-byte'):
  os.write(1,b'data: '+(b'\xff' if data['model']=='bad-byte' else b'\xf0\x90'))
  sys.exit()
 def emit(obj):
  body=('data: '+json.dumps(obj,ensure_ascii=False)+'\r\n\r\n').encode()
  if data['model']=='cr': body=body.replace(b'\r\n',b'\r')
  part=body
  if b'\xe7' in part:
    cut=part.index(b'\xe7')+1
    os.write(1,part[:cut])
    time.sleep(0.01)
    part=part[cut:]
  os.write(1,part)
 if data['model'].startswith('retry-'):
  headers={'Retry-After':'5','retry-after':'30'}
  event={'type':'response.failed','response':{'error':{'code':'server_is_overloaded','message':'fixture-secret','headers':headers}}}
  if data['model']=='retry-invalid': headers.update({'Retry-After':'\n5\n','retry-after':[]})
  if data['model']=='retry-numeric': headers['retry-after']=7
  if data['model']=='retry-outer': event={'type':'error','error':{'code':'server_is_overloaded','headers':{'Retry-After':'bad'}},'headers':{'Retry-After':'14'}}
  if data['model']=='retry-inner': event={'type':'error','error':{'code':'policy_capacity_unavailable','headers':{'Retry-After':'8'}},'headers':{'Retry-After':'14'}}
  emit(event)
  sys.exit()
 os.write(1,b': ping\r\n\r\nevent: response.created\ndata: {"type":\ndata: "response.created"}\n\n')
 for delta in ['<oai-mem-', 'citation>hidden</oai-mem-citation>', '猫\x1b','[31','mhi\x1b]8;;https://example.com','\x07link\x1b]8;;\x1b','\\!']:
  emit({'type':'response.output_text.delta','delta':delta})
 if data['model']=='closed': sys.exit()
 if data['model']=='invalid':
  os.write(1,b'data: bad\n\n')
  sys.exit()
 emit({'type':'response.completed' if data['model']=='cr' else data['model'],'response':{'usage':usage}})
 sys.exit()
assert data['stream'] is False
assert data['input'][-1]['role']=='user'
assert data['input'][-1]['content'] not in argv
model=data['model']
if model.startswith('idea-'):
 history=[x for x in data['input'] if x['role']!='developer']
 n=len(history)//2
 prompts=[item['content'] for item in history[2::2]]
 if model=='idea-plan':
  assert not n and 'Automatic follow-ups' not in history[0]['content']
  result='plan only'
 else:
  assert 'Automatic follow-ups' in history[0]['content'] or n>0
  if n:
   assert prompts[-1].startswith('Text only.')
   if n==1: assert 'Use supplied evidence.' in prompts[-1]
   else: assert prompts[-1].endswith(' Stop=[auto-next-stop]')
   assert '[auto-next-stop]' in prompts[-1]
   assert 'Text only' in prompts[-1]
   assert 'Keep scope and permissions.' in prompts[0]
   assert 'Never claim tool use or edits.' in prompts[0]
   assert 'approval pending, blocked or done' in prompts[0]
  if model=='idea-stop':
   assert n==0
   result='needs approval [auto-next-stop]'
  elif model=='idea-loop':
   assert n<=5
   if n==1: assert 'Rank up to four new ideas' in prompts[-1]
   if n>=2:
    assert 'Recovery:' in prompts[-1]
    assert len(set(prompts))==n
   result='Waiting '+str(n)
  elif model=='idea-fail' and n==2: sys.exit(22)
  else:
   actions=['Rank up to four new ideas', 'Finish ranked priorities', 'Review:', 'Finish ranked priorities', 'Review:', 'Rank new ideas as before.']
   if n:
    assert actions[n-1] in prompts[-1]
    assert len(set(prompts))==n
   result=['initial','ranked A B','A finished','B open','B finished','verified [priorities-verified]','done [auto-next-stop]'][n]
 print(json.dumps({'output':[{'type':'message','content':[{'type':'output_text','text':result}]}]}))
 sys.exit()
if model.startswith('selected-'):
 assert 'private-' not in json.dumps(data)
 assert 'file1:\nold\n' in data['input'][1]['content']
 assert 'file2:\nsecond\n' in data['input'][1]['content']
 first='*** Update File: file1\n@@\n-old\n+new\n'
 last='*** Update File: file2\n@@\n-second\n+changed\n'
 if model=='selected-race':
  with open('private-b','w') as f: f.write('external\n')
 if model=='selected-escape': last='*** Update File: private-c\n@@\n-third\n+oops\n'
 if model=='selected-delete': last='*** Delete File: file2\n'
 if model=='selected-move': last='*** Update File: file2\n*** Move to: file3\n-second\n+oops\n'
 if model=='selected-repeat': last=first
 if model=='selected-recover':
  if len(data['input'])==2: last=last.replace('-second','-wrong')
  else: first=''
 text='*** Begin Patch\n'+first+last+'*** End Patch'
 if model in ('selected-empty','selected-large'):
  if len(data['input'])==2:
   text='*** Begin Patch\n*** End Patch' if model=='selected-empty' else 'bad'*50000
  else:
   assert len(data['input'])==3 and len(json.dumps(data))<4096
   assert ('Empty patch' if model=='selected-empty' else 'Match original') in data['input'][-1]['content']
   text='*** Begin Patch\n'+last+'*** End Patch'
 print(json.dumps({'output':[{'type':'message','content':[{'type':'output_text','text':text}]}]}))
 sys.exit()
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
if model=='plan-tags':
 text='before\n<proposed_plan>\nStep 1\n</proposed_plan>\nafter'
 print(json.dumps({'output':[{'type':'message','content':[{'type':'output_text','text':text}]}]}))
 sys.exit()
if model=='modes':
 first=data['input'][0]
 assert first['role']=='developer'
 assert '## Plan Mode vs update_plan tool' not in first['content']
 assert 'No tools' in first['content']
 model='planning' if '# Plan Mode (Conversational)' in first['content'] else 'default'
if model.startswith('compact'):
 history=data['input']
 if 'CONTEXT CHECKPOINT COMPACTION' in history[-1]['content']:
  assert len(history)==5
  if model=='compact-error': sys.exit(22)
  model='summary'
 elif history[-1]['content']=='three':
  assert history[0]['content']=='one'
  if model=='compact-error':
   assert len(history)==5 and history[2]['content']=='two'
  else:
   assert len(history)==3 and history[1]['role']=='assistant' and 'summary' in history[1]['content']
  model='checked'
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
print(json.dumps({'usage':usage,'output':[{'type':'message','content':[{'type':'output_text','text':model+' '+data['input'][-1]['content']}]}]}))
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
            "CIB_HTTP_TRANSPORT": "curl",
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

    def test_image_inputs(self):
        def chunk(name, body):
            return (struct.pack(">I", len(body)) + name + body
                    + struct.pack(">I", zlib.crc32(name + body)))

        def png(width):
            header = struct.pack(">IIBBBBB", width, 1, 8, 6, 0, 0, 0)
            row = b"\0" + b"\xff\0\0\xff" * width
            return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                    + chunk(b"tEXt", b"Comment\0private-comment")
                    + chunk(b"IDAT", zlib.compress(row)) + chunk(b"IEND", b""))

        root = Path(self.env["PATH"].split(os.pathsep)[0])
        small, wide, jpg = [root / f"private-name{i}" for i in range(3)]
        small.write_bytes(png(3))
        wide.write_bytes(png(4096))
        # A solid blue 3x2 JPEG. Append data outside the image container.
        jpg.write_bytes(base64.b64decode(
            "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAMCAgICAgMCAgIDAwMDBAYEBAQEBAgGBgUGCQgK"
            "CgkICQkKDA8MCgsOCwkJDRENDg8QEBEQCgwSExIQEw8QEBD/2wBDAQMDAwQDBAgEBAgQCwkL"
            "EBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBD/wAAR"
            "CAACAAMDAREAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAA"
            "AAAAAAD/xAAVAQEBAAAAAAAAAAAAAAAAAAAGCf/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAM"
            "AwEAAhEDEQA/AD3VTB3/2Q=="
        ) + b"private-comment")
        self.env.update(OPENAI_MODEL="image-check", EXPECTED_IMAGES="3,jpeg,2048")
        for flags in [[], ["--stream"], ["--plan"]]:
            result = self.call(*flags, "--image", f"{small},{jpg}", "-i", wide, "inspect")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "accepted\n")
        copy = root / "same-content.png"
        copy.write_bytes(small.read_bytes())
        self.env["EXPECTED_IMAGES"] = "3,jpeg,3,2048,jpeg"
        result = self.call("-i", f"{small},{jpg},{copy},{wide},{jpg}", "inspect")
        self.assertEqual(result.stdout, "accepted\n", result.stderr)
        self.env["EXPECTED_IMAGES"] = "3"
        result = self.call("-i", small, "-", stdin="inspect")
        self.assertEqual(result.stdout, "accepted\n", result.stderr)

        link = root / "link"
        link.symlink_to(small)
        bad = root / "bad.png"
        bad.write_bytes(png(2)[:28])
        large = root / "large"
        with large.open("wb") as f:
            f.truncate(16777217)
        (root / "curl").write_text("#!/bin/sh\ntouch " + str(root / "sent") + "\n")
        for args in [[link], [bad], [large], [root], [small, "--file", small],
                     [",".join([str(small)] * 17)]]:
            result = self.call("-i", *args, "inspect")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertNotIn("private-name", result.stderr)
            self.assertFalse((root / "sent").exists())

    def test_ca_failure_does_not_leak_paths_or_leave_staged_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pem = root / "sensitive-file-name"
            scratch = root / "scratch"
            scratch.mkdir()
            self.env.update(
                CODEX_CA_CERTIFICATE=str(pem),
                TMPDIR=str(scratch),
                PATH=str(scratch),
            )
            for data in (
                b"invalid",
                b"-----BEGIN CERTIFICATE-----\nMAMBAgM=\n-----END CERTIFICATE-----\n",
            ):
                pem.write_bytes(data)
                for flags in [[], ["--stream"]]:
                    result = self.call(*flags, "hello")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn(str(root), result.stderr)
                    self.assertNotIn("test-secret", result.stderr)
                    if data == b"invalid":
                        self.assertIn("CODEX_CA_CERTIFICATE", result.stderr)
                    self.assertEqual(list(scratch.iterdir()), [])

    def test_server_network_snapshot(self):
        root = Path(self.env["PATH"].split(os.pathsep)[0])
        policy = root / "private-rules.json"
        self.env["CIB_CONFIG_REQUIREMENTS_FILE"] = str(policy)
        for network in [
            None,
            {"enabled": False, "domains": {}},
            {"enabled": True, "domains": {"api.openai.com": "allow"}},
        ]:
            policy.write_text(
                json.dumps({"requirements": {"application": {"network": network}}})
            )
            for flags in [[], ["--stream", "-m", "response.completed"]]:
                result = self.call(*flags, "hello")
                self.assertEqual(result.returncode, 0, result.stderr)
        self.env["CIB_OPENAI_REGION"] = "eu"
        self.assertIn("network policy denied", self.call("hello").stderr)
        policy.unlink()
        self.assertIn("network policy unavailable", self.call("hello").stderr)

    def test_network_rechecked_before_file_followup(self):
        root = Path(self.env["PATH"].split(os.pathsep)[0])
        policy = root / "rules.json"
        policy.write_text('{"requirements":null}')
        self.env["CIB_CONFIG_REQUIREMENTS_FILE"] = str(policy)
        selected = root / "file.txt"
        selected.write_text("private-first-line\\n猫\\nlast\\n")
        (root / "curl").write_text(
            CURL.replace(
                "data=json.load(sys.stdin)",
                """
with open(os.environ["CIB_CONFIG_REQUIREMENTS_FILE"],"w") as out:
    json.dump({"requirements":{"application":{"network":{"enabled":True,"domains":{}}}}},out)
with open(os.environ["CIB_CONFIG_REQUIREMENTS_FILE"]+".started","a") as log:
    log.write("started")
data=json.load(sys.stdin)
""",
            )
        )
        result = self.call("--file", selected, "-m", "file-success", "check line two")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("application network policy revoked", result.stderr)
        self.assertNotIn("private-first-line", result.stderr)
        self.assertEqual((root / "rules.json.started").read_text(), "started")

    def test_denied_network_never_starts_transport(self):
        root = Path(self.env["PATH"].split(os.pathsep)[0])
        marker = root / "unexpected"
        (root / "curl").write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 9\n")
        policy = root / "private-rules.json"
        self.env["CIB_CONFIG_REQUIREMENTS_FILE"] = str(policy)
        for bad in [
            b"\xff",
            b'{"requirements":{}}',
            b'{"requirements":{"application":{}}}',
            b'{"requirements":null} trailing',
            b'{"requirements":{"application":{"network":{"enabled":false}}}}',
            b" " * 1048577,
            *[
                json.dumps(
                    {
                        "requirements": {
                            "application": {
                                "network": {
                                    "enabled": True,
                                    "domains": domains,
                                }
                            }
                        }
                    }
                ).encode()
                for domains in [
                    {},
                    {"api.openai.com": "deny"},
                    {"api.openai.com": "unknown"},
                    {"*.openai.com": "allow"},
                    {"api.openai.com.evil.test": "allow"},
                ]
            ],
        ]:
            policy.write_bytes(bad)
            for args in [
                ("exec", "hi"),
                ("exec", "--stream", "hi"),
                ("chat",),
                ("edit", "test"),
                ("exec", "--file", str(policy), "question"),
            ]:
                result = subprocess.run(
                    [BINARY, *args],
                    env=self.env,
                    input=b"",
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(result.returncode, 2, (args, result.stderr))
                self.assertIn(b"application network policy", result.stderr)
                self.assertNotIn(b"private-rules", result.stderr)
                self.assertNotIn(b"test-secret", result.stderr)
                self.assertFalse(marker.exists())
        policy.unlink()
        target = root / "other"
        target.write_text('{"requirements":null}')
        policy.symlink_to(target)
        self.assertEqual(self.call("hi").returncode, 2)
        self.assertFalse(marker.exists())

    def test_region_transport(self):
        for region in ("us", "eu", "au", "jp", "ca", "kr", "gb", "sg", "ae", "in"):
            self.env["CIB_OPENAI_REGION"] = region
            self.env["EXPECTED_ENDPOINT"] = (
                f"https://{region}.api.openai.com/v1/responses"
            )
            result = self.call("hello")
            self.assertEqual(result.returncode, 0, (region, result.stderr))
        result = self.call("--stream", "-m", "response.completed", "hello")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_region_never_spawns_transport(self):
        marker = Path(self.env["PATH"].split(os.pathsep)[0]) / "unexpected"
        (marker.parent / "curl").write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 9\n")
        for region in [
            "zz",
            "EU",
            "eu@private.test",
            "https://user:secret@host",
            "eu\n",
            "é",
            b"\xff",
        ]:
            self.env["CIB_OPENAI_REGION"] = region
            for args in [
                ("exec", "hi"),
                ("exec", "--stream", "hi"),
                ("chat",),
                ("edit", "test"),
            ]:
                result = subprocess.run(
                    [BINARY, *args],
                    env=self.env,
                    input=b"",
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 2, (args, result.stderr))
                self.assertIn(b"CIB_OPENAI_REGION", result.stderr)
                self.assertNotIn(b"secret", result.stderr)
                self.assertFalse(marker.exists())

    def test_bounded_response(self):
        for flags in [[], ["--stream"]]:
            with self.subTest(flags=flags):
                exact = self.call("-m", "bounded-exact", *flags, "hello")
                self.assertEqual(exact.returncode, 0, exact.stderr)
                self.assertEqual(exact.stdout.strip(), "ok")
                over = self.call("-m", "bounded-over", *flags, "hello")
                self.assertEqual(over.returncode, 1, over.stderr)
                self.assertIn("16 MiB", over.stderr)
                if not flags:
                    self.assertEqual(over.stdout, "")

    def idea_chat(self, model, *args, stdin="work\n/quit\n"):
        return subprocess.run(
            [BINARY, "chat", "--auto-next-idea", "-m", model, *args],
            env=self.env,
            input=stdin,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def test_idea_priorities(self):
        result = self.idea_chat("idea-cycle", "--auto-next-limit", "8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "initial",
                "ranked A B",
                "A finished",
                "B open",
                "B finished",
                "verified [priorities-verified]",
                "done [auto-next-stop]",
            ],
        )

    def test_idea_recovery_and_limits(self):
        loop = self.idea_chat("idea-loop")
        self.assertEqual(loop.returncode, 0, loop.stderr)
        self.assertIn("four unsuccessful", loop.stderr)
        self.assertEqual(len(loop.stdout.splitlines()), 6)
        self.assertEqual(
            self.idea_chat("idea-cycle", "--auto-next-limit", "2", stdin="work").stdout,
            "initial\nranked A B\nA finished\n",
        )
        for limit in ["0", "25", "bad"]:
            self.assertEqual(
                self.idea_chat("idea-cycle", "--auto-next-limit", limit).returncode, 2
            )
        self.assertEqual(
            self.idea_chat("idea-stop").stdout, "needs approval [auto-next-stop]\n"
        )
        self.assertEqual(
            self.idea_chat("idea-plan", stdin="/plan\nwork\n/quit\n").stdout,
            "plan only\n",
        )

    def test_idea_failure_preserves_completed_pairs(self):
        with tempfile.TemporaryDirectory() as session:
            failed = self.idea_chat("idea-fail", "--session", session)
            self.assertEqual(failed.returncode, 1, failed.stderr)
            turns = json.loads((Path(session) / "cib-history.json").read_text())[
                "turns"
            ]
            self.assertEqual([x["role"] for x in turns], ["user", "assistant"] * 2)
            self.assertEqual(turns[-1]["content"], "ranked A B")
            self.assertEqual(turns[0]["content"], "work")

    def test_global_instructions_opt_in(self):
        root = Path(self.env["PATH"].split(os.pathsep)[0])
        self.env["CODEX_HOME"] = str(root)
        (root / "AGENTS.md").write_text("ignored")
        (root / "AGENTS.override.md").write_text(" local guidance\n")
        sample = root / "sample"
        sample.write_text("test\n")
        for mode, flags in [("global-off", []), ("global-on", ["--global-instructions"])]:
            for files in [[], ["--file", str(sample)]]:
                r = self.call("-m", mode, *flags, *files, "hello")
                self.assertEqual((r.returncode, r.stdout), (0, "ok\n"), r.stderr)

    def test_chat_refreshes_global_instructions_without_saving_them(self):
        root = Path(self.env["PATH"].split(os.pathsep)[0])
        self.env["CODEX_HOME"] = str(root)
        instructions = root / "AGENTS.md"
        instructions.write_text("original")
        command = [BINARY, "chat", "--session", root / "session", "-m", "refresh-global"]
        result = subprocess.run(
            [*command, "--global-instructions"], env=self.env, text=True,
            input="one\ntwo\nthree\nfour\nfive\n", capture_output=True, timeout=10, check=True,
        )
        self.assertEqual(result.stdout, "ok\n" * 5, result.stderr)
        self.assertEqual(result.stderr.count("Failed to read global AGENTS.md"), 1)
        instructions.write_text("not opted in on resume")
        resumed = subprocess.run(
            command, env=self.env, text=True, input="resume", capture_output=True,
            timeout=10, check=True,
        )
        self.assertEqual(resumed.stdout, "ok\n", resumed.stderr)
        data = json.loads((root / "session" / "cib-history.json").read_text())
        self.assertEqual([t["content"] for t in data["turns"][::2]],
                         ["one", "two", "three", "four", "five", "resume"])

    def test_exec_alias(self):
        result = subprocess.run(
            [BINARY, "e", "hello"],
            capture_output=True,
            env={**self.env, "CIB_CODEX": "/nonexistent/backend"},
            text=True,
            timeout=10,
            check=True,
        )
        self.assertEqual(result.stdout, "default-test hello\n")

    def test_provider_selectors(self):
        self.env["OPENAI_ORGANIZATION"] = "synthetic-org-123"
        self.env["OPENAI_PROJECT"] = "synthetic-project-123"
        for args in [("hello",), ("--stream", "-m", "response.completed", "hello")]:
            result = self.call(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("synthetic-", result.stdout + result.stderr)
        for value in ["", " \t", "\u2003", "one\r\nX-Other: bad", "two\x7f"]:
            self.env["OPENAI_PROJECT"] = value
            result = self.call("hello")
            self.assertEqual(result.returncode, 0, result.stderr)
        self.env["OPENAI_API_KEY"] = "synthetic-key\r\nX-Other: bad"
        result = self.call("hello")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OPENAI_API_KEY", result.stderr)
        self.assertNotIn("synthetic-", result.stdout + result.stderr)

    def test_stdin_prompt(self):
        result = self.call(stdin="piped")
        self.assertEqual(
            (result.returncode, result.stdout), (0, "default-test piped\n")
        )
        for text in ["context", "context\n"]:
            result = self.call("--stdin-context", "hello", stdin=text)
            self.assertEqual(
                result.stdout, "default-test hello\n\n<stdin>\ncontext\n</stdin>\n"
            )
        self.assertEqual(
            self.call("--stdin-context", "hello", stdin=" ").stdout,
            "default-test hello\n",
        )
        self.assertEqual(self.call("--stdin-context", "-").returncode, 2)
        for data in ["猫🙂".encode("utf-16"), "猫🙂".encode("utf-8-sig")]:
            result = subprocess.run(
                [BINARY, "exec", "-"],
                input=data,
                env=self.env,
                timeout=10,
                capture_output=True,
                check=True,
            )
            self.assertEqual(result.stdout.decode(), "default-test 猫🙂\n")

    def test_input(self):
        prompt = 'line "one"\n猫💡'
        for args in [(prompt,), ("-",)]:
            r = self.call(*args, stdin=prompt)
            self.assertEqual(
                (r.returncode, r.stdout, r.stderr),
                (0, "default-test " + prompt + "\n", ""),
            )

    def test_exec_events(self):
        import uuid

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, "answer")
            prompt = 'one "two"\n猫'
            result = self.call("--json", "-o", out, "-m", "turns", prompt)
            self.assertEqual(result.returncode, 0, result.stderr)
            events = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([event["type"] for event in events], [
                "thread.started", "turn.started", "item.completed", "turn.completed"
            ])
            self.assertEqual(uuid.UUID(events[0]["thread_id"]).version, 4)
            self.assertEqual(events[2]["item"], {
                "id": "item_0", "type": "agent_message", "text": "1 " + prompt
            })
            self.assertEqual(events[3]["usage"], {
                "input_tokens": 20, "cached_input_tokens": 12,
                "cache_write_input_tokens": 0, "output_tokens": 8,
                "reasoning_output_tokens": 3,
            })
            self.assertEqual(out.read_text(), "1 " + prompt)
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            result = self.call("--output-last-message", out, "-m", "turns", "next")
            self.assertEqual(result.stdout, "1 next\n")
            self.assertEqual(out.read_text(), "1 next")

    def test_exec_failed_events(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, "answer")
            out.write_text("keep")
            for model in ("incomplete", "fail", "malformed"):
                result = self.call("--experimental-json", "-o", out, "-m", model, "hello")
                self.assertEqual(result.returncode, 1)
                events = [json.loads(line) for line in result.stdout.splitlines()]
                self.assertEqual([event["type"] for event in events],
                                 ["thread.started", "turn.started", "turn.failed"])
                self.assertNotIn("test-secret", result.stdout + result.stderr)
                self.assertEqual(out.read_text(), "keep")
            link = Path(folder, "link")
            link.symlink_to(out)
            for flags in [("--stream", "--json"), ("--raw-response", "--json"),
                          ("--stream", "-o", out), ("-o", link), ("-o", folder)]:
                result = self.call(*flags, "hello")
                self.assertEqual(result.returncode, 2, result)
                self.assertEqual(result.stdout, "")
            self.assertEqual(out.read_text(), "keep")
            self.assertTrue(link.is_symlink())

    def test_exec_events_file_tool(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "input")
            path.write_text("private-first-line\n猫\nlast\n")
            result = self.call("--json", "--file", path, "-m", "file-success", "check line two")
            self.assertEqual(result.returncode, 0, result.stderr)
            events = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(events[-1]["usage"]["input_tokens"], 41)
            self.assertEqual(events[-1]["usage"]["output_tokens"], 6)
            self.assertEqual(events[-2]["item"]["text"], "line two verified")
            self.assertNotIn("private-first-line", result.stdout)

    def test_usage(self):
        for flags in [(), ("--stream",), ("--raw-response",)]:
            r = self.call("-m", "response.completed", "--usage", *flags, "hello")
            self.assertEqual(r.returncode, 0)
            self.assertEqual(
                r.stderr,
                "input=20 output=8 total=28 cached=12 cache_write=0 reasoning=3\n",
            )
            if not flags:
                self.assertEqual(r.stdout, "response.completed hello\n")
            elif flags[0] == "--stream":
                self.assertEqual(r.stdout, "猫hilink!\n")
            else:
                self.assertEqual(json.loads(r.stdout)["usage"]["total_tokens"], 28)

    def test_multiple_snapshots(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "first-private.txt"
            b = Path(folder) / "second-private.txt"
            a.write_text("private\nfirst\n")
            b.write_text("private\nsecond\nlast\n")
            args = ["--file", a, "--file", b, "-m"]
            r = self.call(*args, "multi-success", "compare")
            self.assertEqual((r.returncode, r.stdout), (0, "reviewed both\n"), r.stderr)
            for case in ("escape", "zero", "path", "missing", "duplicate", "trailing"):
                r = self.call(*args, "multi-" + case, "compare")
                self.assertEqual(r.returncode, 1, case)
                self.assertIn("invalid", r.stderr)
            b.write_bytes(b"X" * 1048576)
            r = self.call(*args, "multi-success", "compare")
            self.assertEqual(r.returncode, 2)
            self.assertIn("combined", r.stderr)

    def test_file_usage_and_timing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.txt"
            path.write_text("private-first-line\n猫\nlast\n")
            args = ["--file", path, "--usage", "-m"]
            result = self.call(*args, "file-success", "check line two")
            self.assertEqual((result.returncode, result.stdout), (0, "line two verified\n"))
            first, second, summary = result.stderr.splitlines()
            self.assertEqual(first, "request=1 input=20 output=3 total=23")
            self.assertEqual(second, "request=2 input=21 output=3 total=24")
            metrics = dict(pair.split("=") for pair in summary.split())
            self.assertEqual(metrics["calls"], "1")
            self.assertEqual(sum(int(metrics[name]) for name in ("request_ns", "tool_ns", "overhead_ns")), int(metrics["elapsed_ns"]))
            self.assertGreater(int(metrics["request_ns"]), 0)
            self.assertGreater(int(metrics["tool_ns"]), 0)
            retry = self.call(*args, "file-recover", "check line two")
            self.assertEqual((retry.returncode, retry.stdout), (0, "recovered\n"))
            self.assertEqual(retry.stderr.count("usage unavailable"), 2)
            self.assertIn("calls=1 ", retry.stderr)
            self.assertNotIn("private-first-line", retry.stderr)
            self.assertNotIn(str(path), retry.stderr)

    def test_file_tool(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.txt"
            path.write_text("private-first-line\n猫\nlast\n")
            for model in (
                "file-success",
                "file-repeat",
                "file-other",
                "file-bad-range",
            ):
                r = self.call("--file", path, "-m", model, "check line two")
                if model == "file-success":
                    self.assertEqual(
                        (r.returncode, r.stdout, r.stderr),
                        (0, "line two verified\n", ""),
                    )
                else:
                    self.assertEqual((r.returncode, r.stdout), (1, ""))
                    self.assertIn(
                        "repeated" if model == "file-repeat" else "invalid", r.stderr
                    )
            r = self.call("--file", path, "-m", "file-recover", "check line two")
            self.assertEqual((r.returncode, r.stdout), (0, "recovered\n"))
            link = path.with_name("link")
            link.symlink_to(path)
            self.assertEqual(self.call("--file", link, "read").returncode, 2)
            self.assertEqual(
                self.call("--file", path, "--file", path, "read").returncode, 2
            )
            self.assertEqual(path.read_text(), "private-first-line\n猫\nlast\n")

    def test_file_tool_namespaces(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.txt"
            path.write_text("private-first-line\n猫\nlast\n")
            for case in ("null", "empty", "default", "foreign", "malformed", "duplicate"):
                with self.subTest(case=case):
                    r = self.call("--file", path, "-m", f"file-ns-{case}", "check line two")
                    if case in ("null", "empty", "default"):
                        self.assertEqual((r.returncode, r.stdout), (0, "line two verified\n"), r.stderr)
                    else:
                        self.assertEqual((r.returncode, r.stdout), (1, ""))
                        self.assertIn("invalid file tool response", r.stderr)

    def test_plan_exec(self):
        for flags in [(), ("--stream",), ("--usage",), ("--stream", "--usage")]:
            r = self.call("--plan", *flags, "-m", "plan-exec", "make a plan")
            self.assertEqual(
                (r.returncode, r.stdout), (0, "Proposed plan\nstep 1\nend\n"), r.stderr
            )
        self.assertEqual(self.call("--plan", "--file", "test", "hi").returncode, 2)

    def test_stream(self):
        r = self.call("--stream", "-m", "split-bom", "hi")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "first\n", ""))
        r = self.call("--stream", "-m", "response.completed", "hi")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "猫hilink!\n", ""))
        r = self.call("--stream", "-m", "cr", "hi")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "猫hilink!\n", ""))
        for kind, message in [
            ("bad-byte", "invalid UTF-8"),
            ("partial-byte", "incomplete UTF-8"),
        ]:
            r = self.call("--stream", "-m", kind, "hi")
            self.assertEqual(r.returncode, 1)
            self.assertIn(message, r.stderr)
        for kind in ("response.incomplete", "response.failed", "closed", "invalid"):
            r = self.call("--stream", "-m", kind, "hi")
            self.assertEqual(r.returncode, 1)
            self.assertIn("incomplete", r.stderr)
        self.assertEqual(self.call("--raw-response", "--stream", "hi").returncode, 2)

    def test_streamed_retry_advice(self):
        for name, seconds in [("mixed", 30), ("invalid", None), ("numeric", 7), ("outer", 14), ("inner", 8)]:
            with self.subTest(name=name):
                result = self.call("--stream", "-m", "retry-" + name, "hi")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("fixture-secret", result.stderr)
                if seconds is None:
                    self.assertNotIn("Retry-After", result.stderr)
                else:
                    self.assertIn(f"Retry-After: {seconds}s", result.stderr)

    def test_selected_edits(self):
        for case in ("good", "recover", "empty", "large", "escape", "delete", "move", "repeat", "race"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as root:
                files = [Path(root) / f"private-{letter}" for letter in "abc"]
                for path, value in zip(files, ["old", "second", "third"], strict=True):
                    path.write_text(value + "\n")
                result = subprocess.run(
                    [BINARY, "edit", "--write-file", files[0].name,
                     "--write-file", files[1].name, "update the selected files"],
                    env={**self.env, "OPENAI_MODEL": "selected-" + case},
                    cwd=root, text=True, capture_output=True, timeout=10, check=False,
                )
                success = case in ("good", "recover", "empty", "large")
                self.assertEqual(result.returncode, 0 if success else 1, result)
                self.assertEqual(files[0].read_text(), "new\n" if case == "good" else "old\n")
                second = "external" if case == "race" else "changed" if success else "second"
                self.assertEqual(files[1].read_text(), second + "\n")
                self.assertEqual(files[2].read_text(), "third\n")
                self.assertEqual(set(Path(root).iterdir()), set(files))
                if case == "race":
                    self.assertIn("changed since request", result.stderr)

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

    def test_session_lock_and_interruption(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "chat"
            saved = folder / "cib-history.json"
            args = [BINARY, "chat", "--session", folder, "-m", "turns"]
            with subprocess.Popen(
                args,
                env=self.env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    proc.stdin.write("one\n")
                    proc.stdin.flush()
                    deadline = time.monotonic() + 5
                    while (
                        not saved.exists()
                        and time.monotonic() < deadline
                        and proc.poll() is None
                    ):
                        time.sleep(0.02)
                    self.assertTrue(saved.exists())
                    original = saved.read_bytes()
                    self.assertEqual(len(json.loads(original)["turns"]), 2)
                    other = subprocess.run(
                        args,
                        env=self.env,
                        input="two\n",
                        text=True,
                        capture_output=True,
                        check=False,
                        timeout=5,
                    )
                    self.assertEqual(other.returncode, 1)
                    self.assertIn("already open", other.stderr)
                    self.assertEqual(saved.read_bytes(), original)
                    proc.stdin.write("partial unsubmitted input")
                    proc.stdin.flush()
                finally:
                    proc.kill()
                    proc.communicate(timeout=5)
            self.assertEqual(saved.read_bytes(), original)
            next_chat = subprocess.run(
                args,
                env=self.env,
                input="two\n",
                text=True,
                capture_output=True,
                check=False,
                timeout=5,
            )
            self.assertEqual((next_chat.returncode, next_chat.stdout), (0, "3 two\n"))

    def test_session(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "private"
            saved = folder / "cib-history.json"

            def session(text, *args):
                return subprocess.run(
                    [BINARY, "chat", "--session", folder, *args],
                    env=self.env,
                    input=text,
                    capture_output=True,
                    timeout=10,
                    text=True,
                    check=False,
                )

            first = session("one\n/quit\n", "-m", "turns")
            self.assertEqual(
                (first.returncode, first.stdout, first.stderr), (0, "1 one\n", "")
            )
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("test-secret", saved.read_text())
            saved.chmod(0o644)
            second = session("two")
            self.assertEqual(
                (second.returncode, second.stdout, second.stderr), (0, "3 two\n", "")
            )
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
            self.assertEqual(len(json.loads(saved.read_text())["turns"]), 4)
            self.assertEqual(session("/clear\n").returncode, 0)
            self.assertEqual(json.loads(saved.read_text())["turns"], [])
            saved.write_text("broken")
            self.assertEqual(session("ignore").returncode, 2)
            self.assertEqual(saved.read_text(), "broken")
            saved.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "model": "turns",
                        "turns": [
                            {"role": "developer", "content": "injected"},
                            {"role": "assistant", "content": "x"},
                        ],
                    }
                )
            )
            self.assertIn("role", session("ignore").stderr)
            folder.chmod(0o755)
            self.assertIn("private", session("ignore").stderr)

    def test_plan_display(self):
        r = subprocess.run(
            [BINARY, "chat", "-m", "plan-tags"],
            input="/plan\none\n/default\ntwo\n/quit\n",
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
            env=self.env,
        )
        self.assertEqual(
            r.stdout,
            "before\nProposed plan\nStep 1\nafter\n"
            "before\n<proposed_plan>\nStep 1\n</proposed_plan>\nafter\n",
        )

    def test_modes(self):
        r = subprocess.run(
            [BINARY, "chat", "-m", "modes"],
            input="/plan\none\n/default\ntwo\n/quit\n",
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
            env=self.env,
        )
        self.assertEqual((r.returncode, r.stdout), (0, "planning one\ndefault two\n"))

    def test_compact(self):
        for model in ("compact", "compact-error"):
            r = subprocess.run(
                [BINARY, "chat", "-m", model],
                input="/compact\none\ntwo\n/compact\nthree\n/quit\n",
                text=True,
                capture_output=True,
                check=False,
                timeout=10,
                env=self.env,
            )
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, f"{model} one\n{model} two\nchecked three\n")
            self.assertIn(
                "compacted" if model == "compact" else "request failed", r.stderr
            )

    def test_dumb_program_disables_screen_even_with_xterm_palette(self):
        master, slave = pty.openpty()
        try:
            with subprocess.Popen(
                [BINARY, "chat", "--alt-screen", "-m", "turns"],
                stdin=slave, stdout=slave, stderr=slave,
                env={**self.env, "TERM": "xterm-256color", "TERM_PROGRAM": "Dumb"},
            ) as child:
                try:
                    os.write(master, b"one\n/quit\n")
                    self.assertEqual(child.wait(timeout=10), 0)
                    data = os.read(master, 8192)
                    self.assertIn(b"1 one", data)
                    self.assertNotIn(b"\x1b[?1049", data)
                finally:
                    if child.poll() is None:
                        child.kill()
        finally:
            os.close(master)
            os.close(slave)

    def terminal_run(self, *args, env, keys=b"", rows=24):
        master, slave = pty.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, 100, 0, 0))
            original = termios.tcgetattr(slave)
            with subprocess.Popen(
                [BINARY, *args], stdin=slave, stdout=slave, stderr=slave,
                env={**env, "TERM": "xterm-256color"},
            ) as child:
                try:
                    output = bytearray()
                    if args == ("agent",):
                        os.write(master, keys)
                    else:
                        for line in keys.splitlines(keepends=True):
                            start = len(output)
                            while b"\x1b[?2004h> " not in output[start:]:
                                self.assertTrue(select.select([master], [], [], 5)[0], output)
                                output.extend(os.read(master, 8192))
                            os.write(master, line)
                    code = child.wait(timeout=10)
                    os.set_blocking(master, False)
                    self.assertEqual(termios.tcgetattr(slave), original)
                    while True:
                        try:
                            part = os.read(master, 8192)
                        except BlockingIOError:
                            break
                        if not part:
                            break
                        output.extend(part)
                    return code, bytes(output)
                finally:
                    if child.poll() is None:
                        child.kill()
        finally:
            os.close(master)
            os.close(slave)

    def test_explicit_agent_inherits_tty_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = Path(tmp) / "test agent"
            backend.write_text(
                '#!/bin/sh\n[ "$#" = 0 ] && test -t 0 && test -t 1 && test -t 2 || exit 1\n'
                'read line && echo "agent: $line" && exit 23\n'
            )
            backend.chmod(0o700)
            code, output = self.terminal_run("agent", env={"CIB_CODEX": str(backend)}, keys=b"hello\n")
            self.assertEqual(code, 23, output)
            self.assertIn(b"agent: hello", output)

    def test_native_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = Path(tmp) / "codex-infinity"
            agent.write_text("#!/bin/sh\nexit 91\n")
            agent.chmod(0o700)
            for env in ({"PATH": tmp}, {"CIB_CODEX": str(agent)}):
                code, output = self.terminal_run(env=env, keys=b"/quit\n")
                self.assertEqual(code, 0, output)
                self.assertIn(b"offline: set OPENAI_API_KEY", output)
            env = {**self.env, "CIB_CODEX": str(agent)}
            code, output = self.terminal_run("-m", "turns", env=env, keys=b"one\n/quit\n")
            self.assertEqual(code, 0, output)
            self.assertIn(b"assistant  1 one", output)

            def call(*args, stdin=""):
                return subprocess.run([BINARY, *args], env=env, input=stdin,
                                      capture_output=True, text=True, timeout=10)

            for args in (("login",), ("--yolo3",), ("resume", "--last"), ("app-server", "--bad")):
                result = call(*args)
                self.assertEqual(result.returncode, 2, result)
                self.assertFalse(result.stdout)
            for args in (("one",), ("-m", "turns", "one"), ("--", "login"), ("-",)):
                short = call(*args, stdin="one")
                self.assertEqual(short.returncode, 0, short)
                self.assertEqual(short.stdout, call("exec", *args, stdin="one").stdout)

            session = Path(tmp) / "session"
            self.assertEqual(call("resume", session).returncode, 2)
            self.assertFalse(session.exists())
            session.mkdir(mode=0o700)
            self.assertEqual(call("resume", session).returncode, 2)
            self.assertEqual(call("chat", "--session", session, "-m", "turns", stdin="one\n").stdout, "1 one\n")
            resumed = call("resume", session, stdin="two\n")
            self.assertEqual(resumed.returncode, 0, resumed)
            self.assertEqual(resumed.stdout, "3 two\n")

            parent = session / "cib-history.json"
            original = parent.read_bytes()
            branch = Path(tmp) / "branch"
            forked = call("fork", session, "--session", branch, stdin="three\n")
            self.assertEqual(forked.returncode, 0, forked)
            self.assertEqual(forked.stdout, "5 three\n")
            self.assertEqual(branch.stat().st_mode & 0o077, 0)
            self.assertEqual(call("resume", branch, stdin="four\n").stdout, "7 four\n")
            self.assertEqual(parent.read_bytes(), original)
            self.assertEqual(call("fork", branch, "--session", session).returncode, 2)
            self.assertEqual(parent.read_bytes(), original)
            untouched = Path(tmp) / "untouched"
            copied = call("fork", session, "--session", untouched, "-m", "override")
            self.assertEqual(copied.returncode, 0, copied)
            saved = json.loads((untouched / "cib-history.json").read_text())
            self.assertEqual(saved["model"], "override")
            self.assertEqual(saved["turns"], json.loads(original)["turns"])
            invalid = Path(tmp) / "invalid"
            alias = Path(tmp) / "alias"
            alias.symlink_to(session, target_is_directory=True)
            self.assertEqual(call("fork", alias, "--session", invalid).returncode, 2)
            parent.write_text('{"version":1,"model":"x","turns":[{"role":"user","content":"x"}]}')
            self.assertEqual(call("fork", session, "--session", invalid).returncode, 2)
            self.assertFalse(invalid.exists())

    def test_bare_terminal_without_backend_or_key(self):
        code, output = self.terminal_run(env={"PATH": "/nonexistent"}, keys=b"/quit\n")
        self.assertEqual(code, 0, output)
        self.assertIn(b"offline: set OPENAI_API_KEY", output)
        self.assertTrue(output.endswith(b"\x1b[?1049l"), output)

    def test_native_tui_turn(self):
        code, output = self.terminal_run(
            "tui", "-m", "turns", env=self.env, keys=b"one\n/plan\n/quit\n"
        )
        self.assertEqual(code, 0, output)
        self.assertIn(b"\x1b[?1049h", output)
        self.assertIn(b"assistant  1 one", output)
        self.assertIn("turns · plan".encode(), output)
        self.assertTrue(output.endswith(b"\x1b[?1049l"), output)

    def test_alternate_screen(self):
        code, data = self.terminal_run(
            "chat", "--alt-screen", "-m", "turns", rows=3,
            env=self.env, keys=b"one\n/clear\n/quit\n",
        )
        self.assertEqual(code, 0, data)
        self.assertIn(b"\x1b[?1049h", data)
        self.assertIn(b"assistant  1 one", data)
        self.assertNotIn(b"user  one", data)
        self.assertTrue(data.endswith(b"\x1b[?1049l"), data)

    def test_bare_editor(self):
        code, data = self.terminal_run(
            env={**self.env, "OPENAI_MODEL": "turns"},
            keys="oe\x1b[Dn\n\x1b[A!\n\x04".encode(),
        )
        self.assertEqual(code, 0, data)
        self.assertIn(b"assistant  1 one", data)
        self.assertIn(b"assistant  3 one!", data)
        self.assertTrue(data.endswith(b"\x1b[?2004l\x1b[?1049l"), data)

    def test_model_control(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "session"
            r = subprocess.run(
                [BINARY, "chat", "--session", folder, "-m", "turns"],
                input="/model\n/model override\n/model two words\nhello\n/quit\n",
                env=self.env,
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )
            self.assertEqual(r.stdout, "override hello\n")
            self.assertIn("model turns", r.stderr)
            self.assertIn("invalid model", r.stderr)
            data = json.loads((folder / "cib-history.json").read_text())
            self.assertEqual(data["model"], "override")
            self.assertEqual(len(data["turns"]), 2)

    def test_chat(self):
        r = subprocess.run(
            [BINARY, "chat", "--alt-screen", "-m", "turns"],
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
