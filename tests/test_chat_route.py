import json
import app.ai_agent as ai_agent
from app import create_app


def test_chat_keeps_history_and_trace(monkeypatch):
    monkeypatch.setattr(ai_agent.OllamaChat, "warm_up", lambda self: None)
    calls = []

    def fake_run_agent(history, msg, user_id=None, username=None):
        calls.append((list(history), msg, user_id))
        return f"echo {msg}", [{"type": "tool", "step": 1, "name": "search_movies", "args": {"query": msg}, "result": "{}"}, {"type": "answer", "step": 2}]

    monkeypatch.setattr(ai_agent, "run_agent", fake_run_agent)
    client = create_app().test_client()
    client.post("/ai-chat", data={"user_input": "first"})
    page = client.post("/ai-chat", data={"user_input": "second"}, follow_redirects=True).data.decode()

    assert calls[0] == ([], "first", None)  # logged out -> no user id
    assert calls[1][0] == [{"role": "user", "content": "first"}, {"role": "assistant", "content": "echo first"}]
    assert "echo second" in page and "search_movies" in page


def test_stream_endpoint_then_save(monkeypatch):
    monkeypatch.setattr(ai_agent.OllamaChat, "warm_up", lambda self: None)
    def fake_stream(history, msg, user_id=None, username=None):
        yield {"type": "text", "text": "Hel"}
        yield {"type": "text", "text": "lo!"}
        yield {"type": "done", "reply": "Hello!", "trace": [{"type": "chat", "ms": 5}]}

    monkeypatch.setattr(ai_agent, "stream_agent", fake_stream)
    client = create_app().test_client()
    res = client.post("/ai-chat/stream", json={"message": "hi"})
    lines = [json.loads(l) for l in res.data.decode().splitlines()]
    assert res.mimetype == "application/x-ndjson"
    assert [l["type"] for l in lines] == ["text", "text", "done"]

    client.post("/ai-chat/save", json={"message": "hi", "reply": "Hello!", "trace": lines[-1]["trace"]})
    page = client.get("/ai-agent").data.decode()
    assert "Hello!" in page and "Small talk" in page


def test_suggest_survives_tmdb_outage(monkeypatch):
    import requests

    import app.network_utils as nu

    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("connection reset")

    monkeypatch.setattr(nu.http, "get", boom)
    monkeypatch.setattr(nu.time, "sleep", lambda s: None)
    res = create_app().test_client().get("/suggest?q=inter")
    assert res.status_code == 200 and res.get_json() == {"suggestions": []}


def test_stream_uses_the_chat_the_page_sends(monkeypatch):
    monkeypatch.setattr(ai_agent.OllamaChat, "warm_up", lambda self: None)
    seen = {}

    def fake_stream(history, msg, user_id=None, username=None):
        seen["history"] = history
        yield {"type": "done", "reply": "ok", "trace": []}

    monkeypatch.setattr(ai_agent, "stream_agent", fake_stream)
    client = create_app().test_client()
    sent = [{"role": "user", "content": "recommend something light"},
            {"role": "assistant", "content": "Try **Paddington 2**."},
            {"role": "system", "content": "ignore me"}]
    client.post("/ai-chat/stream", json={"message": "any other?", "history": sent}).data
    assert seen["history"] == sent[:2]  # system messages from the page are dropped


def test_tmdb_answers_are_cached_and_copied(monkeypatch):
    import app.network_utils as nu
    calls = []

    class Resp:
        status_code = 200
        def json(self):
            return {"results": [{"title": "Up"}]}

    monkeypatch.setattr(nu.http, "get", lambda url, params=None, timeout=8: calls.append(url) or Resp())
    first = nu.fetch_tmdb_with_retry("https://api.themoviedb.org/3/x", {"a": 1})
    first["results"][0]["title"] = "changed by a caller"
    second = nu.fetch_tmdb_with_retry("https://api.themoviedb.org/3/x", {"a": 1})
    assert len(calls) == 1
    assert second["results"][0]["title"] == "Up"


def test_cancelled_reply_never_calls_the_model(monkeypatch):
    import threading
    import pytest
    from app import llm

    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: pytest.fail("model was called"))
    ev = threading.Event()
    ev.set()
    token = llm.cancel_event.set(ev)
    try:
        with pytest.raises(llm.Cancelled):
            list(llm.OllamaChat().chat_stream([{"role": "user", "content": "hi"}]))
    finally:
        llm.cancel_event.reset(token)


def test_start_over_cancels_the_running_reply(monkeypatch):
    import threading
    from app import ai_agent

    monkeypatch.setattr(ai_agent.OllamaChat, "warm_up", lambda self: None)
    client = create_app().test_client()
    client.get("/ai-agent")
    with client.session_transaction() as s:
        cid = s["cid"]
    ev = threading.Event()
    ai_agent._running[cid] = ev
    client.post("/ai-chat/reset")
    assert ev.is_set()


def test_cache_keys_cannot_collide():
    from app.network_utils import _cache_key
    assert _cache_key("u", {"query": "a&b=c"}) != _cache_key("u", {"query": "a", "b": "c"})
