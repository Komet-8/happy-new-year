"""运行时诊断：报告每个模型实际跑在 CPU 还是 GPU，定位"GPU 没动"问题。

这个端点的输出是排查"CPU 跑 GPU 任务"的关键线索：
- PyTorch 报告 CUDA 可用但 device 仍是 cpu → 模型代码里没 .to('cuda')
- CUDA 不可用 → 驱动/版本/wheel 问题
- 显存几乎没占用 → 模型根本没加载
- GPU 利用率为 0 → 模型在加载或 CPU 预处理阶段
"""

from __future__ import annotations

import importlib
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from .config import Config


@dataclass
class GPUInfo:
    name: str
    memory_total_mb: int
    memory_used_mb: int
    memory_free_mb: int
    utilization_pct: int | None = None


def _nvidia_smi() -> list[GPUInfo]:
    """通过 nvidia-smi --query-gpu 拿到每张 GPU 的实时状态。"""
    out: list[GPUInfo] = []
    if not shutil.which("nvidia-smi"):
        return out
    try:
        raw = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True, timeout=5,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return out
    for line in raw.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5:
            out.append(GPUInfo(
                name=parts[0],
                memory_total_mb=int(parts[1]),
                memory_used_mb=int(parts[2]),
                memory_free_mb=int(parts[3]),
                utilization_pct=int(parts[4]) if parts[4].isdigit() else None,
            ))
    return out


def _torch_info() -> dict[str, Any]:
    try:
        torch = importlib.import_module("torch")
    except ImportError:
        return {"installed": False, "reason": "torch 未安装"}
    info: dict[str, Any] = {
        "installed": True,
        "version": torch.__version__,
        "cuda_built": bool(getattr(torch.version, "cuda", None)),
        "cuda_built_version": getattr(torch.version, "cuda", None),
        "cuda_available": torch.cuda.is_available(),
        "device_count": torch.cuda.device_count() if torch.cuda.is_available() else 0,
        "devices": [],
        "cudnn_version": torch.backends.cudnn.version() if torch.backends.cudnn.is_available() else None,
    }
    # 测试能否真的把张量推到 GPU
    if torch.cuda.is_available():
        try:
            t = torch.zeros(1).to("cuda:0")
            _ = (t + 1).cpu().item()
            info["cuda_smoke_ok"] = True
        except Exception as e:
            info["cuda_smoke_ok"] = False
            info["cuda_smoke_error"] = str(e)
        for i in range(torch.cuda.device_count()):
            info["devices"].append({
                "index": i,
                "name": torch.cuda.get_device_name(i),
                "capability": ".".join(map(str, torch.cuda.get_device_capability(i))),
                "memory_total": torch.cuda.get_device_properties(i).total_memory,
            })
    return info


def _system_info() -> dict[str, Any]:
    try:
        import psutil
        mem = psutil.virtual_memory()
        cpu_pct = psutil.cpu_percent(interval=0.1)
        cpu_count = psutil.cpu_count(logical=True)
        psutil_ok = True
    except ImportError:
        mem = None
        cpu_pct = None
        cpu_count = os.cpu_count()
        psutil_ok = False
    return {
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cpu_count": cpu_count,
        "cpu_pct": cpu_pct,
        "memory_total_gb": round(mem.total / 1e9, 1) if mem else None,
        "memory_used_pct": mem.percent if mem else None,
        "psutil_available": psutil_ok,
    }


def _config_summary(cfg: Config) -> dict[str, Any]:
    """把配置里跟"会不会用 GPU"相关的字段挑出来给用户看。"""
    cb = cfg.backends
    return {
        "tts_backend": cfg.pipeline.tts,
        "lipsync_backend": cfg.pipeline.lipsync,
        "whisperx_device": cb.get("whisperx", {}).get("device", "未设置"),
        "whisperx_model": cb.get("whisperx", {}).get("model", "未设置"),
        "cosyvoice_repo": cb.get("cosyvoice2", {}).get("repo", "未设置"),
        "musetalk_repo": cb.get("musetalk", {}).get("repo", "未设置"),
    }


def diagnose(cfg: Config) -> dict[str, Any]:
    torch_info = _torch_info()
    gpus = [asdict(g) for g in _nvidia_smi()]

    # 给"CPU/GPU 没动"自动诊断一个最可能的原因
    hints: list[str] = []
    if not torch_info.get("installed"):
        hints.append("PyTorch 未安装 → 流水线会整体失败")
    elif not torch_info.get("cuda_available"):
        hints.append(
            "PyTorch 装了但 CUDA 不可用：请用 cu128 的 wheel "
            "(pip install --index-url https://download.pytorch.org/whl/cu128 torch ...)"
        )
    elif torch_info.get("cuda_smoke_ok") is False:
        hints.append(f"CUDA 报告可用但跑 0 维张量失败：{torch_info.get('cuda_smoke_error')}")
    elif _config_summary(cfg)["whisperx_device"] != "cuda":
        hints.append(
            "WhisperX 的 device 没设成 cuda，它会在 CPU 上跑 → 看起来像 'GPU 没动'。"
            "改 dhp.toml: [backends.whisperx] device = \"cuda\""
        )
    if gpus and all(g["memory_used_mb"] < 500 for g in gpus):
        hints.append(
            "GPU 显存占用 < 500MB：模型还没被加载到 GPU。可能流水线 fallback 了 CPU，"
            "或者你看的是任务刚开始的瞬间（模型加载需要几秒到几十秒）。"
        )
    if gpus and all((g["utilization_pct"] or 0) < 5 for g in gpus):
        hints.append("GPU 利用率 < 5%：当前没有 GPU 工作。如果任务正在跑，说明那阶段在 CPU 上。")

    return {
        "torch": torch_info,
        "gpus": gpus,
        "system": _system_info(),
        "config": _config_summary(cfg),
        "hints": hints,
    }
