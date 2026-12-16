from app.glossary import format_for_prompt, merge_updates, scan_existing
from app.types import GlossaryUpdate


def _create(client, novel_id, source_term="林动", translation="Lin Dong"):
    return client.post(
        f"/novels/{novel_id}/glossary",
        json={"source_term": source_term, "translation": translation},
    )


def test_create_and_list_glossary_sorted(client, novel):
    assert _create(client, novel["id"], "b-term", "B").status_code == 200
    assert _create(client, novel["id"], "a-term", "A").status_code == 200

    res = client.get(f"/novels/{novel['id']}/glossary")
    assert res.status_code == 200
    assert [e["source_term"] for e in res.json()] == ["a-term", "b-term"]


def test_duplicate_source_term_conflicts(client, novel):
    assert _create(client, novel["id"]).status_code == 200
    assert _create(client, novel["id"], translation="Other").status_code == 409


def test_same_term_allowed_in_different_novels(client, novel):
    other = client.post("/novels", json={"name": "Other"}).json()
    assert _create(client, novel["id"]).status_code == 200
    assert _create(client, other["id"]).status_code == 200


def test_get_update_delete_entry(client, novel):
    entry = _create(client, novel["id"]).json()
    base = f"/novels/{novel['id']}/glossary/{entry['id']}"

    assert client.get(base).json()["translation"] == "Lin Dong"

    res = client.patch(base, json={"translation": "Lin Tung"})
    assert res.status_code == 200
    assert res.json()["translation"] == "Lin Tung"
    assert res.json()["source_term"] == "林动"

    assert client.delete(base).json() == {"ok": True}
    assert client.get(base).status_code == 404


def test_update_to_existing_term_conflicts(client, novel):
    _create(client, novel["id"], "a", "A")
    second = _create(client, novel["id"], "b", "B").json()
    res = client.patch(
        f"/novels/{novel['id']}/glossary/{second['id']}", json={"source_term": "a"}
    )
    assert res.status_code == 409


def test_entry_from_other_novel_is_404(client, novel):
    other = client.post("/novels", json={"name": "Other"}).json()
    entry = _create(client, other["id"]).json()
    assert client.get(f"/novels/{novel['id']}/glossary/{entry['id']}").status_code == 404


def test_missing_novel_returns_404(client):
    assert client.get("/novels/999/glossary").status_code == 404
    assert _create(client, 999).status_code == 404


# --- pure helpers -----------------------------------------------------------


def test_scan_existing_is_case_insensitive():
    glossary = {"Azure Cloud": "AC", "林动": "Lin Dong", "absent": "X"}
    found = scan_existing("The azure cloud sect met 林动.", glossary)
    assert found == {"Azure Cloud": "AC", "林动": "Lin Dong"}


def test_format_for_prompt():
    assert format_for_prompt({}) is None
    assert format_for_prompt({"b": "B", "A": "a"}) == "- A => a\n- b => B"


def test_merge_updates_first_write_wins(session, novel):
    existing = {"林动": "Lin Dong"}
    updates = [
        GlossaryUpdate(source_term="林动", preferred_translation="Lin Tung"),
        GlossaryUpdate(source_term="  岩  ", preferred_translation=" Yan "),
        GlossaryUpdate(source_term="", preferred_translation="Empty"),
        GlossaryUpdate(source_term="空", preferred_translation="   "),
    ]
    added = merge_updates(session, novel["id"], existing, updates)
    assert added == 1
    assert existing == {"林动": "Lin Dong", "岩": "Yan"}
