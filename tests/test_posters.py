import app.posters as posters
from app import create_app


class FakeResp:
    def __init__(self, status=200, ctype="image/jpeg", content=b"jpg"):
        self.status_code, self.headers, self.content = status, {"Content-Type": ctype}, content


def test_image_proxy_only_serves_tmdb_poster_files(monkeypatch):
    seen = []
    monkeypatch.setattr(posters.requests, "get", lambda url, timeout: seen.append(url) or FakeResp())
    client = create_app().test_client()
    ok = client.get("/tmdb-img/w342/abcDEF123.jpg")
    assert ok.status_code == 200 and ok.data == b"jpg" and "max-age" in ok.headers["Cache-Control"]
    assert seen == ["https://image.tmdb.org/t/p/w342/abcDEF123.jpg"]
    assert client.get("/tmdb-img/original/abcDEF123.jpg").status_code == 404  # size not allowed
    assert client.get("/tmdb-img/w342/..%2Fsecret.jpg").status_code == 404
    assert client.get("/tmdb-img/w342/abcdef.exe").status_code == 404
    assert len(seen) == 1


def test_image_proxy_rejects_non_images(monkeypatch):
    monkeypatch.setattr(posters.requests, "get", lambda url, timeout: FakeResp(ctype="text/html"))
    assert create_app().test_client().get("/tmdb-img/w185/abcdef1.jpg").status_code == 404


def test_poster_wall_lists_and_caches(monkeypatch):
    calls = []
    def fake(url, params=None, retries=3, **kw):
        calls.append(params["page"])
        return {"results": [{"poster_path": f"/poster{params['page']}x.jpg", "title": "T"}, {"poster_path": None}]}
    monkeypatch.setattr(posters, "fetch_tmdb_with_retry", fake)
    posters._wall.update(at=0.0, posters=[])
    client = create_app().test_client()
    assert client.get("/poster-wall.json").get_json()["posters"] == [{"file": "poster1x.jpg", "title": "T"}, {"file": "poster2x.jpg", "title": "T"}]
    client.get("/poster-wall.json")
    assert calls == [1, 2]  # second call served from cache


def test_poster_wall_empty_when_tmdb_down(monkeypatch):
    monkeypatch.setattr(posters, "fetch_tmdb_with_retry", lambda *a, **k: None)
    posters._wall.update(at=0.0, posters=[])
    assert create_app().test_client().get("/poster-wall.json").get_json() == {"posters": []}
