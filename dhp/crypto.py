"""AES-256-GCM file encryption with scrypt-derived keys.

File layout for a .dhp container:

    magic(4) "DHP1"
    | version(1)
    | scrypt_n(4 BE) | scrypt_r(2 BE) | scrypt_p(2 BE)
    | salt(16) | nonce(12)
    | ciphertext(...) | gcm_tag(16)

Each file gets a fresh nonce; the salt is per-file so reusing the same
passphrase across many videos never reuses a key. The output is streamable
in chunks but small enough (a single short-form video) to encrypt in one
pass.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"DHP1"
VERSION = 1
SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32  # AES-256


@dataclass(frozen=True)
class ScryptParams:
    n: int = 16384
    r: int = 8
    p: int = 1

    def pack(self) -> bytes:
        return struct.pack(">IHH", self.n, self.r, self.p)

    @classmethod
    def unpack(cls, buf: bytes) -> "ScryptParams":
        n, r, p = struct.unpack(">IHH", buf)
        return cls(n=n, r=r, p=p)


def _derive(passphrase: str, salt: bytes, params: ScryptParams) -> bytes:
    if not passphrase:
        raise ValueError("encryption requires a non-empty passphrase")
    kdf = Scrypt(salt=salt, length=KEY_LEN, n=params.n, r=params.r, p=params.p)
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_file(
    src: str | Path,
    dst: str | Path,
    passphrase: str,
    params: ScryptParams | None = None,
) -> Path:
    params = params or ScryptParams()
    src, dst = Path(src), Path(dst)
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive(passphrase, salt, params)
    aes = AESGCM(key)
    plaintext = src.read_bytes()
    # AAD binds the header to the ciphertext so tampering with params fails auth
    header = MAGIC + bytes([VERSION]) + params.pack() + salt + nonce
    ct = aes.encrypt(nonce, plaintext, header)
    dst.write_bytes(header + ct)
    return dst


def decrypt_file(
    src: str | Path,
    dst: str | Path,
    passphrase: str,
) -> Path:
    src, dst = Path(src), Path(dst)
    blob = src.read_bytes()
    if blob[:4] != MAGIC:
        raise ValueError(f"{src}: not a DHP container")
    if blob[4] != VERSION:
        raise ValueError(f"{src}: unsupported DHP version {blob[4]}")
    off = 5
    params = ScryptParams.unpack(blob[off : off + 8]); off += 8
    salt = blob[off : off + SALT_LEN]; off += SALT_LEN
    nonce = blob[off : off + NONCE_LEN]; off += NONCE_LEN
    header = blob[:off]
    ct = blob[off:]
    key = _derive(passphrase, salt, params)
    pt = AESGCM(key).decrypt(nonce, ct, header)
    dst.write_bytes(pt)
    return dst


def seal_inplace(path: str | Path, passphrase: str, params: ScryptParams | None = None) -> Path:
    """Encrypt a file in place, replacing it with a .dhp sibling and unlinking the source."""
    p = Path(path)
    out = p.with_suffix(p.suffix + ".dhp")
    encrypt_file(p, out, passphrase, params)
    p.unlink()
    return out
