import os
from pathlib import Path

import pytest

from dhp.crypto import ScryptParams, decrypt_file, encrypt_file, seal_inplace


# Use cheap scrypt params for tests; production defaults are slower on purpose.
FAST = ScryptParams(n=1024, r=8, p=1)


def test_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "a.mp4"
    src.write_bytes(b"\x00\x01\x02" * 10_000)
    enc = tmp_path / "a.dhp"
    dec = tmp_path / "a.dec.mp4"
    encrypt_file(src, enc, "correct horse battery staple", FAST)
    decrypt_file(enc, dec, "correct horse battery staple")
    assert dec.read_bytes() == src.read_bytes()


def test_wrong_passphrase_fails(tmp_path: Path) -> None:
    src = tmp_path / "a.bin"
    src.write_bytes(os.urandom(2048))
    enc = tmp_path / "a.dhp"
    encrypt_file(src, enc, "right", FAST)
    with pytest.raises(Exception):
        decrypt_file(enc, tmp_path / "out.bin", "wrong")


def test_tamper_detected(tmp_path: Path) -> None:
    src = tmp_path / "a.bin"
    src.write_bytes(os.urandom(1024))
    enc = tmp_path / "a.dhp"
    encrypt_file(src, enc, "pw", FAST)
    blob = bytearray(enc.read_bytes())
    blob[-5] ^= 0xFF  # flip a byte in the ciphertext/tag
    enc.write_bytes(blob)
    with pytest.raises(Exception):
        decrypt_file(enc, tmp_path / "out.bin", "pw")


def test_seal_inplace_removes_original(tmp_path: Path) -> None:
    src = tmp_path / "vid.mp4"
    src.write_bytes(b"hello")
    out = seal_inplace(src, "pw", FAST)
    assert not src.exists()
    assert out.exists() and out.suffix == ".dhp"


def test_empty_passphrase_rejected(tmp_path: Path) -> None:
    src = tmp_path / "x.bin"
    src.write_bytes(b"x")
    with pytest.raises(ValueError):
        encrypt_file(src, tmp_path / "x.dhp", "", FAST)


def test_unique_salt_and_nonce_per_file(tmp_path: Path) -> None:
    """Same passphrase + same plaintext must produce different ciphertexts."""
    src = tmp_path / "p.bin"
    src.write_bytes(b"payload")
    a = tmp_path / "a.dhp"; b = tmp_path / "b.dhp"
    encrypt_file(src, a, "pw", FAST)
    encrypt_file(src, b, "pw", FAST)
    assert a.read_bytes() != b.read_bytes()
