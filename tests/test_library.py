from pathlib import Path

import pytest

from dhp.library import Library


def test_add_and_list(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    a = lib.add("avatars", "doc.png", b"\x89PNG\r\nfake", "image/png")
    assert a.path.exists()
    listed = lib.list("avatars")
    assert len(listed) == 1
    assert listed[0].id == a.id
    assert listed[0].name == "doc.png"


def test_dedup_same_content(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    data = b"identical bytes"
    a = lib.add("backgrounds", "a.jpg", data, "image/jpeg")
    b = lib.add("backgrounds", "b.jpg", data, "image/jpeg")
    # 哈希相同内容 -> 同 id，文件覆盖
    assert a.id == b.id


def test_mime_validation(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    with pytest.raises(ValueError):
        lib.add("avatars", "x.mp3", b"\x00", "audio/mpeg")
    with pytest.raises(ValueError):
        lib.add("bgm", "x.png", b"\x00", "image/png")


def test_get_and_delete(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    a = lib.add("voices", "v.wav", b"RIFFfake", "audio/wav",
                extra={"prompt_text": "你好"})
    got = lib.get("voices", a.id)
    assert got is not None
    assert got.extra["prompt_text"] == "你好"
    assert lib.delete("voices", a.id) is True
    assert lib.get("voices", a.id) is None
    assert lib.delete("voices", "missing") is False


def test_chroma_key_metadata(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    a = lib.add("avatars", "g.mp4", b"\x00\x00\x00 ftyp", "video/mp4",
                extra={"chroma_key": True})
    got = lib.get("avatars", a.id)
    assert got.extra["chroma_key"] is True


def test_unknown_kind_raises(tmp_path: Path) -> None:
    lib = Library(tmp_path)
    with pytest.raises(ValueError):
        lib.add("foo", "x", b"", "image/png")  # type: ignore[arg-type]
