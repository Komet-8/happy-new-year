from __future__ import annotations

from pathlib import Path

from dhp.config import Config
from dhp.setup_check import check_all, CheckResult


def test_check_all_returns_results(tmp_path: Path) -> None:
    cfg = Config()
    cfg.paths.library = str(tmp_path / "assets")
    results = check_all(cfg)
    assert len(results) >= 5
    names = [r.name for r in results]
    assert "FFmpeg" in names
    assert "PyTorch + CUDA" in names
    assert "素材库可写" in names


def test_writable_lib_dir_ok(tmp_path: Path) -> None:
    cfg = Config()
    cfg.paths.library = str(tmp_path / "lib")
    results = check_all(cfg)
    paths_check = next(r for r in results if r.name == "素材库可写")
    assert paths_check.ok


def test_missing_repo_paths_fail(tmp_path: Path) -> None:
    cfg = Config()
    cfg.paths.library = str(tmp_path)
    cfg.backends = {
        "cosyvoice2": {"repo": "/nonexistent/path/CosyVoice"},
        "musetalk": {"repo": "/nonexistent/path/MuseTalk"},
    }
    results = check_all(cfg)
    cosy = next(r for r in results if "CosyVoice" in r.name)
    muse = next(r for r in results if "MuseTalk" in r.name)
    assert not cosy.ok and "不存在" in cosy.detail
    assert not muse.ok and "不存在" in muse.detail


def test_check_result_serializable() -> None:
    r = CheckResult("X", True, "ok", "")
    d = r.to_dict()
    assert d["name"] == "X" and d["ok"] is True
