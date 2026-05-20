"""WhisperX 兼容包装：修 PyTorch 2.6+ 的 weights_only 安全策略 vs pyannote checkpoint 冲突。

报错形态：
    WeightsUnpickler error: Unsupported global: GLOBAL omegaconf.listconfig.ListConfig
    was not an allowed global by default.

根本原因：
PyTorch 2.6 起 torch.load 默认 weights_only=True，加载 pyannote 的 VAD/diarization
模型时会拒绝 OmegaConf 容器类。pyannote 老 checkpoint 用 pickle 存了 OmegaConf
对象，新策略默认不允许这些类反序列化。

修法：
1. add_safe_globals 把 omegaconf 的几个常用类注册到允许列表
2. 兜底再 monkey-patch torch.load 把 weights_only 默认值改回 False

这个 wrapper 让 whisperx 的 CLI 完全不用动，是子进程级别的修复。
"""

from __future__ import annotations

import sys


def _patch_torch_load() -> None:
    import torch
    import torch.serialization

    safe_globals: list = []
    # OmegaConf 的几个容器/元数据类
    try:
        import omegaconf.listconfig
        import omegaconf.dictconfig
        import omegaconf.base
        import omegaconf.nodes
        safe_globals.extend([
            omegaconf.listconfig.ListConfig,
            omegaconf.dictconfig.DictConfig,
            omegaconf.base.ContainerMetadata,
            omegaconf.base.Metadata,
            omegaconf.nodes.AnyNode,
        ])
    except (ImportError, AttributeError):
        pass

    # pyannote 自己的 checkpoint dict
    try:
        import collections
        safe_globals.append(collections.OrderedDict)
    except ImportError:
        pass

    if safe_globals:
        try:
            torch.serialization.add_safe_globals(safe_globals)
        except Exception:
            pass

    # 兜底：所有 torch.load 调用强制 weights_only=False（pyannote 的 checkpoint
    # 来源是它官方，不存在不可信代码注入风险）
    _orig = torch.load

    def _patched(*args, **kwargs):
        kwargs.setdefault("weights_only", False)
        return _orig(*args, **kwargs)

    torch.load = _patched  # type: ignore[assignment]


def main() -> None:
    _patch_torch_load()
    # whisperx 的 CLI 入口
    from whisperx.transcribe import cli
    sys.exit(cli() or 0)


if __name__ == "__main__":
    main()
