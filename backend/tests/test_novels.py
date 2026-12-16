def test_create_and_get_novel(client):
    res = client.post("/novels", json={"name": "Coiling Dragon"})
    assert res.status_code == 200
    body = res.json()
    assert body["name"] == "Coiling Dragon"
    assert isinstance(body["id"], int)

    res = client.get(f"/novels/{body['id']}")
    assert res.status_code == 200
    assert res.json()["name"] == "Coiling Dragon"


def test_list_novels_with_pagination(client):
    for i in range(3):
        client.post("/novels", json={"name": f"Novel {i}"})

    assert len(client.get("/novels").json()) == 3
    page = client.get("/novels", params={"offset": 1, "limit": 1}).json()
    assert [n["name"] for n in page] == ["Novel 1"]


def test_list_novels_limit_is_capped(client):
    assert client.get("/novels", params={"limit": 101}).status_code == 422


def test_create_novel_requires_name(client):
    assert client.post("/novels", json={}).status_code == 422


def test_update_novel(client, novel):
    res = client.patch(f"/novels/{novel['id']}", json={"name": "Renamed"})
    assert res.status_code == 200
    assert res.json()["name"] == "Renamed"
    assert client.get(f"/novels/{novel['id']}").json()["name"] == "Renamed"


def test_delete_novel(client, novel):
    res = client.delete(f"/novels/{novel['id']}")
    assert res.status_code == 200
    assert res.json() == {"ok": True}
    assert client.get(f"/novels/{novel['id']}").status_code == 404


def test_missing_novel_returns_404(client):
    assert client.get("/novels/999").status_code == 404
    assert client.patch("/novels/999", json={"name": "x"}).status_code == 404
    assert client.delete("/novels/999").status_code == 404
