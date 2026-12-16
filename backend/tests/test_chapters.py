from sqlmodel import Session, select

from app.db import reconcile_interrupted_translations
from app.types import Chapter, ChapterStatus, GlossaryUpdate


def _upload(client, novel_id, number=1, text="第一章 林动来了。"):
    return client.post(
        f"/novels/{novel_id}/chapters",
        data={"number": str(number), "source_text": text},
    )


# --- upload + pipeline ------------------------------------------------------


def test_upload_text_runs_pipeline(client, novel, llm):
    llm.terms = [GlossaryUpdate(source_term="林动", preferred_translation="Lin Dong")]
    llm.translation = "Chapter 1: Lin Dong arrives."

    res = _upload(client, novel["id"])
    assert res.status_code == 200
    # The response is sent before the background task runs.
    assert res.json()["status"] == "pending"

    chapter = client.get(f"/novels/{novel['id']}/chapters/{res.json()['id']}").json()
    assert chapter["status"] == "completed"
    assert chapter["translated_text"] == "Chapter 1: Lin Dong arrives."
    assert chapter["new_terms_count"] == 1
    assert chapter["error"] is None

    glossary = client.get(f"/novels/{novel['id']}/glossary").json()
    assert [(e["source_term"], e["translation"]) for e in glossary] == [
        ("林动", "Lin Dong")
    ]
    # Freshly extracted terms are fed to the translator.
    assert llm.translate_calls[0]["glossary_lines"] == "- 林动 => Lin Dong"
    assert llm.written_files == [(novel["id"], 1, "Chapter 1: Lin Dong arrives.")]


def test_existing_glossary_passed_to_extractor(client, novel, llm):
    client.post(
        f"/novels/{novel['id']}/glossary",
        json={"source_term": "林动", "translation": "Lin Dong"},
    )
    _upload(client, novel["id"])
    assert llm.extract_calls[0]["existing_terms"] == ["林动"]
    assert llm.translate_calls[0]["glossary_lines"] == "- 林动 => Lin Dong"


def test_pipeline_failure_marks_chapter_failed(client, novel, llm):
    llm.error = RuntimeError("OpenRouter down")
    chap = _upload(client, novel["id"]).json()

    chapter = client.get(f"/novels/{novel['id']}/chapters/{chap['id']}").json()
    assert chapter["status"] == "failed"
    assert chapter["error"] == "OpenRouter down"
    assert chapter["translated_text"] is None


def test_upload_html_file(client, novel, llm, monkeypatch):
    import app.routers.chapters as chapters_router

    monkeypatch.setattr(
        chapters_router, "extract_text_from_html", lambda html: "extracted body"
    )
    res = client.post(
        f"/novels/{novel['id']}/chapters",
        data={"number": "1"},
        files={"file": ("ch1.html", b"<html><body>x</body></html>", "text/html")},
    )
    assert res.status_code == 200
    assert res.json()["source_text"] == "extracted body"
    assert llm.translate_calls[0]["source"] == "extracted body"


def test_upload_html_with_no_text_is_400(client, novel):
    res = client.post(
        f"/novels/{novel['id']}/chapters",
        data={"number": "1"},
        files={"file": ("ch1.html", b"<html></html>", "text/html")},
    )
    assert res.status_code == 400


def test_upload_rejects_non_html_file(client, novel):
    res = client.post(
        f"/novels/{novel['id']}/chapters",
        data={"number": "1"},
        files={"file": ("ch1.txt", b"hello", "text/plain")},
    )
    assert res.status_code == 400


def test_upload_rejects_non_utf8(client, novel):
    res = client.post(
        f"/novels/{novel['id']}/chapters",
        data={"number": "1"},
        files={"file": ("ch1.html", b"\xff\xfe\xfa", "text/html")},
    )
    assert res.status_code == 400


def test_upload_rejects_too_large_file(client, novel):
    big = b"a" * (5 * 1024 * 1024 + 1)
    res = client.post(
        f"/novels/{novel['id']}/chapters",
        data={"number": "1"},
        files={"file": ("ch1.html", big, "text/html")},
    )
    assert res.status_code == 413


def test_upload_requires_exactly_one_source(client, novel):
    res = client.post(f"/novels/{novel['id']}/chapters", data={"number": "1"})
    assert res.status_code == 400
    res = client.post(
        f"/novels/{novel['id']}/chapters",
        data={"number": "1", "source_text": "x"},
        files={"file": ("ch1.html", b"<p>x</p>", "text/html")},
    )
    assert res.status_code == 400


def test_duplicate_chapter_number_conflicts(client, novel):
    assert _upload(client, novel["id"]).status_code == 200
    assert _upload(client, novel["id"]).status_code == 409


def test_upload_to_missing_novel_is_404(client, llm):
    assert _upload(client, 999).status_code == 404
    assert llm.extract_calls == []


# --- read / update / delete -------------------------------------------------


def test_list_chapters_ordered_by_number(client, novel):
    for n in (3, 1, 2):
        _upload(client, novel["id"], number=n)
    res = client.get(f"/novels/{novel['id']}/chapters")
    assert [c["number"] for c in res.json()] == [1, 2, 3]


def test_list_chapters_missing_novel_is_404(client):
    assert client.get("/novels/999/chapters").status_code == 404


def test_chapter_from_other_novel_is_404(client, novel):
    other = client.post("/novels", json={"name": "Other"}).json()
    chap = _upload(client, other["id"]).json()
    assert client.get(f"/novels/{novel['id']}/chapters/{chap['id']}").status_code == 404


def test_update_chapter(client, novel):
    chap = _upload(client, novel["id"]).json()
    url = f"/novels/{novel['id']}/chapters/{chap['id']}"
    res = client.patch(url, json={"translated_text": "Hand edited", "number": 5})
    assert res.status_code == 200
    assert res.json()["translated_text"] == "Hand edited"
    assert res.json()["number"] == 5


def test_update_chapter_number_conflict(client, novel):
    _upload(client, novel["id"], number=1)
    second = _upload(client, novel["id"], number=2).json()
    res = client.patch(
        f"/novels/{novel['id']}/chapters/{second['id']}", json={"number": 1}
    )
    assert res.status_code == 409


def test_delete_chapter(client, novel):
    chap = _upload(client, novel["id"]).json()
    url = f"/novels/{novel['id']}/chapters/{chap['id']}"
    assert client.delete(url).json() == {"ok": True}
    assert client.get(url).status_code == 404


# --- retranslate ------------------------------------------------------------


def test_retranslate_reruns_pipeline(client, novel, llm):
    chap = _upload(client, novel["id"]).json()
    llm.translation = "Second pass."
    url = f"/novels/{novel['id']}/chapters/{chap['id']}"

    res = client.post(f"{url}/retranslate")
    assert res.status_code == 200
    assert res.json()["status"] == "pending"
    assert client.get(url).json()["translated_text"] == "Second pass."
    assert len(llm.translate_calls) == 2


def test_retranslate_recovers_failed_chapter(client, novel, llm):
    llm.error = RuntimeError("boom")
    chap = _upload(client, novel["id"]).json()
    llm.error = None
    url = f"/novels/{novel['id']}/chapters/{chap['id']}"

    client.post(f"{url}/retranslate")
    chapter = client.get(url).json()
    assert chapter["status"] == "completed"
    assert chapter["error"] is None


def test_retranslate_in_progress_conflicts(client, novel, session):
    chap = _upload(client, novel["id"]).json()
    db_chap = session.get(Chapter, chap["id"])
    db_chap.status = ChapterStatus.translating
    session.add(db_chap)
    session.commit()

    res = client.post(f"/novels/{novel['id']}/chapters/{chap['id']}/retranslate")
    assert res.status_code == 409


# --- startup reconciliation -------------------------------------------------


def test_reconcile_marks_in_progress_chapters_failed(engine, novel):
    with Session(engine) as s:
        for n, status in enumerate(ChapterStatus, start=10):
            s.add(Chapter(novel_id=novel["id"], number=n, source_text="x", status=status))
        s.commit()

    reconcile_interrupted_translations()

    with Session(engine) as s:
        chapters = s.exec(select(Chapter).where(Chapter.number >= 10)).all()
        by_status = {c.status: 0 for c in chapters}
        for c in chapters:
            by_status[c.status] += 1
        interrupted = [c for c in chapters if c.error == "Interrupted by server restart"]

    # pending/analyzing/translating -> failed; completed and failed untouched.
    assert by_status == {ChapterStatus.completed: 1, ChapterStatus.failed: 4}
    assert len(interrupted) == 3
