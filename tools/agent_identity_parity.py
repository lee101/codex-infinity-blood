"""Compare codex-agent-identity crypto, PKCS#8, NaCl sealed-box, RS256 JWKS, URLs, and ABOM against Rust."""

import base64
import hashlib
import json
import struct
import subprocess
import tempfile

from native_parity import verify

TEST_RSA_PEM = """-----BEGIN PRIVATE KEY-----
MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQDWpAXYypOsYAwO
bvBduMk/mxaoYDze0AZSzaSzLuIlcsl2EKDgC3AabhIWXh/qTGEJLOU3VB1e5mO9
FPbBlmIZSL3FQTbyt/hYutPFKfCou5PLmScw/TzILS3/RhT8UY9kxxZvXiEbTki9
mvxRuZFpVqDFJHwfitIjKZGhXDCYVKurPTrxetYZJg0h8sQBLKjkZ0BqqaTUkAsg
0eBgZAlXEzG3By8PGhUqYLt6W1Q3KYw0FmGy/gTyzH1g0ukGgSJvOd8SkNT8MbOs
zl5kKxDNqpuEE6UZ3jbuJ+5382d31w+rOAJRzbf7QVdI9+luCSwJcDACYPQ4WNBa
uCpV0ovpAgMBAAECggEAVu84LwZdqYN9XpswX8VoPYrjMm9IODapWQBRpQFoNyK2
1ksF3bjEPvA2Azk8U/l7k+vLKw22l6lY3EyRZPcz5GnB8xLm3ogE3mtNOp4yCyVu
RxhQ91aaN7mU17/a4BdorLi2LYVCg3zBmYociD1Q2AluNGsCmwPu+K7tfR2J0Sg8
NjqiTbDG1XDpR/icwgC9t6vh8lZpCHDhF4tbQfLLVLeA/OdcuzXDyMCXbmdVIdBQ
rm4aIFmr2e1/2ctTbCg85S6AGFTH+pSLjrwTzyvf+F6NW5uNjLQAQLFj+EznBDxj
Xdx90cySrjsKK6PVWQF4RiTvkSW8eWL7R6B2FZbGwQKBgQDuVQRj72hWloR7mbEL
aUEEv3pIXTMXWEsoMBNczos/1L1RnAN1AI44TurznasPZAWvQj+kVbLDR+TAeZrL
iA8HIWswQUI18hFmgKzSkwIXGtubcKVrgsKeS4lMDKCM/Ef6WAYdeq6ronoY5lCN
YrJFmGp81W5zcV7lyiycgbSiGwKBgQDmjWYf6pZjrK7Z+OJ3X1AZfi2vss15SCvL
3fPgzIDbViztpGyQhc3DQZIsBNIu0xZp/veGce9TEeTds2ro9NfdJFeou8+fC7Pq
sOsM3amGFFi+ZW/9BWyjZEM88bgWWAjqLHbpfHDxjAf5CSxddqxgHlbP0Ytyb1Vg
gmPDn9YKSwKBgQDbTi3hC35WFuDHn0/zcSHcDZmnFuOZeqyFyV83yfMGhGrEuqvP
sPgtRikajJ3IZsB4WZyYSidZXEFY/0z6NjOl2xF38MTNQPbT/FmK1q1Yt2UWrlv5
BvSwlk87RG9D7C0LZo4R+D7cPoDdgqjiwMvMEIkEX5zn641oI1ZTmWKuuwKBgQCD
KF+3unnRvHRAVoFnTZbA2fJdqMeRvogD04GhGlYX8V9f1hFY6nXTJaNlXVzA/J8c
r8ra9kgjJuPfZ+ljG58OFFW2DRohLcQtuHYPfK6rMzoFHqnl9EcIcMp7ijuionR3
29HOJFgQYgxLFXfit9d6WugiE+BTupiEbckZif13HwKBgE/lAlkVHP6YahOO2Ljc
J1bwkqKZTB5dHolX9A58e/xXnfZ5P8f3Z83+Izap3FwqQulk7b1WO1MQcHuVg2NN
5da0D4h2rYOXnbYIg0BVu4spQbaM6ewsp66b8+MzLOBvj8SzWdt1Oyw0q/MRyQAR
8U4M2TSWCKUY/A6sT4W8+mT9
-----END PRIVATE KEY-----
"""

TEST_JWKS_N = "1qQF2MqTrGAMDm7wXbjJP5sWqGA83tAGUs2ksy7iJXLJdhCg4AtwGm4SFl4f6kxhCSzlN1QdXuZjvRT2wZZiGUi9xUE28rf4WLrTxSnwqLuTy5knMP08yC0t_0YU_FGPZMcWb14hG05IvZr8UbmRaVagxSR8H4rSIymRoVwwmFSrqz068XrWGSYNIfLEASyo5GdAaqmk1JALINHgYGQJVxMxtwcvDxoVKmC7eltUNymMNBZhsv4E8sx9YNLpBoEibznfEpDU_DGzrM5eZCsQzaqbhBOlGd427ifud_Nnd9cPqzgCUc23-0FXSPfpbgksCXAwAmD0OFjQWrgqVdKL6Q"

ED25519_PKCS8_PREFIX = bytes([
    0x30, 0x2e, 0x02, 0x01, 0x00,
    0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70,
    0x04, 0x22, 0x04, 0x20,
])


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64s(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def sign_rs256_jwt(header: dict, payload: dict) -> str:
    h = b64u(json.dumps(header, separators=(",", ":")).encode())
    p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    msg = f"{h}.{p}".encode()
    with tempfile.NamedTemporaryFile("w", suffix=".pem") as pem_file:
        pem_file.write(TEST_RSA_PEM)
        pem_file.flush()
        sig = subprocess.check_output(
            ["openssl", "dgst", "-sha256", "-sign", pem_file.name],
            input=msg,
        )
    return f"{h}.{p}.{b64u(sig)}"


def unsigned_jwt(payload: dict) -> str:
    h = b64u(b'{"alg":"none","typ":"JWT"}')
    p = b64u(json.dumps(payload, separators=(",", ":")).encode())
    return f"{h}.{p}.{b64u(b'sig')}"


def jwks_doc(kid: str) -> dict:
    return {
        "keys": [{
            "kty": "RSA",
            "kid": kid,
            "use": "sig",
            "alg": "RS256",
            "n": TEST_JWKS_N,
            "e": "AQAB",
        }]
    }


# Minimal pure-Python NaCl crypto_box_seal generator so both Rust & Blood decrypt identical sealed ciphertexts.
def _rotl32(v, n):
    return ((v << n) | (v >> (32 - n))) & 0xFFFFFFFF


def _salsa_core(x):
    x = list(x)
    for _ in range(10):
        for a, b, c, d in [
            (0, 4, 8, 12), (5, 9, 13, 1), (10, 14, 2, 6), (15, 3, 7, 11),
            (0, 1, 2, 3), (5, 6, 7, 4), (10, 11, 8, 9), (15, 12, 13, 14),
        ]:
            x[b] ^= _rotl32((x[a] + x[d]) & 0xFFFFFFFF, 7)
            x[c] ^= _rotl32((x[b] + x[a]) & 0xFFFFFFFF, 9)
            x[d] ^= _rotl32((x[c] + x[b]) & 0xFFFFFFFF, 13)
            x[a] ^= _rotl32((x[d] + x[c]) & 0xFFFFFFFF, 18)
    return x


def _hsalsa20(key: bytes, inp: bytes) -> bytes:
    k = struct.unpack("<8I", key)
    n = struct.unpack("<4I", inp)
    x = _salsa_core([
        0x61707865, k[0], k[1], k[2], k[3], 0x3320646E,
        n[0], n[1], n[2], n[3],
        0x79622D32, k[4], k[5], k[6], k[7], 0x6B206574,
    ])
    return struct.pack("<8I", x[0], x[5], x[10], x[15], x[6], x[7], x[8], x[9])


def _salsa20_block(key: bytes, nonce8: bytes, counter: int) -> bytes:
    k = struct.unpack("<8I", key)
    n = struct.unpack("<2I", nonce8)
    init = [
        0x61707865, k[0], k[1], k[2], k[3], 0x3320646E,
        n[0], n[1], counter & 0xFFFFFFFF, (counter >> 32) & 0xFFFFFFFF,
        0x79622D32, k[4], k[5], k[6], k[7], 0x6B206574,
    ]
    x = _salsa_core(init)
    return struct.pack("<16I", *((x[i] + init[i]) & 0xFFFFFFFF for i in range(16)))


def _poly1305(key: bytes, msg: bytes) -> bytes:
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:32], "little")
    p = (1 << 130) - 5
    acc = 0
    for i in range(0, len(msg), 16):
        chunk = msg[i : i + 16]
        n = int.from_bytes(chunk + b"\x01", "little")
        acc = ((acc + n) * r) % p
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _x25519(k: bytes, u: bytes) -> bytes:
    p = (1 << 255) - 19
    scalar = bytearray(k)
    scalar[0] &= 248
    scalar[31] &= 127
    scalar[31] |= 64
    k_int = int.from_bytes(scalar, "little")
    u_int = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x1 = u_int % p
    x2, z2, x3, z3 = 1, 0, x1, 1
    swap = 0
    for t in range(254, -1, -1):
        kt = (k_int >> t) & 1
        swap ^= kt
        if swap:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = kt
        a = (x2 + z2) % p
        aa = (a * a) % p
        b = (x2 - z2) % p
        bb = (b * b) % p
        e = (aa - bb) % p
        c = (x3 + z3) % p
        d = (x3 - z3) % p
        da = (d * a) % p
        cb = (c * b) % p
        x3 = pow((da + cb) % p, 2, p)
        z3 = (x1 * pow((da - cb) % p, 2, p)) % p
        x2 = (aa * bb) % p
        z2 = (e * (aa + 121665 * e)) % p
    if swap:
        x2, x3 = x3, x2
        z2, z3 = z3, z2
    return ((x2 * pow(z2, p - 2, p)) % p).to_bytes(32, "little")


def nacl_seal_for_ed25519_seed(seed: bytes, eph_sk: bytes, plaintext: bytes) -> str:
    h = bytearray(hashlib.sha512(seed).digest()[:32])
    h[0] &= 248
    h[31] &= 127
    h[31] |= 64
    basepoint = bytes([9]) + bytes(31)
    recip_pk = _x25519(bytes(h), basepoint)
    eph_pk = _x25519(eph_sk, basepoint)
    nonce = hashlib.blake2b(eph_pk + recip_pk, digest_size=24).digest()
    shared = _x25519(eph_sk, recip_pk)
    k_beforenm = _hsalsa20(shared, bytes(16))
    subkey = _hsalsa20(k_beforenm, nonce[:16])
    nonce8 = nonce[16:24]
    b0 = _salsa20_block(subkey, nonce8, 0)
    poly_key = b0[:32]
    keystream = bytearray(b0[32:])
    ctr = 1
    while len(keystream) < len(plaintext):
        keystream.extend(_salsa20_block(subkey, nonce8, ctr))
        ctr += 1
    ct = bytes(plaintext[i] ^ keystream[i] for i in range(len(plaintext)))
    tag = _poly1305(poly_key, ct)
    return b64s(eph_pk + tag + ct)


def cases():
    # 1. ChatGptEnvironment::from_chatgpt_base_url
    for url in [
        "https://chatgpt.com",
        "https://chatgpt.com/",
        "https://chatgpt.com/backend-api",
        "https://chatgpt.com/backend-api/",
        "https://chatgpt.com/codex",
        "https://chatgpt.com/backend-api/codex",
        "https://chatgpt.com/backend-api/codex/",
        "https://us.chatgpt.com/backend-api",
        "https://chat.openai.com/backend-api",
        "https://chatgpt-staging.com/backend-api",
        "https://us.chatgpt-staging.com/backend-api/codex",
        "https://chatgpt.com:443/backend-api",
        "http://localhost:8080",
        "http://us.chatgpt.com",
        "https://chatgpt.com.evil.example",
        "https://us.chatgpt.com:8443",
        "https://u@us.chatgpt.com",
        "https://chatgpt.com/custom",
        "https://chatgpt.com/backend-api?foo=bar",
        "not-a-url",
    ]:
        yield "env", url

    # 2. URL builders
    for authapi_base, runtime_id, jwt_base in [
        ("https://auth.openai.com/api/accounts", "agent-1", "https://chatgpt.com/backend-api"),
        ("https://auth.openai.com/api/accounts/", "agent-2", "https://chatgpt.com/backend-api/"),
        ("http://localhost:8080", "rt_abc", "http://localhost:8080/api/codex"),
        ("http://localhost:8080/backend-api/", "rt_xyz", "http://localhost:8080/api/codex/"),
    ]:
        yield "urls", [authapi_base, runtime_id, jwt_base]

    # 3. Key operations (Ed25519 PKCS#8, SSH public key, verifying key, Curve25519 conversion, task signature)
    seed1 = bytes([7] * 32)
    seed2 = bytes(range(32))
    pkcs8_1 = b64s(ED25519_PKCS8_PREFIX + seed1)
    pkcs8_2 = b64s(ED25519_PKCS8_PREFIX + seed2)
    for pkcs8, rt_id, ts in [
        (pkcs8_1, "agent-123", "2026-04-23T00:00:00Z"),
        (pkcs8_2, "agent-999", "2027-01-02T03:04:05Z"),
        ("not-valid-base64!!!", "agent-123", "2026-04-23T00:00:00Z"),
        (b64s(b"not-valid-pkcs8"), "agent-123", "2026-04-23T00:00:00Z"),
    ]:
        yield "key_ops", [pkcs8, rt_id, ts]

    # 4. NaCl crypto_box_seal decryption across empty, short, boundary, multi-block, UTF-8, and corrupted inputs
    eph = bytes([42] * 32)
    for msg in [
        b"",
        b"x",
        b"task_0123456789abcdef0123456789a",
        b"task_0123456789abcdef0123456789ab",
        b"task_0123456789abcdef0123456789abc",
        b"task-multi-block-payload-" + b"0123456789abcdef" * 8,
        "task-unicode-日本語-🚀".encode("utf-8"),
    ]:
        yield "unseal", [pkcs8_1, nacl_seal_for_ed25519_seed(seed1, eph, msg)]
    # Invalid UTF-8 inside valid sealed box
    yield "unseal", [pkcs8_1, nacl_seal_for_ed25519_seed(seed1, eph, b"\xff\xfe\xfd")]
    # Corrupted tag
    good_raw = bytearray(base64.b64decode(nacl_seal_for_ed25519_seed(seed1, eph, b"secret-task")))
    good_raw[35] ^= 0x01
    yield "unseal", [pkcs8_1, b64s(bytes(good_raw))]
    # Wrong key, too short, bad base64
    yield "unseal", [pkcs8_2, nacl_seal_for_ed25519_seed(seed1, eph, b"secret-task")]
    yield "unseal", [pkcs8_1, b64s(b"short")]
    yield "unseal", [pkcs8_1, "!!!not-base64!!!"]

    # 5. JWT decoding (unverified & RS256 JWKS verified)
    base_claims = {
        "iss": "https://chatgpt.com/codex-backend/agent-identity",
        "aud": "codex-app-server",
        "iat": 1700000000,
        "exp": 4000000000,
        "agent_runtime_id": "agent-runtime-id",
        "agent_private_key": "private-key",
        "account_id": "account-id",
        "chatgpt_user_id": "user-id",
        "email": "user@example.com",
        "plan_type": "pro",
        "chatgpt_account_is_fedramp": False,
    }
    yield "decode_jwt", [unsigned_jwt(base_claims), None]
    no_email = {k: v for k, v in base_claims.items() if k != "email"}
    yield "decode_jwt", [unsigned_jwt(no_email), None]
    for plan in ["hc", "education", "enterprise_cbp_automation", "future_custom_plan"]:
        yield "decode_jwt", [unsigned_jwt({**base_claims, "plan_type": plan, "chatgpt_account_is_fedramp": True}), None]
    for bad_jwt in ["only.two", "a.b.c.d", ".b.c", "a..c", "a.!!!.c"]:
        yield "decode_jwt", [bad_jwt, None]

    # Real RS256 verified JWT cases
    valid_rs256 = sign_rs256_jwt({"typ": "JWT", "alg": "RS256", "kid": "test-key"}, base_claims)
    yield "decode_jwt", [valid_rs256, jwks_doc("test-key")]
    yield "decode_jwt", [valid_rs256, jwks_doc("other-key")]
    yield "decode_jwt", [valid_rs256[:-1] + ("A" if valid_rs256[-1] != "A" else "B"), jwks_doc("test-key")]
    no_kid_rs256 = sign_rs256_jwt({"typ": "JWT", "alg": "RS256"}, base_claims)
    yield "decode_jwt", [no_kid_rs256, jwks_doc("test-key")]
    wrong_iss_rs256 = sign_rs256_jwt({"typ": "JWT", "alg": "RS256", "kid": "test-key"}, {**base_claims, "iss": "https://wrong.example"})
    yield "decode_jwt", [wrong_iss_rs256, jwks_doc("test-key")]
    wrong_aud_rs256 = sign_rs256_jwt({"typ": "JWT", "alg": "RS256", "kid": "test-key"}, {**base_claims, "aud": "wrong-aud"})
    yield "decode_jwt", [wrong_aud_rs256, jwks_doc("test-key")]
    expired_rs256 = sign_rs256_jwt({"typ": "JWT", "alg": "RS256", "kid": "test-key"}, {**base_claims, "exp": 1000000000})
    yield "decode_jwt", [expired_rs256, jwks_doc("test-key")]

    # 6. build_abom across SessionSource variants
    for source in [
        "cli",
        "vscode",
        "exec",
        "mcp",
        {"custom": "github-actions"},
        {"internal": "memory_consolidation"},
        {"internal": "guardian"},
        {"subagent": "review"},
        {"subagent": "compact"},
        {"subagent": "memory_consolidation"},
        {"subagent": {"thread_spawn": {"parent_thread_id": "00000000-0000-0000-0000-000000000001", "depth": 3}}},
        {"subagent": {"other": "worker"}},
        "unknown",
    ]:
        yield "abom", source

    # 7. Retryable HTTP statuses
    for status in [200, 400, 401, 403, 404, 408, 429, 500, 502, 503, 504]:
        yield "retryable", status


if __name__ == "__main__":
    verify(
        "agent_identity",
        "codex-agent-identity",
        cases(),
        direct=("codex_protocol",),
        extra=("anyhow", "codex-protocol", "http", "jsonwebtoken"),
    )
