"""签发一份 license.dhpl 给客户。

用法：
    python build/sign_license.py \
        --customer "张医生" \
        --machine-fp ab12cd34ef56 \
        --days 365 \
        --features render,batch,encrypt \
        --out customer_zhang.dhpl

私钥默认从 build/keys/dhp_private.pem 读。
"""

from __future__ import annotations

import argparse
import getpass
import time
from pathlib import Path

from dhp.license import License, sign_license


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--customer", required=True)
    ap.add_argument("--machine-fp", required=True, help="客户运行 `dhp fingerprint` 得到的 12 位指纹")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--features", default="render,batch,encrypt")
    ap.add_argument("--private-key", default="build/keys/dhp_private.pem")
    ap.add_argument("--passphrase", default=None, help="私钥密码；不传则交互式询问；空字符串表示无密码")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    sk_pem = Path(args.private_key).read_bytes()
    pw: bytes | None
    if args.passphrase is None:
        pw_str = getpass.getpass("私钥密码（直接回车表示无密码）：")
        pw = pw_str.encode() if pw_str else None
    else:
        pw = args.passphrase.encode() if args.passphrase else None

    now = int(time.time())
    lic = License(
        customer=args.customer,
        machine_fp=args.machine_fp,
        issued_at=now,
        expires_at=now + args.days * 86400,
        features=[f.strip() for f in args.features.split(",") if f.strip()],
    )
    Path(args.out).write_bytes(sign_license(lic, sk_pem, pw))
    print(f"已签发 license：{args.out}")
    print(f"  客户：{lic.customer}")
    print(f"  机器：{lic.machine_fp}")
    print(f"  有效期至：{time.strftime('%Y-%m-%d', time.localtime(lic.expires_at))}")
    print(f"  功能：{lic.features}")


if __name__ == "__main__":
    main()
