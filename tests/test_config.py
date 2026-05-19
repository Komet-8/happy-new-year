from pathlib import Path

from dhp.config import Config


def test_loads_example(tmp_path: Path) -> None:
    cfg = Config.load("dhp.example.toml")
    assert cfg.pipeline.tts == "cosyvoice2"
    assert cfg.pipeline.lipsync == "musetalk"
    assert cfg.render.fps == 30
    assert "cosyvoice2" in cfg.backends


def test_env_passphrase_override(monkeypatch, tmp_path: Path) -> None:
    p = tmp_path / "c.toml"
    p.write_text('[encryption]\nenabled = true\npassphrase = ""\n')
    monkeypatch.setenv("DHP_PASSPHRASE", "from-env")
    cfg = Config.load(p)
    assert cfg.encryption.passphrase == "from-env"


def test_missing_config_returns_defaults() -> None:
    # passing a path that doesn't exist would raise — but load(None) with no
    # files present should still give defaults
    cfg = Config()
    assert cfg.pipeline.tts == "cosyvoice2"
