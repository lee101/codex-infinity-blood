"""Drive the original Rust bridge and an isolated Blood consumer on loopback."""

import base64
import select
import shutil
import subprocess
import sys
import tempfile
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

from trace_bridge_oracle import compile_oracle
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

HOST = "127.0.0.1"


def consumer(stage, blood):
    crate = Path("crates/codex_otel_trace_websocket")
    shutil.copytree(crate, stage / crate, ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile(
        Path(__file__).with_name("trace_bridge_consumer.blood.in"), stage / "main.blood"
    )
    (stage / "package.blood").write_text(
        'Package { name:"bridge_probe", entry:"bridge_probe.main", '
        'deps:[Dep { name:"codex_otel_trace_websocket", caps:[] }] }\n'
    )
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True, timeout=120)
    return stage / "probe"


@contextmanager
def bridge(binary, addr=f"{HOST}:0"):
    with subprocess.Popen(
        [binary, f"ws://{addr}"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as process:
        try:
            lines = []
            for _ in range(2):
                if not select.select([process.stdout], [], [], 5)[0]:
                    raise TimeoutError(f"bridge startup: {binary}")
                lines.append(process.stdout.readline().decode().strip())
            endpoint, ws = lines
            url = urlsplit(endpoint)
            assert endpoint == f"http://{HOST}:{url.port}/v1/traces" and url.port
            port = urlsplit(f"ws://{ws}").port
            assert ws == f"{HOST}:{port}" and port and port != url.port
            yield url, ws
            process.stdin.close()
            assert process.wait(timeout=5) == 0
        finally:
            if process.poll() is None:
                process.kill()


def websocket(addr, **kwargs):
    return connect(
        f"ws://{addr}/",
        proxy=None,
        compression=None,
        max_size=4194304,
        open_timeout=4,
        close_timeout=2,
        ping_interval=None,
        **kwargs,
    )


def request(client, method, path, body=None, **kwargs):
    client.request(method, path, body=body, **kwargs)
    response = client.getresponse()
    return response.status, response.getheader("Content-Type"), response.getheader("Allow"), response.read()


def exercise(binary):
    results = {}
    with bridge(binary) as (url, addr):
        conflict = subprocess.run(
            [binary, f"ws://{addr}"],
            input=b"",
            capture_output=True,
            timeout=5,
            check=False,
        )
        assert conflict.returncode > 0 and not conflict.stdout, conflict

        with closing(HTTPConnection(url.netloc, timeout=5)) as client:
            results["wrong path"] = request(client, "GET", "/")
            results["wrong method"] = request(client, "GET", url.path)
        with closing(HTTPConnection(addr, timeout=5)) as client:
            results["ws path"] = request(client, "GET", "/wrong")
            results["origin before routing"] = request(
                client, "GET", "/wrong", headers={"Origin": "null"}
            )
            results["ws origin"] = request(
                client, "GET", "/", headers={"Origin": "null"}
            )
            headers = {}
            results["upgrade method"] = request(client, "POST", "/")
            for field, value in [
                ("Connection", "Upgrade"),
                ("Upgrade", "websocket"),
                ("Sec-WebSocket-Key", base64.b64encode(b"the sample nonce").decode("ascii")),
                ("Sec-WebSocket-Version", "13"),
            ]:
                results["missing " + field] = request(client, "GET", "/", headers=headers)
                headers[field] = value
        try:
            with websocket(addr, origin="https://example.invalid"):
                raise AssertionError("WebSocket handshake with Origin succeeded")
        except InvalidStatus as rejection:
            results["upgrade origin"] = rejection.response.status_code

        with closing(HTTPConnection(url.netloc, timeout=5)) as client:
            results["disconnected"] = request(client, "POST", url.path, b"never replay")
            sock = client.sock
            assert sock is not None
            with websocket(addr) as first:
                assert first.ping(b"ready").wait(4), "missing pong"
                batch = b"\x00\xff\x80trace"
                results["binary"] = request(client, "POST", url.path, batch)
                assert first.recv(timeout=4) == batch, "binary batch mismatch or replay"
                with websocket(addr) as second:
                    assert second.ping(b"ready").wait(4), "second client missing pong"
                    first.send("ignored")
                    second.send(b"ignored")
                    chunks = [b'{"resourceSpans":', b"[]}", bytes(range(256))]
                    results["chunked"] = request(
                        client, "POST", url.path, iter(chunks), encode_chunked=True
                    )
                    for receiver in (first, second):
                        assert receiver.recv(timeout=4) == b"".join(chunks), (
                            "fanout mismatch"
                        )
                for size in (0, 125, 126, 65535, 65536, 2097152):
                    data = b"x" * size
                    results[f"length {size}"] = request(client, "POST", url.path, data)
                    assert first.recv(timeout=4) == data, f"bad {size}-byte batch"
                    assert client.sock is sock, "OTLP keepalive lost"
                results["oversize"] = request(client, "POST", url.path, b"x" * 2097153)
    with bridge(binary, addr) as (_, rebound):
        assert rebound == addr, "listener address changed"
    return results


def compare(stage, root, blood):
    expected = exercise(compile_oracle(stage, root))
    actual = exercise(consumer(stage, blood))
    for name, want in expected.items():
        if actual[name] != want:
            raise AssertionError((name, want, actual[name]))
    print(
        f"Matched {len(expected)} trace responses, binary fanout, ping, keepalive and rebinding"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("This comparison needs Python assertions enabled")
    with tempfile.TemporaryDirectory() as tmp:
        compare(Path(tmp), *sys.argv[1:])
