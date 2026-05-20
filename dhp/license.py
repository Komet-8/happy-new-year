"""License 系统：硬件指纹 + RSA 签名验证。

签发方流程（私钥在你这）：
  1. build/keygen.py 生成 RSA 密钥对，公钥编进 binary，私钥自己留着
  2. 客户提供他的硬件指纹（运行 `dhp fingerprint`）
  3. build/sign_license.py 用私钥签发一个 license.dhpl 给客户
  4. 客户把 license.dhpl 放到 App 同目录

验证流程（在 App 启动时）：
  1. 读取 license.dhpl
  2. 用编进 binary 的公钥验签
  3. 比对当前机器的硬件指纹
  4. 检查过期时间
  5. 任何一步失败就拒绝启动

License 文件结构 (JSON + base64 签名):
    {
      "payload": {
        "customer": "张医生",
        "machine_fp": "ab12cd34ef56",
        "issued_at": 1779000000,
        "expires_at": 1810536000,
        "features": ["render", "batch", "encrypt"]
      },
      "signature": "<base64 of RSA-PSS signature over canonical payload>"
    }
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import socket
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa


# ---------- 硬件指纹 ----------

def _machine_id() -> str:
    """跨平台稳定的硬件 ID。"""
    parts: list[str] = [platform.machine(), platform.system()]
    # MAC（不含网卡热插拔的虚拟接口）
    mac = uuid.getnode()
    if mac and mac != 0:
        parts.append(f"{mac:012x}")
    # Linux: /etc/machine-id
    for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        if os.path.exists(p):
            try:
                parts.append(Path(p).read_text().strip())
            except OSError:
                pass
    # Windows: MachineGuid
    if platform.system() == "Windows":
        try:
            out = subprocess.check_output(
                ["reg", "query", r"HKLM\SOFTWARE\Microsoft\Cryptography", "/v", "MachineGuid"],
                stderr=subprocess.DEVNULL, text=True,
            )
            for line in out.splitlines():
                if "MachineGuid" in line:
                    parts.append(line.split()[-1])
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
    # macOS: IOPlatformUUID
    if platform.system() == "Darwin":
        try:
            out = subprocess.check_output(
                ["ioreg", "-d2", "-c", "IOPlatformExpertDevice"], text=True,
            )
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    parts.append(line.split('"')[-2])
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
    parts.append(socket.gethostname())
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]


def fingerprint() -> str:
    """返回当前机器的指纹，给客户用来申请 license。"""
    return _machine_id()


# ---------- License 格式 ----------

@dataclass
class License:
    customer: str
    machine_fp: str
    issued_at: int
    expires_at: int
    features: list[str]

    def payload_bytes(self) -> bytes:
        """规范化序列化（排序、紧凑），保证签名/验签一致。"""
        return json.dumps(
            {
                "customer": self.customer,
                "machine_fp": self.machine_fp,
                "issued_at": self.issued_at,
                "expires_at": self.expires_at,
                "features": sorted(self.features),
            },
            sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")


def sign_license(lic: License, private_key_pem: bytes, passphrase: bytes | None = None) -> bytes:
    """签发方用：用私钥对 license payload 签名，输出 .dhpl 文件内容。"""
    sk = serialization.load_pem_private_key(private_key_pem, password=passphrase)
    if not isinstance(sk, rsa.RSAPrivateKey):
        raise TypeError("expected RSA private key")
    payload = lic.payload_bytes()
    sig = sk.sign(
        payload,
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH),
        hashes.SHA256(),
    )
    blob = {
        "payload": json.loads(payload),
        "signature": base64.b64encode(sig).decode(),
    }
    return json.dumps(blob, ensure_ascii=False, indent=2).encode("utf-8")


# ---------- 验证（App 内调用）----------

class LicenseError(Exception):
    pass


def verify_license(
    license_blob: bytes,
    public_key_pem: bytes,
    *,
    expected_fp: str | None = None,
    now: int | None = None,
) -> License:
    """验签 + 检查过期 + 比对硬件指纹。失败抛 LicenseError。"""
    try:
        blob = json.loads(license_blob)
        payload = blob["payload"]
        sig = base64.b64decode(blob["signature"])
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        raise LicenseError(f"license 格式错误: {e}") from e

    lic = License(
        customer=payload["customer"],
        machine_fp=payload["machine_fp"],
        issued_at=int(payload["issued_at"]),
        expires_at=int(payload["expires_at"]),
        features=list(payload["features"]),
    )

    pk = serialization.load_pem_public_key(public_key_pem)
    if not isinstance(pk, rsa.RSAPublicKey):
        raise LicenseError("无效的公钥")
    try:
        pk.verify(
            sig,
            lic.payload_bytes(),
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH),
            hashes.SHA256(),
        )
    except InvalidSignature as e:
        raise LicenseError("license 签名验证失败") from e

    now_ts = now if now is not None else int(time.time())
    if now_ts > lic.expires_at:
        raise LicenseError(f"license 已过期（{lic.expires_at}）")

    if expected_fp and lic.machine_fp != expected_fp:
        raise LicenseError(
            f"license 绑定的机器指纹不匹配：期望 {expected_fp}，license 中是 {lic.machine_fp}"
        )

    return lic


# ---------- App 集成 ----------

def load_and_verify(
    license_path: str | Path,
    public_key_pem: bytes,
) -> License:
    """App 启动时调用。找不到文件或验证失败都抛 LicenseError。"""
    p = Path(license_path)
    if not p.exists():
        raise LicenseError(f"未找到 license 文件：{p}")
    return verify_license(p.read_bytes(), public_key_pem, expected_fp=fingerprint())
