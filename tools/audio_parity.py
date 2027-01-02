"""Compare codex-utils-audio decoding, WAV/streamed/short-RIFF duration, token estimates and placeholders against Rust."""

import base64
import struct

from native_parity import verify


def pcm16_wav(rate, frames):
    data_len = 2 * frames
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + data_len)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, rate, 2 * rate, 2, 16)
        + b"data"
        + struct.pack("<I", data_len)
    )
    return header + (b"\x00" * data_len)


def data_url(mime, payload):
    return f"data:{mime};base64,{base64.b64encode(payload).decode('ascii')}"


def cases():
    for dur in [None, [0, 0], [0, 1], [2, 0], [2, 1_000_000], [1200, 0], [999999, 0]]:
        yield "file_tokens", dur

    for payload in [b"a", b"ab", b"abc", b"audio"]:
        yield "data_url", ["audio/wav", list(payload)]

    valid_wav = pcm16_wav(24_000, 12_000)
    streamed_wav = bytearray(pcm16_wav(24_000, 12_000))
    streamed_wav[4:8] = b"\xff\xff\xff\xff"
    streamed_wav[40:44] = b"\xff\xff\xff\xff"
    streamed_wav[36:36] = b"LIST\x04\x00\x00\x00INFOJUNK\x01\x00\x00\x00x\x00"

    short_riff = bytearray(pcm16_wav(48_000, 4_800))
    short_riff[4:8] = struct.pack("<I", len(short_riff) - 12)

    float16_bad = bytearray(pcm16_wav(24_000, 2_400))
    float16_bad[4:8] = b"\xff\xff\xff\xff"
    float16_bad[20:22] = struct.pack("<H", 3)
    float16_bad[40:44] = b"\xff\xff\xff\xff"

    finite_overflow = bytearray(pcm16_wav(48_000, 4_800))
    finite_overflow[40:44] = b"\xff\xff\xff\xff"

    for sample in [valid_wav, bytes(streamed_wav), bytes(short_riff), bytes(float16_bad), b"not a wav"]:
        yield "wav_duration", list(sample[:4096])

    urls = [
        data_url("audio/wav", valid_wav),
        data_url("audio/x-wav", bytes(streamed_wav)),
        data_url("audio/wav", bytes(short_riff)),
        data_url("audio/wav", bytes(float16_bad)),
        data_url("audio/x-wav", bytes(finite_overflow)),
        data_url("audio/wav", b"not audio"),
        data_url("audio/mpeg", b"\x00" * 48_000),
        data_url("audio/mp3", b"abc"),
        data_url("audio/m4a", b"abc"),
        data_url("audio/ogg", b"abc"),
        data_url("audio/webm", b"abc"),
        "data:audio/flac;base64,YXVkaW8=",
        "data:audio/wav;base64,%%%",
        "data:audio/wav,not-base64",
        "data:audio/wav;base64,",
        "https://example.com/audio.mp3",
    ]
    for url in urls:
        yield "decode", url
        yield "prepare_inline", url
        yield "estimates", url

    yield "prepare_items", [
        {
            "type": "message",
            "role": "user",
            "content": [
                {"type": "input_audio", "file_id": "file_audio"},
                {"type": "input_audio", "audio_url": "data:audio/x-wav;base64,YXVkaW8="},
                {"type": "input_audio", "audio_url": "data:audio/flac;base64,YXVkaW8="},
                {"type": "input_audio", "audio_url": "https://example.com/audio.mp3"},
            ],
        },
        {
            "type": "function_call_output",
            "call_id": "call-1",
            "output": [
                {"type": "input_text", "text": "before"},
                {"type": "input_audio", "audio_url": "data:audio/mp3;base64,YXVkaW8="},
                {"type": "input_audio", "audio_url": "data:audio/wav,not-base64"},
            ],
        },
    ]


if __name__ == "__main__":
    verify(
        "audio",
        "codex-utils-audio",
        cases(),
        direct=("codex_protocol", "codex_utils_cache", "codex_utils_string"),
        extra=("codex-protocol",),
    )
