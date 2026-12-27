"""Check offline event replay with no backend or network client available."""

import json
import subprocess
import tempfile
from pathlib import Path

binary = Path("cib").resolve()


def replay(item, *args, status=0):
    with tempfile.TemporaryDirectory() as root:
        result = subprocess.run(
            [binary, "extension-item", *args],
            cwd=root,
            check=False,
            env={"HOME": root, "PATH": root, "CIB_CODEX": str(Path(root, "absent"))},
            input=item if isinstance(item, bytes) else json.dumps(item).encode(),
            capture_output=True,
            timeout=10,
        )
        assert result.returncode == status, result
        assert not list(Path(root).iterdir()), "replay wrote a file"
    if status:
        assert not result.stdout and result.stderr
        return
    return json.loads(result.stdout)


sleep = {"kind": "clock.sleep", "id": "timer", "durationMs": 2**64 - 1}
assert replay(sleep) == sleep
replay(sleep, "extra", status=2)
replay(b"\xff", status=2)
replay({"kind": "new.item", "id": "x"}, status=2)
replay({**sleep, "durationMs": -1}, status=2)
image = {
    "kind": "image_gen.generation",
    "id": "img",
    "status": "completed",
    "result": "YWJj",
    "savedPath": r"C:\images\x",
    "savedPathUri": "env://build/C:/images/x",
}
assert replay({**image, "imagegenRequestId": "internal", "imageMetadata": 17}) == {
    **image,
    "transparentBackground": None,
    "failure": None,
    "generationId": None,
    "revisedPrompt": None,
}
replay({**image, "savedPath": "../image"}, status=2)
search = {"kind": "web.search", "id": "s", "query": "q", "results": [None, {"x": 7}]}
assert replay({**search, "action": {"type": "future"}}) == {
    **search,
    "action": {"type": "other"},
}
print("Offline extension item replay passed")
