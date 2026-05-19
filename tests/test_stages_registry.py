import pytest

from dhp.stages import (
    ALIGN_REGISTRY,
    COMPOSE_REGISTRY,
    LIPSYNC_REGISTRY,
    TTS_REGISTRY,
    resolve,
)


def test_registry_resolves_all_defaults() -> None:
    assert callable(resolve(TTS_REGISTRY, "cosyvoice2"))
    assert callable(resolve(ALIGN_REGISTRY, "whisperx"))
    assert callable(resolve(LIPSYNC_REGISTRY, "musetalk"))
    assert callable(resolve(COMPOSE_REGISTRY, "ffmpeg"))


def test_unknown_backend_raises() -> None:
    with pytest.raises(ValueError):
        resolve(TTS_REGISTRY, "does-not-exist")
