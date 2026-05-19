from pathlib import Path

from dhp.job import Job, Variation


def test_job_creates_workdir(tmp_path: Path) -> None:
    script = tmp_path / "s.txt"
    script.write_text("hello world", encoding="utf-8")
    job = Job.new(script, tmp_path / "out")
    assert job.workdir.exists()
    assert job.script_text == "hello world"


def test_variation_fingerprint_stable() -> None:
    v1 = Variation(avatar="a.png", opening="hi", bgm="b.m4a")
    v2 = Variation(avatar="a.png", opening="hi", bgm="b.m4a")
    assert v1.fingerprint() == v2.fingerprint()
    v3 = Variation(avatar="b.png", opening="hi", bgm="b.m4a")
    assert v1.fingerprint() != v3.fingerprint()


def test_manifest_roundtrip(tmp_path: Path) -> None:
    s = tmp_path / "x.txt"
    s.write_text("body", encoding="utf-8")
    job = Job.new(s, tmp_path / "out")
    job.variation = Variation(avatar="a", opening="o")
    p = job.write_manifest()
    assert p.exists()
    import json
    data = json.loads(p.read_text())
    assert data["variation"]["avatar"] == "a"
    assert data["variation_fp"]
