"""用 Nuitka 把 DHP 编译成单文件可执行程序。

Nuitka 是真编译——把 Python 转 C++ 再编译成机器码，比 PyInstaller
难反编译得多。

要求：
    pip install nuitka ordered-set zstandard pywebview

用法：
    # 不带 license 校验（开发版）
    python build/build.py

    # 启用 license 校验（发行版）
    python build/build.py --pubkey build/keys/dhp_public.pem

输出：
    dist/dhp-app           Linux
    dist/dhp-app.exe       Windows
    dist/dhp-app.app       macOS
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
ENTRY = REPO_ROOT / "build" / "_app_entry.py"


ENTRY_TEMPLATE = '''\
"""桌面 App 编译入口。Nuitka 从这里开始拉依赖。"""
import os

# 编译时注入的公钥（base64 编码，运行时解码）。空字符串 = 不启用 license。
EMBEDDED_PUBKEY_B64 = {pubkey_b64!r}

if EMBEDDED_PUBKEY_B64:
    import base64
    os.environ["DHP_PUBKEY_PEM"] = base64.b64decode(EMBEDDED_PUBKEY_B64).decode()

from dhp.config import Config
from dhp.desktop import run_desktop

def main():
    cfg = Config.load()
    pk = os.environ.get("DHP_PUBKEY_PEM", "").encode() or None
    run_desktop(cfg, public_key_pem=pk)

if __name__ == "__main__":
    main()
'''


def write_entry(pubkey_path: str | None) -> None:
    pubkey_b64 = ""
    if pubkey_path:
        import base64
        pubkey_b64 = base64.b64encode(Path(pubkey_path).read_bytes()).decode()
    ENTRY.parent.mkdir(parents=True, exist_ok=True)
    ENTRY.write_text(ENTRY_TEMPLATE.format(pubkey_b64=pubkey_b64))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pubkey", default=None, help="public key PEM 路径；不传则不启用 license")
    ap.add_argument("--no-onefile", action="store_true", help="生成目录而不是单文件")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    write_entry(args.pubkey)

    name = "dhp-app"
    out = REPO_ROOT / "dist"
    out.mkdir(exist_ok=True)

    cmd = [
        sys.executable, "-m", "nuitka",
        "--standalone",
        "--assume-yes-for-downloads",
        f"--output-dir={out}",
        f"--output-filename={name}",
        # 把 web 资源打包进去
        f"--include-data-dir={REPO_ROOT / 'dhp' / 'web'}=dhp/web",
        # 必要的包
        "--include-package=dhp",
        "--include-package=fastapi",
        "--include-package=uvicorn",
        "--include-package=cryptography",
        "--include-package=pydantic",
        "--include-package=typer",
        "--include-package=rich",
        # 跨平台 GUI
        "--enable-plugin=tk-inter",
        # 不要拉 torch / numpy 等大依赖（编排层不需要，模型走子进程调用）
        "--nofollow-import-to=torch",
        "--nofollow-import-to=torchvision",
        "--nofollow-import-to=torchaudio",
        "--nofollow-import-to=numpy",
        "--nofollow-import-to=tensorflow",
    ]

    if not args.no_onefile:
        cmd.append("--onefile")

    if platform.system() == "Windows":
        cmd += [
            "--windows-console-mode=disable",  # 不弹黑窗口
            # "--windows-icon-from-ico=build/icon.ico",   # 准备好 ico 后取消注释
        ]
    elif platform.system() == "Darwin":
        cmd += ["--macos-create-app-bundle", "--macos-app-name=DHP"]

    if args.debug:
        cmd.append("--show-progress")
    else:
        cmd.append("--quiet")

    cmd.append(str(ENTRY))

    print("运行：\n  " + " \\\n  ".join(cmd))
    rc = subprocess.call(cmd)
    if rc != 0:
        sys.exit(rc)

    print(f"\n构建完成。产物在 {out}/")
    if args.pubkey:
        print("已嵌入公钥，运行时需要有效 license.dhpl")
    else:
        print("未嵌入公钥，开发版（任何机器都可运行）")


if __name__ == "__main__":
    main()
