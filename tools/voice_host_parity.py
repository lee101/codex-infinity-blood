"""Compare codex-voice-host in Blood against Rust codex-realtime-webrtc & voice-host reference oracle."""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import caps_for
from package_consumer import build_consumer
from protocol_behavior_parity import compare_batch
from protocol_wire_parity import compact
from rust_oracle import compile_oracle


def frame(obj) -> bytes:
    payload = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(payload)) + payload


def logic_cases():
    # 1. InputChannel f32 & i16 mixing, dedup, validation
    yield ("input_channel_f32", {"selected": [1], "channels": 16, "frame": [0.25, 0.0, 0.8, 0.7] + [0.0] * 12})
    yield ("input_channel_f32", {"selected": None, "channels": 2, "frame": [0.25, 0.75]})
    yield ("input_channel_f32", {"selected": [2, 1, 2], "channels": 4, "frame": [0.2, 0.6, 0.9, 0.9]})
    yield ("input_channel_f32", {"selected": [17], "channels": 16, "frame": [0.0] * 16})
    yield ("input_channel_f32", {"selected": None, "channels": 0, "frame": []})
    yield ("input_channel_f32", {"selected": [], "channels": 4, "frame": [0.0] * 4})
    yield ("input_channel_f32", {"selected": [0], "channels": 4, "frame": [0.0] * 4})
    yield ("input_channel_i16", {"selected": [2], "channels": 2, "frame": [0, 16384]})
    yield ("input_channel_i16", {"selected": [1, 2], "channels": 2, "frame": [-32768, 16384]})

    # 2. CaptureClock timestamp_at
    for freq, cb, cap, ticks in [
        (3_000_000, 0, 990_000_000, 1000 * 3000),
        (3_000_000, 0, 9_000_000_000, 1030 * 3000),
        (3_000_000, 0, 2_990_000_000, 9_000_001),
        (1_000, 1_100_000_000, 990_000_000, 1000),
        (0, 0, 0, 100),
        (10_000_000, 500_000_000, 1_000_000_000, 12_000_000),
    ]:
        yield ("clock", {"frequency": freq, "callbackNs": cb, "captureNs": cap, "ticks": ticks})

    # 3. CaptureBoundary state machine across mute/unmute generations
    yield (
        "boundary",
        {
            "events": [
                {"gen": 1, "cb": 100, "cap": 90},
                {"gen": 0, "cb": 1000, "cap": 990},
                {"gen": 0, "cb": 1010, "cap": 1000},
                {"gen": 0, "cb": 1020, "cap": 1010},
                {"gen": 0, "cb": 1030, "cap": 1005},
                {"gen": 0, "cb": 1040, "cap": 1030},
                {"gen": 2, "cb": 2000, "cap": 1500},
                {"gen": 2, "cb": 2010, "cap": 1600},
                {"gen": 2, "cb": 2020, "cap": 2009},
                {"gen": 2, "cb": 2030, "cap": 2010},
            ]
        },
    )

    # 4. bounded_stream_config across rates, channels, Linux vs non-Linux
    for ch, rate, mn, mx, is_linux in [
        (2, 48_000, 64, 8192, True),
        (2, 48_000, 64, 8192, False),
        (1, 16_000, 128, 4096, True),
        (1, 44_100, 128, 4096, True),
        (2, 96_000, 64, 8192, True),
        (2, 384_000, 64, 8192, True),
        (0, 48_000, 64, 8192, True),
        (33, 48_000, 64, 8192, True),
        (2, 4_000, 64, 8192, True),
        (2, 400_000, 64, 8192, True),
        (2, 48_000, 9000, 10000, True),
        (2, 8_000, 7900, 8192, True),
    ]:
        yield ("stream_config", {"channels": ch, "sampleRate": rate, "minFrames": mn, "maxFrames": mx, "isLinux": is_linux})

    # 5. Buffer capacity & playback limit
    for rate in (8_000, 16_000, 24_000, 44_100, 48_000, 96_000, 192_000):
        for is_linux in (True, False):
            yield ("buffer_cap", {"rate": rate, "isLinux": is_linux})

    # 6. SDP answer & ICE candidate validation
    base_sdp = "v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"
    yield (
        "sdp_candidates",
        {
            "sdp": base_sdp
            + "a=candidate:1 1 UDP 2122260223 127.0.0.1 50000 typ host\r\n"
            + "a=candidate:1 1 UDP 2122260223 127.0.0.1 50000 typ host\r\n"
            + "a=candidate:2 2 UDP 2122260222 127.0.0.1 50001 typ host\r\n"
            + "a=candidate:3 1 TCP 2122260221 127.0.0.1 50002 typ srflx\r\n"
        },
    )
    yield ("sdp_candidates", {"sdp": base_sdp + "".join(f"a=candidate:1 1 UDP 100 127.0.0.1 {50000 + i} typ host\r\n" for i in range(32))})
    yield ("sdp_candidates", {"sdp": base_sdp + "".join(f"a=candidate:1 1 UDP 100 127.0.0.1 {50000 + i} typ host\r\n" for i in range(33))})
    yield ("sdp_candidates", {"sdp": base_sdp + "a=candidate:not-valid\r\n"})
    yield ("sdp_candidates", {"sdp": ""})

    # 7. RTP packet marshaling
    for pt, seq, ts, ssrc, payload in [
        (111, 0, 0, 0, []),
        (111, 7, 1920, 0x12345678, [0xF8, 0xFF, 0xFE]),
        (111, 65535, 0xDEADBEEF, 0xCAFEBABE, [1, 2, 3, 4, 5, 6, 7, 8]),
    ]:
        yield ("rtp", {"pt": pt, "seq": seq, "ts": ts, "ssrc": ssrc, "payload": payload})

    # 8. AudioTrack 20 ms RTP source grid
    yield ("track_grid", {"timesMs": [1000, 1020, 1040, 1060]})
    yield ("track_grid", {"timesMs": [1000, 1075, 1095, 1200]})
    yield ("track_grid", {"timesMs": [1000, 1015, 1039, 1040]})

    # 9. Peak metering & ServiceFailure exit stages
    yield ("peak", {"samples": [0.0, 0.25, -0.5, 0.5]})
    yield ("peak", {"samples": [-1.5, 0.2, 2.0]})
    yield ("peak", {"samples": [0.0, 0.0]})
    yield ("exit_stages", {})


def run_cli_ipc_parity(blood_bin: Path, stage: Path) -> int:
    """Verify Blood voice_host_main CLI & framed IPC matches voice-host/src/main.rs wire contract & exit stages."""
    lock = stage / "blood.lock"
    cases = [
        ("build_commit", ["--build-commit"], b"", 0, b"dev\n"),
        ("invalid_arg", ["--bogus"], b"", 2, b""),
        ("two_args", ["a", "b"], b"", 2, b""),
        ("empty_eof", [], b"", 0, b""),
        (
            "hello_inspect_close",
            [],
            frame({"type": "hello", "protocol": 1, "buildCommit": "dev"})
            + frame({"type": "inspectAudio"})
            + frame({"type": "close"}),
            0,
            frame({"type": "ready"})
            + frame({"type": "audioState", "state": {"microphonePeak": 0, "speakerPeak": 0}})
            + frame({"type": "closed"}),
        ),
        ("bad_hello_proto", [], frame({"type": "hello", "protocol": 2, "buildCommit": "dev"}), 32, b""),
        ("bad_hello_commit", [], frame({"type": "hello", "protocol": 1, "buildCommit": "wrong"}), 32, b""),
        (
            "init_runtime_no_env",
            [],
            frame({"type": "hello", "protocol": 1, "buildCommit": "dev"}) + frame({"type": "initializeRuntime"}),
            23,
            frame({"type": "ready"}),
        ),
        (
            "apply_answer_before_transport",
            [],
            frame({"type": "hello", "protocol": 1, "buildCommit": "dev"})
            + frame({"type": "applyAnswer", "sdp": "v=0\r\n"}),
            24,
            frame({"type": "ready"}),
        ),
        (
            "open_devices_out_of_order",
            [],
            frame({"type": "hello", "protocol": 1, "buildCommit": "dev"})
            + frame({"type": "openDevices", "selection": {}}),
            32,
            frame({"type": "ready"}),
        ),
        (
            "controls_before_transport",
            [],
            frame({"type": "hello", "protocol": 1, "buildCommit": "dev"})
            + frame({"type": "setAudioControls", "controls": {"microphoneMuted": True, "speakerSuppressed": True}}),
            29,
            frame({"type": "ready"}),
        ),
        (
            "claim_voice_and_close",
            [],
            frame({"type": "hello", "protocol": 1, "buildCommit": "dev"})
            + frame({"type": "claimVoice", "lockPath": {"Unix": list(str(lock).encode())}})
            + frame({"type": "close"}),
            0,
            frame({"type": "ready"}) + frame({"type": "voiceClaimed"}) + frame({"type": "closed"}),
        ),
    ]
    env = {"HOME": str(stage), "LANG": "C", "PATH": os.environ.get("PATH", os.defpath)}
    for name, args, stdin_bytes, exp_rc, exp_stdout in cases:
        b = subprocess.run([str(blood_bin), "--voice-host-bin", *args], input=stdin_bytes, capture_output=True, env=env, timeout=15)
        if b.returncode != exp_rc or b.stdout != exp_stdout:
            raise ValueError(
                f"voice_host CLI/IPC diff on {name}:\n"
                f"  Expected: rc={exp_rc} stdout={exp_stdout!r}\n"
                f"  Blood:    rc={b.returncode} stdout={b.stdout!r}"
            )
    return len(cases)


def build_consumer_compat(stage, compiler):
    if Path("crates", "codex_voice_host").exists() and caps_for("codex_voice_host") != "[]":
        return build_consumer(
            stage,
            compiler,
            "voice_host_consumer.blood.in",
            "codex_voice_host",
            "codex_process_hardening",
            "codex_realtime_webrtc",
        )
    stage_src = Path(os.environ.get("CODEX_STAGE_DIR", "/nvme0n1-disk/tmp/stage_esp_vh"))
    stage.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage_src / "crates", stage / "crates", ignore=shutil.ignore_patterns("*tests.blood"))
    shutil.copyfile(stage_src / "package.lock", stage / "package.lock")
    ws = (stage_src / "workspace.blood").read_text()
    if '"."' not in ws:
        ws = ws.replace("members: [", 'members: [\n        ".",', 1)
    (stage / "workspace.blood").write_text(ws)
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", deps: [\n'
        '    Dep { name: "codex_voice_host", caps: [.Clock, .Env, .Fs, .Process, .Scheduler, .Stdio] }\n'
        '    Dep { name: "codex_process_hardening", caps: [] }\n'
        '    Dep { name: "codex_realtime_webrtc", caps: [.Clock, .Env, .Fs, .Process, .Scheduler, .Stdio] }\n'
        "] }\n"
    )
    shutil.copyfile(Path(__file__).parent / "voice_host_consumer.blood.in", stage / "main.blood")
    subprocess.run([compiler, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def main():
    root, compiler = sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="voice-host-parity-") as path:
        stage = Path(path).resolve()
        oracle = stage / "reference"
        compile_oracle(
            root,
            ["codex-realtime-webrtc"],
            Path(__file__).resolve().with_name("voice_host_oracle.rs"),
            oracle,
            extra=("serde_json",),
        )
        blood = build_consumer_compat(stage / "client", compiler)
        env = dict(HOME=str(stage), LANG="C", PATH=os.environ.get("PATH", os.defpath))
        rows = [op + " " + compact(data) for op, data in logic_cases()]
        failures, size, counts = compare_batch(oracle, blood, rows, env)
        if failures:
            for row, expected, result in failures[:10]:
                print(f"{row[:200]}\nRust:  {expected[:360]}\nBlood: {result[:360]}", file=sys.stderr)
            raise ValueError(f"voice_host: {len(failures)} of {size} logic checks differ")
        cli_count = run_cli_ipc_parity(blood, stage)
        accepted = sum(counts.values())
        print(
            f"voice_host: {size} logic + {cli_count} CLI/IPC = {size + cli_count} Rust comparisons, "
            f"{accepted + cli_count} accepted, {size - accepted} rejected, 0 diffs"
        )


if __name__ == "__main__":
    main()
