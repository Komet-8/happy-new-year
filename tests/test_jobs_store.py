import time
from pathlib import Path

from dhp.jobs_store import JobRecord, JobStore


def _wait(pred, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return
        time.sleep(0.02)
    raise AssertionError("timeout")


def test_submit_and_run_success() -> None:
    seen: list[str] = []

    def runner(rec: JobRecord) -> None:
        seen.append(rec.id)

    store = JobStore(runner)
    rec = store.submit(
        script="hi", avatar_id=None, voice_id=None,
        background_id=None, bgm_id=None, encrypt=False,
    )
    _wait(lambda: store.get(rec.id).status == "done")
    assert seen == [rec.id]
    final = store.get(rec.id)
    assert final.progress == 1.0
    assert final.finished_at is not None


def test_runner_exception_marks_failed() -> None:
    def runner(rec: JobRecord) -> None:
        raise RuntimeError("boom")

    store = JobStore(runner)
    rec = store.submit(
        script="x", avatar_id=None, voice_id=None,
        background_id=None, bgm_id=None, encrypt=False,
    )
    _wait(lambda: store.get(rec.id).status == "failed")
    assert "boom" in store.get(rec.id).error


def test_set_stage_advances_progress() -> None:
    holds = [True]

    def runner(rec: JobRecord) -> None:
        store_ref[0].set_stage(rec.id, "tts")
        time.sleep(0.05)
        store_ref[0].set_stage(rec.id, "lipsync")
        while holds[0]:
            time.sleep(0.01)

    store_ref: list[JobStore] = []
    store = JobStore(runner)
    store_ref.append(store)
    rec = store.submit(
        script="x", avatar_id=None, voice_id=None,
        background_id=None, bgm_id=None, encrypt=False,
    )
    _wait(lambda: store.get(rec.id).stage == "lipsync")
    p = store.get(rec.id).progress
    # tts=0.25 + align=0.10 = 0.35
    assert p == 0.35
    holds[0] = False


def test_list_returns_newest_first() -> None:
    def runner(rec: JobRecord) -> None:
        pass

    store = JobStore(runner)
    a = store.submit(script="a", avatar_id=None, voice_id=None,
                     background_id=None, bgm_id=None, encrypt=False)
    time.sleep(0.01)
    b = store.submit(script="b", avatar_id=None, voice_id=None,
                     background_id=None, bgm_id=None, encrypt=False)
    listed = store.list()
    assert listed[0].id == b.id
    assert listed[1].id == a.id
