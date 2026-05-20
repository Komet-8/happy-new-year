"""License 验证测试：签名、过期、指纹绑定、防篡改。"""

from __future__ import annotations

import json
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from dhp.license import (
    License,
    LicenseError,
    fingerprint,
    sign_license,
    verify_license,
)


def _gen_keypair() -> tuple[bytes, bytes]:
    sk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sk_pem = sk.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pk_pem = sk.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return sk_pem, pk_pem


def _lic(fp: str = "abc123", ttl: int = 3600, features: list[str] | None = None) -> License:
    now = int(time.time())
    return License(
        customer="测试客户",
        machine_fp=fp,
        issued_at=now,
        expires_at=now + ttl,
        features=features or ["render"],
    )


def test_sign_and_verify_roundtrip() -> None:
    sk, pk = _gen_keypair()
    blob = sign_license(_lic(), sk)
    lic = verify_license(blob, pk, expected_fp="abc123")
    assert lic.customer == "测试客户"
    assert "render" in lic.features


def test_wrong_machine_fp_rejected() -> None:
    sk, pk = _gen_keypair()
    blob = sign_license(_lic(fp="bound-to-A"), sk)
    with pytest.raises(LicenseError, match="指纹不匹配"):
        verify_license(blob, pk, expected_fp="machine-B")


def test_expired_rejected() -> None:
    sk, pk = _gen_keypair()
    blob = sign_license(_lic(ttl=-10), sk)
    with pytest.raises(LicenseError, match="过期"):
        verify_license(blob, pk, expected_fp="abc123")


def test_tampered_payload_rejected() -> None:
    """用 v1 明文形式测内层 RSA 签名拒绝篡改的能力。v2 的外层 AES 篡改
    在 test_license_v2 里单独覆盖。"""
    sk, pk = _gen_keypair()
    blob = sign_license(_lic(), sk, encrypt=False)
    data = json.loads(blob)
    data["payload"]["features"] = ["render", "batch", "enterprise"]   # 偷偷加权限
    bad = json.dumps(data).encode()
    with pytest.raises(LicenseError, match="签名验证失败"):
        verify_license(bad, pk, expected_fp="abc123")


def test_wrong_pubkey_rejected() -> None:
    sk, _ = _gen_keypair()
    _, pk_other = _gen_keypair()
    blob = sign_license(_lic(), sk)
    with pytest.raises(LicenseError):
        verify_license(blob, pk_other, expected_fp="abc123")


def test_malformed_license_rejected() -> None:
    _, pk = _gen_keypair()
    with pytest.raises(LicenseError, match="格式错误"):
        verify_license(b"not json", pk, expected_fp="x")


def test_fingerprint_is_stable_and_short() -> None:
    fp = fingerprint()
    assert len(fp) == 12
    assert fp == fingerprint()    # 同机器多次调用一致


def test_features_order_doesnt_break_signature() -> None:
    sk, pk = _gen_keypair()
    blob = sign_license(_lic(features=["batch", "render"]), sk)
    # verify 内部用 sorted(features) 重新规范化，因此乱序也能验过
    lic = verify_license(blob, pk, expected_fp="abc123")
    assert lic.features == sorted(lic.features)
