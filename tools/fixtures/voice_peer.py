#!/usr/bin/python3 -I
"""Local control pipe peer for WebRTC tests; no audio, media runtime or network."""

import json
import os
from pathlib import Path
import struct
import sys
import time


def send(kind, **body):
    frame = json.dumps({"type": kind, **body}, separators=(",", ":")).encode()
    sys.stdout.buffer.write(struct.pack(">I", len(frame)) + frame)
    sys.stdout.buffer.flush()


def wait():
    start = time.monotonic()
    while not Path("release").exists():
        assert time.monotonic() - start < 8
        time.sleep(0.005)


def main():
    assert os.environ["GST_PLUGIN_PATH"] == ""
    assert os.environ["GST_REGISTRY"] == "/dev/null"
    assert os.environ.get("ALSA_PLUGIN_DIR") != "/parent/plugins"
    assert "CIB_PRIVATE_PROBE" not in os.environ
    assert os.environ["PIPEWIRE_REMOTE"] == "fixture"
    Path("helper-pid").write_text(str(os.getpid()))
    history = []
    audio = False
    source = sys.stdin.buffer
    while raw := source.read(4):
        length, = struct.unpack(">I", raw)
        assert 0 < length <= 128 * 1024
        message = json.loads(source.read(length))
        kind = message["type"]
        if kind == "hello":
            assert message["buildCommit"] == "0123456789abcdef0123456789abcdef01234567"
            assert message["protocol"] == 1
            send("ready")
        elif kind == "listDevices":
            assert message["kind"] == "input"
            send("deviceList", devices=[dict(name="Interface", channels=16, isDefault=True)])
        elif kind == "initializeRuntime":
            Path("initializing").touch()
            if Path("fail-initialization").exists():
                sys.stderr.buffer.write(b"synthetic private runtime diagnostic" * 4096)
                return 23
            if Path("hold-initialization").exists():
                wait()
            send("runtimeReady")
        elif kind == "claimVoice":
            assert bytes(message["lockPath"]["Unix"]) == os.fsencode(Path.cwd() / "voice.lock")
            send("voiceClaimed")
        elif kind == "startTransport":
            send("offer", sdp="synthetic-offer")
        elif kind == "applyAnswer":
            assert message["sdp"] == "synthetic-answer"
            assert message["bootstrap"] == dict(thread_id="thread-1", model="voice")
            Path("answer").touch()
            wait()
            if Path("negotiation-timeout").exists():
                send("transportTimedOut")
                time.sleep(10)
                return 24
            send("transportReady")
        elif kind == "openDevices":
            Path("input-selection").write_text(json.dumps(message["selection"]))
            if Path("fail-devices").exists():
                return 25
            send("devicesOpened")
        elif kind == "setAudioControls":
            history.append(message["controls"])
            Path("controls").write_text(json.dumps(history))
            audio = True
            send("audioControlsApplied")
        elif kind == "inspectAudio":
            if Path("exit").exists():
                return 0
            send("audioState", state=dict(microphonePeak=123 if audio else 0, speakerPeak=456 if audio else 0))
        elif kind == "close":
            send("closed")
            return 0
        else:
            return 32
    return 0


if __name__ == "__main__":
    sys.exit(main())
