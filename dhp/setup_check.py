"""启动时环境检查：PyTorch、模型 repo、字体、FFmpeg、素材库可写性。

Web UI 启动后第一件事调用 /api/setup/status，把这里的结果展示给用户，
让他在跑第一条视频前就知道有没有装齐。
"""

from __future__ import annotations

import importlib
import shutil
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path

from .config import Config


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    fix: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _check_pytorch() -> CheckResult:
    try:
        torch = importlib.import_module("torch")
    except ImportError:
        return CheckResult(
            "PyTorch + CUDA", False,
            "PyTorch 未安装",
            "pip install --index-url https://download.pytorch.org/whl/cu128 "
            "torch torchvision torchaudio",
        )
    if not torch.cuda.is_available():
        return CheckResult(
            "PyTorch + CUDA", False,
            f"PyTorch {torch.__version__} 已装，但 CUDA 不可用",
            "驱动 ≥ 572 + CUDA 12.8 工具包，5080 必须用 cu128 的 wheel",
        )
    name = torch.cuda.get_device_name(0)
    return CheckResult(
        "PyTorch + CUDA", True,
        f"PyTorch {torch.__version__} · {name}",
    )


def _check_ffmpeg() -> CheckResult:
    p = shutil.which("ffmpeg")
    if not p:
        return CheckResult(
            "FFmpeg", False,
            "PATH 里找不到 ffmpeg",
            "Linux: sudo apt install ffmpeg ；Windows: 装 ffmpeg 加到 PATH",
        )
    try:
        out = subprocess.check_output([p, "-version"], text=True, timeout=3).splitlines()[0]
    except Exception as e:
        return CheckResult("FFmpeg", False, f"调用失败：{e}", "重装 ffmpeg")
    return CheckResult("FFmpeg", True, out)


def _check_cjk_font() -> CheckResult:
    try:
        out = subprocess.run(
            ["fc-list", ":lang=zh"], capture_output=True, text=True, timeout=3,
        ).stdout
        if out.strip():
            count = len(out.strip().splitlines())
            return CheckResult("中文字体", True, f"检测到 {count} 个中文字体")
        return CheckResult(
            "中文字体", False,
            "系统里没有中文字体，字幕会显示成方框",
            "Linux: sudo apt install fonts-noto-cjk fonts-noto-cjk-extra",
        )
    except FileNotFoundError:
        # Windows 没有 fc-list；假定 OK，让用户自行检查
        return CheckResult("中文字体", True, "Windows 假定已有系统字体")


def _check_module(modname: str, label: str, install: str) -> CheckResult:
    try:
        m = importlib.import_module(modname)
        ver = getattr(m, "__version__", "?")
        return CheckResult(label, True, f"{modname} {ver}")
    except ImportError as e:
        return CheckResult(label, False, str(e), install)


def _check_repo(repo_path: str | None, label: str, marker: str, hint: str) -> CheckResult:
    if not repo_path:
        return CheckResult(label, False, "dhp.toml 里未配置 repo 路径", hint)
    p = Path(repo_path)
    if not p.exists():
        return CheckResult(label, False, f"{p} 不存在", hint)
    if not (p / marker).exists():
        return CheckResult(label, False, f"{p} 存在但找不到 {marker}", hint)
    return CheckResult(label, True, str(p))


def _check_paths(cfg: Config) -> CheckResult:
    lib = Path(cfg.paths.library)
    try:
        lib.mkdir(parents=True, exist_ok=True)
        probe = lib / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        return CheckResult("素材库可写", False, str(e), "检查目录权限或换一个路径")
    return CheckResult("素材库可写", True, str(lib))


def _check_musetalk_deps(cb_musetalk: dict) -> CheckResult:
    """用 MuseTalk 配置的 python 解释器跑 import 检查它需要的几个核心依赖。"""
    py = cb_musetalk.get("python")
    if not py:
        return CheckResult("MuseTalk 依赖检查", True, "未配置 musetalk.python，跳过")
    if not shutil.which(py) and not Path(py).exists():
        return CheckResult(
            "MuseTalk 依赖检查", False,
            f"配置的 python 不存在：{py}",
            "检查 dhp.toml 里 [backends.musetalk] python 的路径",
        )
    missing: list[str] = []
    for pkg in ("torch", "mmpose", "mmdet", "mmcv", "transformers"):
        try:
            r = subprocess.run(
                [py, "-c", f"import {pkg}"], capture_output=True, timeout=15,
            )
            if r.returncode != 0:
                missing.append(pkg)
        except Exception:
            missing.append(pkg)
    if missing:
        return CheckResult(
            "MuseTalk 依赖检查", False,
            f"{py} 里缺少：{', '.join(missing)}",
            f"激活 MuseTalk venv 后跑：pip install {' '.join(missing)}"
            f"（注意 mmcv / mmpose / mmdet 装起来有坑，推荐用官方 openmim："
            f"pip install -U openmim && mim install mmcv mmpose mmdet）",
        )
    return CheckResult("MuseTalk 依赖检查", True, f"{py} 里 mmpose/mmdet/mmcv 齐全")


def check_all(cfg: Config) -> list[CheckResult]:
    cb = cfg.backends
    return [
        _check_pytorch(),
        _check_ffmpeg(),
        _check_cjk_font(),
        _check_module("whisperx", "WhisperX", "pip install whisperx"),
        _check_module("omegaconf", "OmegaConf（WhisperX 间接依赖）", "pip install omegaconf"),
        _check_repo(
            cb.get("cosyvoice2", {}).get("repo"),
            "CosyVoice2 仓库", "cosyvoice",
            "git clone https://github.com/FunAudioLLM/CosyVoice"
            " 并下载权重到 pretrained_models/CosyVoice2-0.5B",
        ),
        _check_repo(
            cb.get("musetalk", {}).get("repo"),
            "MuseTalk 仓库", "scripts",
            "git clone https://github.com/TMElyralab/MuseTalk"
            " 并下载 musetalk / sd-vae-ft-mse / DWPose 权重",
        ),
        _check_musetalk_deps(cb.get("musetalk", {})),
        _check_paths(cfg),
    ]
