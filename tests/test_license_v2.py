"""License v2 加密容器测试：v2 默认输出、v1 向后兼容、防探查、解密失败检测。"""

from __future__ import annotations

import json
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from dhp.license import (
    License,
    LicenseError,
    MAGIC,
    V2,
    sign_license,
    verify_license,
)


def _kp() -> tuple[bytes, bytes]:
    sk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return (
        sk.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ),
        sk.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ),
    )


def _lic() -> License:
    now = int(time.time())
    return License(
        customer="张医生",
        machine_fp="abc123",
        issued_at=now,
        expires_at=now + 3600,
        features=["render"],
    )


def test_v2_default_is_binary_container() -> None:
    sk, pk = _kp()
    blob = sign_license(_lic(), sk, public_key_pem=pk)
    assert blob[:4] == MAGIC
    assert blob[4] == V2


def test_v2_hides_plaintext_fields() -> None:
    sk, pk = _kp()
    blob = sign_license(_lic(), sk, public_key_pem=pk)
    # 客户姓名、过期时间、客户ID 都不能直接出现在密文里
    assert b"\xe5\xbc\xa0\xe5\x8c\xbb\xe7\x94\x9f" not in blob  # "张医生" UTF-8
    assert b"customer" not in blob
    assert b"expires_at" not in blob
    assert b"signature" not in blob


def test_v2_roundtrip() -> None:
    sk, pk = _kp()
    blob = sign_license(_lic(), sk, public_key_pem=pk)
    lic = verify_license(blob, pk, expected_fp="abc123")
    assert lic.customer == "张医生"


def test_v2_wrong_pubkey_fails_decrypt() -> None:
    sk, pk = _kp()
    _, pk_other = _kp()
    blob = sign_license(_lic(), sk, public_key_pem=pk)
    with pytest.raises(LicenseError, match="解密失败"):
        verify_license(blob, pk_other, expected_fp="abc123")


def test_v2_tampered_ciphertext_detected() -> None:
    sk, pk = _kp()
    blob = bytearray(sign_license(_lic(), sk, public_key_pem=pk))
    blob[-3] ^= 0xFF  # 翻转密文最后几个字节
    with pytest.raises(LicenseError):
        verify_license(bytes(blob), pk, expected_fp="abc123")


def test_v1_plaintext_still_accepted() -> None:
    """旧版明文 license 不能伪造，但解析路径要保留兼容。"""
    sk, pk = _kp()
    blob = sign_license(_lic(), sk, encrypt=False)
    # v1 是 JSON 文本
    assert json.loads(blob)["payload"]["customer"] == "张医生"
    lic = verify_license(blob, pk, expected_fp="abc123")
    assert lic.customer == "张医生"


def test_v2_each_file_unique() -> None:
    """同样的内容用同样的密钥签发两次，密文必须不同（salt + nonce 是随机的）。"""
    sk, pk = _kp()
    a = sign_license(_lic(), sk, public_key_pem=pk)
    b = sign_license(_lic(), sk, public_key_pem=pk)
    assert a != b


def test_v2_unknown_version_rejected() -> None:
    sk, pk = _kp()
    blob = bytearray(sign_license(_lic(), sk, public_key_pem=pk))
    blob[4] = 0xFE  # 改 version 字节
    with pytest.raises(LicenseError, match="版本"):
        verify_license(bytes(blob), pk, expected_fp="abc123")
