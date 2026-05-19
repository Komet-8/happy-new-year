from pathlib import Path

from dhp.stages.align import _chunk_text, _redistribute, _seconds_to_srt, _segments_to_srt


def test_chunk_text_splits_on_punctuation() -> None:
    text = "你好。这是测试，请注意；好的！"
    chunks = _chunk_text(text, max_chars=20)
    assert len(chunks) >= 3
    assert all(c for c in chunks)


def test_chunk_text_enforces_max_chars() -> None:
    text = "一" * 100
    chunks = _chunk_text(text, max_chars=10)
    assert all(len(c) <= 10 for c in chunks)
    assert "".join(chunks) == text


def test_seconds_to_srt() -> None:
    assert _seconds_to_srt(0) == "00:00:00,000"
    assert _seconds_to_srt(3661.5) == "01:01:01,500"


def test_segments_to_srt_writes_valid(tmp_path: Path) -> None:
    p = tmp_path / "x.srt"
    _segments_to_srt(
        [{"start": 0.0, "end": 1.5, "text": "hi"},
         {"start": 1.5, "end": 3.0, "text": "there"}],
        p,
    )
    body = p.read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:01,500" in body
    assert "00:00:01,500 --> 00:00:03,000" in body


def test_redistribute_handles_empty_words() -> None:
    assert _redistribute(["a", "b"], []) == []


def test_redistribute_assigns_timestamps() -> None:
    words = [
        {"word": "一", "start": 0.0, "end": 0.5},
        {"word": "二", "start": 0.5, "end": 1.0},
        {"word": "三", "start": 1.0, "end": 1.5},
        {"word": "四", "start": 1.5, "end": 2.0},
    ]
    out = _redistribute(["一二", "三四"], words)
    assert len(out) == 2
    assert out[0]["start"] == 0.0
    assert out[1]["end"] == 2.0
