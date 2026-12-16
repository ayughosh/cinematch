import app.ai_agent as ai_agent
from app import create_app


def test_chat_keeps_history_and_trace(monkeypatch):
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
