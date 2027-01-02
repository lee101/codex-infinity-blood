"""Compare codex-utils-audio decoding, WAV/MP3/M4A/OGG/WebM duration, caching, token estimates and placeholders against Rust."""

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


def mp3_frame(bitrate_idx=9, sr_idx=0, pad=0, channel_mode=0, payload_override=None):
    # MPEG1 (version=3), Layer III (layer=1), no CRC (prot=1): 0xFF 0xFB
    b0 = 0xFF
    b1 = 0xFB
    b2 = ((bitrate_idx & 0xF) << 4) | ((sr_idx & 0x3) << 2) | ((pad & 1) << 1)
    b3 = (channel_mode & 0x3) << 6
    kbps_tbl = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]
    sr_tbl = [44100, 48000, 32000]
    kbps = kbps_tbl[bitrate_idx]
    sr = sr_tbl[sr_idx]
    frame_len = (144 * kbps * 1000) // sr + pad
    buf = bytearray(frame_len)
    buf[0] = b0
    buf[1] = b1
    buf[2] = b2
    buf[3] = b3
    if payload_override:
        off, data = payload_override
        buf[off:off + len(data)] = data
    return bytes(buf)


def mp3_cbr(num_frames=20, bitrate_idx=9, sr_idx=1):
    return b"".join(mp3_frame(bitrate_idx=bitrate_idx, sr_idx=sr_idx) for _ in range(num_frames))


def mp3_mixed_bitrate():
    # Alternating 128kbps (idx=9) and 192kbps (idx=11) at 48kHz, 20 frames
    frames = []
    for i in range(20):
        idx = 9 if (i % 2 == 0) else 11
        frames.append(mp3_frame(bitrate_idx=idx, sr_idx=1))
    return b"".join(frames)


def mp3_xing(tag=b"Xing", total_frames=100, sr_idx=1):
    # Stereo MPEG1 L3 -> side_info_len=32 -> offset=36
    xing_payload = tag + struct.pack(">II", 0x00000001, total_frames)
    f0 = mp3_frame(bitrate_idx=9, sr_idx=sr_idx, channel_mode=0, payload_override=(36, xing_payload))
    f1 = mp3_frame(bitrate_idx=9, sr_idx=sr_idx, channel_mode=0)
    return f0 + f1


def mp3_vbri(total_frames=85, sr_idx=1):
    # VBRI at offset 36, version=1, delay=0, quality=0, num_bytes=12345, num_frames=total_frames, 26+ bytes total
    vbri_payload = b"VBRI" + struct.pack(">HHHIIHHH", 1, 0, 0, 12345, total_frames, 0, 1, 2) + b"\x00\x00"
    f0 = mp3_frame(bitrate_idx=9, sr_idx=sr_idx, channel_mode=0, payload_override=(36, vbri_payload))
    f1 = mp3_frame(bitrate_idx=9, sr_idx=sr_idx, channel_mode=0)
    return f0 + f1


def mp4_box(kind, payload):
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def m4a_standard(timescale=48000, duration=48000):
    ftyp = mp4_box(b"ftyp", b"M4A " + struct.pack(">I", 0) + b"M4A isom")
    tkhd = mp4_box(b"tkhd", struct.pack(">I", 0) + b"\x00" * 8 + struct.pack(">I", 1) + b"\x00" * 68)
    mdhd = mp4_box(b"mdhd", struct.pack(">IIIIII", 0, 0, 0, timescale, duration, 0))
    hdlr = mp4_box(b"hdlr", struct.pack(">I", 0) + b"\x00\x00\x00\x00soun" + b"\x00" * 12 + b"Sound\x00")
    # Minimal esds with AAC-LC 48kHz (freq_idx=3 -> 0x11 0x90)
    asc = bytes([0x11, 0x90])
    esds_body = (
        struct.pack(">I", 0)
        + bytes([0x03, 21, 0x00, 0x01, 0x00, 0x04, 13, 0x40, 0x15, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x05, len(asc)])
        + asc
    )
    esds = mp4_box(b"esds", esds_body)
    mp4a = mp4_box(b"mp4a", b"\x00" * 6 + struct.pack(">H", 1) + b"\x00" * 8 + struct.pack(">HH", 2, 16) + b"\x00" * 4 + struct.pack(">I", timescale << 16) + esds)
    stsd = mp4_box(b"stsd", struct.pack(">II", 0, 1) + mp4a)
    stts = mp4_box(b"stts", struct.pack(">IIII", 0, 1, 1, duration))
    stsc = mp4_box(b"stsc", struct.pack(">IIIII", 0, 1, 1, 1, 1))
    stsz = mp4_box(b"stsz", struct.pack(">IIII", 0, 0, 1, 4))
    stco = mp4_box(b"stco", struct.pack(">III", 0, 1, 0))
    stbl = mp4_box(b"stbl", stsd + stts + stsc + stsz + stco)
    minf = mp4_box(b"minf", stbl)
    mdia = mp4_box(b"mdia", mdhd + hdlr + minf)
    trak = mp4_box(b"trak", tkhd + mdia)
    mvhd = mp4_box(b"mvhd", struct.pack(">IIIIII", 0, 0, 0, timescale, duration, 0x00010000) + b"\x00" * 76 + struct.pack(">I", 2))
    moov = mp4_box(b"moov", mvhd + trak)
    mdat = mp4_box(b"mdat", b"\x00\x00\x00\x00")
    return ftyp + moov + mdat


def ogg_crc32(data):
    crc = 0
    for b in data:
        crc ^= b << 24
        for _ in range(8):
            if crc & 0x80000000:
                crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF
            else:
                crc = (crc << 1) & 0xFFFFFFFF
    return crc


def ogg_page(payload, granule, serial, seq, header_type):
    segs = []
    rem = len(payload)
    while rem >= 255:
        segs.append(255)
        rem -= 255
    segs.append(rem)
    hdr = (
        b"OggS"
        + bytes([0, header_type])
        + struct.pack("<QIIIB", granule, serial, seq, 0, len(segs))
        + bytes(segs)
    )
    page = bytearray(hdr + payload)
    crc = ogg_crc32(page)
    struct.pack_into("<I", page, 22, crc)
    return bytes(page)


def ogg_opus(granule=48312, pre_skip=312):
    opus_head = b"OpusHead" + struct.pack("<BBHIHB", 1, 1, pre_skip, 48000, 0, 0)
    opus_tags = b"OpusTags" + struct.pack("<II", 4, 0) + b"test"
    # Valid 20ms SILK Opus packet (TOC=0x08 -> config 1, 960 samples @ 48kHz, 1 frame)
    pkt = bytes([0x08, 0x00, 0x00])
    return (
        ogg_page(opus_head, 0, 1, 0, 0x02)
        + ogg_page(opus_tags, 0, 1, 1, 0x00)
        + ogg_page(pkt, granule, 1, 2, 0x04)
    )


def ebml_vint_size(n):
    if n < 0x7F:
        return bytes([0x80 | n])
    if n < 0x3FFF:
        return struct.pack(">H", 0x4000 | n)
    return struct.pack(">I", 0x10000000 | n)


def ebml_elem(eid, payload):
    return eid + ebml_vint_size(len(payload)) + payload


def webm_opus(packets, unknown_sizes=False, extra_audio_track=False):
    ebml_body = (
        ebml_elem(b"\x42\x86", b"\x01")
        + ebml_elem(b"\x42\x82", b"webm")
        + ebml_elem(b"\x42\x87", b"\x04")
        + ebml_elem(b"\x42\x85", b"\x02")
    )
    ebml_hdr = ebml_elem(b"\x1A\x45\xDF\xA3", ebml_body)
    info = ebml_elem(b"\x15\x49\xA9\x66", ebml_elem(b"\x2A\xD7\xB1", struct.pack(">I", 1000000)))
    opus_head = b"OpusHead" + struct.pack("<BBHIHB", 1, 1, 0, 48000, 0, 0)
    audio_cfg = ebml_elem(b"\xE1", ebml_elem(b"\xB5", struct.pack(">f", 48000.0)) + ebml_elem(b"\x9F", b"\x01"))
    track1 = ebml_elem(
        b"\xAE",
        ebml_elem(b"\xD7", b"\x01")
        + ebml_elem(b"\x73\xC5", b"\x01")
        + ebml_elem(b"\x83", b"\x02")
        + ebml_elem(b"\x86", b"A_OPUS")
        + ebml_elem(b"\x63\xA2", opus_head)
        + audio_cfg,
    )
    tracks_body = track1
    if extra_audio_track:
        track2 = ebml_elem(
            b"\xAE",
            ebml_elem(b"\xD7", b"\x02")
            + ebml_elem(b"\x73\xC5", b"\x02")
            + ebml_elem(b"\x83", b"\x02")
            + ebml_elem(b"\x86", b"A_OPUS")
            + ebml_elem(b"\x63\xA2", opus_head)
            + audio_cfg,
        )
        tracks_body += track2
    tracks = ebml_elem(b"\x16\x54\xAE\x6B", tracks_body)

    clusters = b""
    for idx, pkt in enumerate(packets):
        sblock = ebml_elem(b"\xA3", bytes([0x81, 0x00, 0x00, 0x80]) + pkt)
        cbody = ebml_elem(b"\xE7", struct.pack(">H", idx * 20)) + sblock
        if unknown_sizes:
            clusters += b"\x1F\x43\xB6\x75\xFF" + cbody
        else:
            clusters += ebml_elem(b"\x1F\x43\xB6\x75", cbody)

    seg_body = info + tracks + clusters
    if unknown_sizes:
        return ebml_hdr + b"\x18\x53\x80\x67\x01\xFF\xFF\xFF\xFF\xFF\xFF\xFF" + seg_body
    return ebml_hdr + ebml_elem(b"\x18\x53\x80\x67", seg_body)


# Minimal 0.1s real FFmpeg-encoded container fixtures (deterministic, offline).
B64_M4A_STD = "AAAAHGZ0eXBNNEEgAAACAE00QSBpc29taXNvMgAAAAhmcmVlAAAAMW1kYXTeAgBMYXZjNjAuMzEuMTAyAAIwQA4BGCAHARggBwEYIAcBGCAHARggBwAAAxNtb292AAAAbG12aGQAAAAAAAAAAAAAAAAAAAPoAAAAZAABAAABAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAACPXRyYWsAAABcdGtoZAAAAAMAAAAAAAAAAAAAAAEAAAAAAAAAZAAAAAAAAAAAAAAAAQEAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAACRlZHRzAAAAHGVsc3QAAAAAAAAAAQAAAGQAAAQAAAEAAAAAAbVtZGlhAAAAIG1kaGQAAAAAAAAAAAAAAAAAALuAAAAWwFXEAAAAAAAtaGRscgAAAAAAAAAAc291bgAAAAAAAAAAAAAAAFNvdW5kSGFuZGxlcgAAAAFgbWluZgAAABBzbWhkAAAAAAAAAAAAAAAkZGluZgAAABxkcmVmAAAAAAAAAAEAAAAMdXJsIAAAAAEAAAEkc3RibAAAAGpzdHNkAAAAAAAAAAEAAABabXA0YQAAAAAAAAABAAAAAAAAAAAAAQAQAAAAALuAAAAAAAA2ZXNkcwAAAAADgICAJQABAASAgIAXQBUAAAAAAH0AAAAKjwWAgIAFEYhW5QAGgICAAQIAAAAgc3R0cwAAAAAAAAACAAAABQAABAAAAAABAAACwAAAABxzdHNjAAAAAAAAAAEAAAABAAAABgAAAAEAAAAsc3RzegAAAAAAAAAAAAAABgAAABUAAAAEAAAABAAAAAQAAAAEAAAABAAAABRzdGNvAAAAAAAAAAEAAAAsAAAAGnNncGQBAAAAcm9sbAAAAAIAAAAB//8AAAAcc2JncAAAAAByb2xsAAAAAQAAAAYAAAABAAAAYnVkdGEAAABabWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAbWRpcmFwcGwAAAAAAAAAAAAAAAAtaWxzdAAAACWpdG9vAAAAHWRhdGEAAAABAAAAAExhdmY2MC4xNi4xMDA="
B64_M4A_FRAG = "AAAAHGZ0eXBNNEEgAAACAE00QSBpc282aXNvNQAAAqltb292AAAAbG12aGQAAAAAAAAAAAAAAAAAAAPoAAAAAAABAAABAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAABq3RyYWsAAABcdGtoZAAAAAMAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAQEAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAUdtZGlhAAAAIG1kaGQAAAAAAAAAAAAAAAAAALuAAAAAAFXEAAAAAAAtaGRscgAAAAAAAAAAc291bgAAAAAAAAAAAAAAAFNvdW5kSGFuZGxlcgAAAADybWluZgAAABBzbWhkAAAAAAAAAAAAAAAkZGluZgAAABxkcmVmAAAAAAAAAAEAAAAMdXJsIAAAAAEAAAC2c3RibAAAAGpzdHNkAAAAAAAAAAEAAABabXA0YQAAAAAAAAABAAAAAAAAAAAAAQAQAAAAALuAAAAAAAA2ZXNkcwAAAAADgICAJQABAASAgIAXQBUAAAAAAH0AAAB9AAWAgIAFEYhW5QAGgICAAQIAAAAQc3R0cwAAAAAAAAAAAAAAEHN0c2MAAAAAAAAAAAAAABRzdHN6AAAAAAAAAAAAAAAAAAAAEHN0Y28AAAAAAAAAAAAAAChtdmV4AAAAIHRyZXgAAAAAAAAAAQAAAAEAAAAAAAAAAAAAAAAAAABidWR0YQAAAFptZXRhAAAAAAAAACFoZGxyAAAAAAAAAABtZGlyYXBwbAAAAAAAAAAAAAAAAC1pbHN0AAAAJal0b28AAAAdZGF0YQAAAAEAAAAATGF2ZjYwLjE2LjEwMAAAAJRtb29mAAAAEG1maGQAAAAAAAAAAQAAAHx0cmFmAAAAHHRmaGQAAgA4AAAAAQAABAAAAAAVAgAAAAAAABR0ZmR0AQAAAAAAAAAAAAAAAAAARHRydW4AAAMBAAAABgAAAJwAAAQAAAAAFQAABAAAAAAEAAAEAAAAAAQAAAQAAAAABAAABAAAAAAEAAACwAAAAAQAAAAxbWRhdN4CAExhdmM2MC4zMS4xMDIAAjBADgEYIAcBGCAHARggBwEYIAcBGCAHAAAAQ21mcmEAAAArdGZyYQEAAAAAAAABAAAAAAAAAAEAAAAAAAAAAAAAAAAAAALFAQEBAAAAEG1mcm8AAAAAAAAAQw=="
B64_OGG_OPUS = "T2dnUwACAAAAAAAAAABM26ZFAAAAAIXqtIYBE09wdXNIZWFkAQE4AYC7AAAAAABPZ2dTAAAAAAAAAAAAAEzbpkUBAAAAQlpdcAE+T3B1c1RhZ3MNAAAATGF2ZjYwLjE2LjEwMAEAAAAdAAAAZW5jb2Rlcj1MYXZjNjAuMzEuMTAyIGxpYm9wdXNPZ2dTAAT4EwAAAAAAAEzbpkUCAAAAgbxZmAYPERISEhJ4C+TBNuzFjYxJRpmkJrB4B8lyJ+FE6lXx8MDV3elSYHgHyXnIyVfAohIj+u9n82TA4HgHyXnIyVfAohIj+u9n82TA4HgHyXnIyVfAohIj+u9n82TA4HgHyXnIyVfAohIj+u9n82TA4A=="
B64_WEBM_OPUS = "GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQRChYECGFOAZwEAAAAAAAJ4EU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHYTbuMU6uEElTDZ1OsggFCTbuMU6uEHFO7a1OsggJi7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsirXsYMPQkBNgI1MYXZmNjAuMTYuMTAwV0GNTGF2ZjYwLjE2LjEwMESJiEBbAAAAAAAAFlSua+WuAQAAAAAAAFzXgQFzxYgxeaXpJw4vKpyBACK1nIN1bmSIgQCGhkFfT1BVU1aqg2MuoFa7hATEtACDgQLhkZ+BAbWIQOdwAAAAAABiZIEQY6KTT3B1c0hlYWQBATgBgLsAAAAAABJUw2f9c3OgY8CAZ8iaRaOHRU5DT0RFUkSHjUxhdmY2MC4xNi4xMDBzc9djwItjxYgxeaXpJw4vKmfIokWjh0VOQ09ERVJEh5VMYXZjNjAuMzEuMTAyIGxpYm9wdXNnyKFFo4hEVVJBVElPTkSHkzAwOjAwOjAwLjEwODAwMDAwMAAfQ7Z1QJjngQCjk4EAAIB4C+TBNuzFjYxJRpmkJrCjlYEAFYB4B8lyJ+FE6lXx8MDV3elSYKOWgQApgHgHyXnIyVfAohIj+u9n82TA4KOWgQA9gHgHyXnIyVfAohIj+u9n82TA4KOWgQBRgHgHyXnIyVfAohIj+u9n82TA4KCfoZaBAGUAeAfJecjJV8CiEiP672fzZMDgdaKEAM3+YBxTu2uRu4+zgQC3iveBAfGCAcTwgQM="
B64_WEBM_STREAM = "GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQRChYECGFOAZwH/////////EU2bdKtNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHYTbuMU6uEElTDZ1OsggFC7AEAAAAAAABoAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsirXsYMPQkBNgI1MYXZmNjAuMTYuMTAwV0GNTGF2ZjYwLjE2LjEwMESJiEBZAAAAAAAAFlSua+WuAQAAAAAAAFzXgQFzxYjv8oBIkjwyupyBACK1nIN1bmSIgQCGhkFfT1BVU1aqg2MuoFa7hATEtACDgQLhkZ+BAbWIQOdwAAAAAABiZIEQY6KTT3B1c0hlYWQBATgBgLsAAAAAABJUw2fZc3OgY8CAZ8iaRaOHRU5DT0RFUkSHjUxhdmY2MC4xNi4xMDBzc7NjwItjxYjv8oBIkjwyumfIokWjh0VOQ09ERVJEh5VMYXZjNjAuMzEuMTAyIGxpYm9wdXMfQ7Z1QJjngQCjk4EAAIB4C+TBNuzFjYxJRpmkJrCjlYEAFYB4B8lyJ+FE6lXx8MDV3elSYKOWgQApgHgHyXnIyVfAohIj+u9n82TA4KOWgQA9gHgHyXnIyVfAohIj+u9n82TA4KOWgQBRgHgHyXnIyVfAohIj+u9n82TA4KCfoZaBAGUAeAfJecjJV8CiEiP672fzZMDgdaKEAM3+YA=="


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

    # Real valid fixtures for ALL 5 containers: WAV, MP3, M4A (std + fragmented), OGG, WebM (std + streaming)
    mp3_cbr_bytes = mp3_cbr(20, bitrate_idx=9, sr_idx=1)
    mp3_mixed_bytes = mp3_mixed_bitrate()
    mp3_xing_bytes = mp3_xing(b"Xing", total_frames=100, sr_idx=1)
    mp3_info_bytes = mp3_xing(b"Info", total_frames=64, sr_idx=0)
    mp3_vbri_bytes = mp3_vbri(total_frames=85, sr_idx=1)
    m4a_std_bytes = base64.b64decode(B64_M4A_STD)
    m4a_frag_bytes = base64.b64decode(B64_M4A_FRAG)
    ogg_opus_bytes = base64.b64decode(B64_OGG_OPUS)
    webm_opus_bytes = base64.b64decode(B64_WEBM_OPUS)
    webm_streaming_bytes = base64.b64decode(B64_WEBM_STREAM)
    webm_multi_audio_bytes = webm_opus([bytes([0x08, 0x00])], extra_audio_track=True)

    valid_urls = [
        data_url("audio/wav", valid_wav),
        data_url("audio/x-wav", bytes(streamed_wav)),
        data_url("audio/wav", bytes(short_riff)),
        data_url("audio/wav", bytes(float16_bad)),
        data_url("audio/x-wav", bytes(finite_overflow)),
        data_url("audio/mpeg", mp3_cbr_bytes),
        data_url("audio/mp3", mp3_mixed_bytes),
        data_url("audio/mpeg", mp3_xing_bytes),
        data_url("audio/mpeg", mp3_info_bytes),
        data_url("audio/mpeg", mp3_vbri_bytes),
        data_url("audio/mp4", m4a_std_bytes),
        data_url("audio/m4a", m4a_frag_bytes),
        data_url("audio/ogg", ogg_opus_bytes),
        data_url("audio/webm", webm_opus_bytes),
        data_url("audio/webm", webm_streaming_bytes),
        data_url("audio/webm", webm_multi_audio_bytes),
        # Unrecognized payloads under valid MIME types
        data_url("audio/wav", b"not audio"),
        data_url("audio/mpeg", b"\x00" * 48_000),
        data_url("audio/mp3", b"abc"),
        data_url("audio/m4a", b"abc"),
        data_url("audio/ogg", b"abc"),
        data_url("audio/webm", b"abc"),
    ]
    invalid_urls = [
        "data:audio/flac;base64,YXVkaW8=",
        "data:audio/wav;base64,%%%",
        "data:audio/wav,not-base64",
        "data:audio/wav;base64,",
        "data:;base64,YXVkaW8=",
        "data:audio/wav;base64",
        "https://example.com/audio.mp3",
        "",
    ]

    for url in valid_urls + invalid_urls:
        yield "decode", url
        yield "decode_strict", url
        yield "prepare_inline", url
        yield "estimates", url

    # Repeat a valid URL to exercise cache hit path in estimates!
    yield "estimates", valid_urls[0]
    yield "estimates", data_url("audio/webm", webm_opus_bytes)
    yield "estimates", data_url("audio/mpeg", mp3_xing_bytes)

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
