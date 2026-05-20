"""桌面 App 入口：pywebview 原生窗口 + 后台 FastAPI。

启动流程：
  1. 验证 license（若 build 时编进了公钥）
  2. 后台线程跑 uvicorn
  3. 主线程开一个 pywebview 窗口指向 http://127.0.0.1:<port>
  4. 关窗口 = 退 App，触发后台清理

Token 不用用户填——首次启动自动生成存到本地配置，前端用 cookie/query 注入。
"""

from __future__ import annotations

import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

from .app import build_app
from .config import Config


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ensure_token(cfg_dir: Path) -> str:
    """首次启动生成令牌存在本地用户目录，之后复用。"""
    cfg_dir.mkdir(parents=True, exist_ok=True)
    f = cfg_dir / "token"
    if f.exists():
        return f.read_text().strip()
    tok = secrets.token_hex(24)
    f.write_text(tok)
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return tok


def _user_cfg_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", "~/.config")).expanduser()
    elif sys.platform == "darwin":
        base = Path("~/Library/Application Support").expanduser()
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser()
    return base / "dhp"


def _start_uvicorn(cfg: Config, port: int) -> threading.Thread:
    import uvicorn

    api = build_app(cfg)
    server = uvicorn.Server(
        uvicorn.Config(api, host="127.0.0.1", port=port, log_level="warning")
    )
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    # 等服务起来
    for _ in range(50):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.1)
                s.connect(("127.0.0.1", port))
            return th
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("uvicorn 启动超时")


def run_desktop(
    cfg: Config,
    *,
    public_key_pem: bytes | None = None,
    license_path: str | None = None,
    title: str = "数字人工作台",
) -> None:
    """启动桌面 App。

    public_key_pem 不为空时启用 license 验证（build 时通过环境变量注入）。
    """
    # 1. License 检查（若启用）
    if public_key_pem:
        from .license import LicenseError, load_and_verify, fingerprint

        lic_path = license_path or str(_user_cfg_dir() / "license.dhpl")
        try:
            lic = load_and_verify(lic_path, public_key_pem)
        except LicenseError as e:
            # 走原生对话框，避免控制台一闪而过
            _fatal_dialog(
                title="授权失败",
                message=(
                    f"{e}\n\n"
                    f"本机硬件指纹：\n{fingerprint()}\n\n"
                    f"请把这串指纹发给服务方申请 license，"
                    f"拿到的 license.dhpl 文件放到：\n{lic_path}"
                ),
            )
            sys.exit(2)
        title = f"{title} · {lic.customer}"

    # 2. Token + 后台服务
    cfg_dir = _user_cfg_dir()
    os.environ["DHP_API_TOKEN"] = _ensure_token(cfg_dir)
    port = _free_port()
    _start_uvicorn(cfg, port)

    # 3. 原生窗口
    import webview

    url = f"http://127.0.0.1:{port}/?token={os.environ['DHP_API_TOKEN']}"
    webview.create_window(title, url, width=1280, height=860, min_size=(960, 640))
    webview.start()


def _fatal_dialog(title: str, message: str) -> None:
    """跨平台显示一个错误弹窗。无 GUI 时降级为打印。"""
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
            return
        if sys.platform == "darwin":
            import subprocess
            subprocess.run(["osascript", "-e", f'display dialog "{message}" with title "{title}"'])
            return
        # Linux: 试 zenity
        import subprocess
        subprocess.run(["zenity", "--error", "--title", title, "--text", message], check=False)
    except Exception:
        pass
    print(f"\n[{title}]\n{message}\n", file=sys.stderr)
