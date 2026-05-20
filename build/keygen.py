"""一次性生成签发 license 用的 RSA 密钥对。

用法：
    python build/keygen.py [--passphrase XXX]

输出：
    build/keys/dhp_private.pem   ← 私钥，自己保管好，不要进 git
    build/keys/dhp_public.pem    ← 公钥，会编进 App binary
"""

from __future__ import annotations

import argparse
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--passphrase", default="", help="保护私钥的密码（空表示不加密）")
    ap.add_argument("--out", default="build/keys", help="输出目录")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    sk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    enc = (
        serialization.BestAvailableEncryption(args.passphrase.encode())
        if args.passphrase else serialization.NoEncryption()
    )
    (out / "dhp_private.pem").write_bytes(
        sk.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=enc,
        )
    )
    (out / "dhp_public.pem").write_bytes(
        sk.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    print(f"私钥写入 {out/'dhp_private.pem'} — 保管好，不要分发")
    print(f"公钥写入 {out/'dhp_public.pem'} — build 时会注入到 binary")


if __name__ == "__main__":
    main()
