"""Verify Linux WebRTC host control without a microphone or a live peer."""

import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from package_consumer import build_consumer


def rust_fixture(stage, source):
    target = Path(os.environ.get("PARITY_TARGET_DIR", stage / "target")).resolve()
    artifacts = subprocess.check_output(
        ["cargo", "test", "--offline", "--no-run", "--locked", "-p", "codex-realtime-webrtc",
         "--test", "session_actor", "--target-dir", target, "--message-format=json"],
        cwd=source, text=True,
    )
    # The upstream integration test dispatches its helper in a constructor
    # when the binary is installed under its packaged voice-host name.
    fixture, = [
        Path(obj["executable"]) for obj in map(json.loads, artifacts.splitlines())
        if obj.get("executable") and obj["target"]["name"] == "session_actor"
    ]
    return fixture


def takeover(probe, stage):
    with subprocess.Popen([probe, "owner", stage]) as owner:
        try:
            deadline = time.monotonic() + 5
            while not (stage / "owner").exists():
                assert owner.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            assert (stage / "voice.call").stat().st_mode & 0o777 == 0o600
            with (stage / "voice.call").open("r+") as call, (stage / "voice.request").open("r+") as request:
                try:
                    fcntl.flock(call, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    raise AssertionError("voice owner did not hold the call lock")
                fcntl.flock(request, fcntl.LOCK_EX | fcntl.LOCK_NB)
                assert owner.wait(timeout=5) == 0
                fcntl.flock(call, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            if owner.poll() is None:
                owner.kill()


def scenario(probe, root, fixture, mode):
    path = root / "codex-resources/voice/bin/codex-voice-host"
    path.parent.mkdir(parents=True)
    if mode == "symlink":
        path.symlink_to(fixture.resolve())
    else:
        shutil.copyfile(fixture, path)
        path.chmod(0o755)
    flag = {"fail-init": "fail-initialization", "fail-devices": "fail-devices",
            "cancel": "hold-initialization", "negotiate": "negotiation-timeout"}
    if mode in flag:
        (root / flag[mode]).touch()
    env = {**os.environ, "GST_PLUGIN_PATH": "/parent/plugins", "ALSA_PLUGIN_DIR": "/parent/plugins",
           "CIB_PRIVATE_PROBE": "excluded", "PIPEWIRE_REMOTE": "fixture"}
    result = subprocess.run([probe, mode, root], env=env, timeout=12, capture_output=True)
    assert result.returncode == 0, (mode, result.returncode)
    assert not result.stdout and not result.stderr
    if mode == "symlink":
        assert not (root / "helper-pid").exists()
        return
    assert not Path("/proc", (root / "helper-pid").read_text()).exists()
    if mode == "devices":
        assert not (root / "initializing").exists()
    else:
        assert (root / "initializing").exists()
    if mode == "session":
        assert json.loads((root / "input-selection").read_text()) == {
            "microphone": "Interface", "speaker": None, "channel": [2],
        }
        assert json.loads((root / "controls").read_text()) == [
            dict(microphoneMuted=True, speakerSuppressed=True),
            dict(microphoneMuted=False, speakerSuppressed=True),
        ]


def main(blood, source=None):
    with tempfile.TemporaryDirectory(prefix="cib-rtc-") as directory:
        stage = Path(directory).resolve()
        probe = build_consumer(stage, blood, "voice_exchange.blood.in", "codex_realtime_webrtc",
                               "codex_utils_pty", "codex_install_context")
        takeover(probe, stage)
        modes = ["devices", "session", "fail-devices", "fail-init", "drop", "cancel", "symlink"]
        peer = Path(__file__).parent / "fixtures/voice_peer.py"
        for mode in [*modes, "negotiate"]:
            scenario(probe, stage / "fixture" / mode, peer, mode)
        if source:
            fixture = rust_fixture(stage, source)
            for mode in modes:
                scenario(probe, stage / "rust" / mode, fixture, mode)
    print(f"Voice control: lock takeover and 8 helper scenarios; Rust comparison: {bool(source)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
