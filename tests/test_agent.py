"""Agent loop tests with a scripted fake model and stubbed TMDB. No network or DB needed."""
import json

import pytest

import app.tools as tools
from app.agent import run_agent


class FakeLLM:
    """Returns pre-scripted assistant messages and records what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append([dict(m) for m in messages])
        return self.replies.pop(0)


def tool_call(name, **args):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


@pytest.fixture
def fake_tmdb(monkeypatch):
    requests = []

    def fake(url, params=None, **kw):
        requests.append((url, params))
        if url.endswith("/discover/movie"):
            return {"results": [
                {"id": 1, "title": "Seen It", "release_date": "2001-01-01", "genre_ids": [35]},
                {"id": 2, "title": "Paddington 2", "release_date": "2017-11-10", "genre_ids": [35, 10751], "vote_average": 7.6},
            ]}
        if url.endswith("/watch/providers"):
            return {"results": {tools.WATCH_REGION: {"flatrate": [{"provider_name": "Netflix"}]}}}
        return None

    monkeypatch.setattr(tools, "fetch_tmdb_with_retry", fake)
    monkeypatch.setattr(tools, "_watched_ids", lambda user_id: {1} if user_id else set())
    monkeypatch.setitem(tools.TOOLS, "get_watch_history", lambda ctx, limit=15: {"watched": []})
    monkeypatch.setitem(tools.TOOLS, "get_mood_history", lambda ctx, days=7: {"moods": []})
    return requests


def test_plain_answer_needs_no_tools(fake_tmdb):
    llm = FakeLLM({"content": "Hi! Tell me your mood."})
    reply, trace = run_agent([], "hello", llm=llm)
    assert reply == "Hi! Tell me your mood."
    assert [t["type"] for t in trace] == ["answer", "total"]
    assert fake_tmdb == []  # no mood word, so nothing was prefetched


def test_mood_message_is_answered_in_one_model_call(fake_tmdb):
    llm = FakeLLM({"content": "Watch Paddington 2 (2017) on Netflix."})
    reply, trace = run_agent([], "I'm so tired tonight", user_id=7, llm=llm)

    assert len(llm.calls) == 1  # candidates were prefetched, so no tool round-trips
    system = llm.calls[0][0]["content"]
    assert "Paddington 2" in system and "Netflix" in system  # streaming info attached
    assert "Seen It" not in system  # already-watched film filtered out
    assert [t["type"] for t in trace] == ["prefetch", "prefetch", "answer", "total"]


def test_tool_loop_feeds_results_back(fake_tmdb):
    llm = FakeLLM(
        tool_call("discover_movies", mood="Tired"),
        tool_call("where_to_watch", movie_id=2),
        {"content": "Watch Paddington 2 (2017) on Netflix."},
    )
    reply, trace = run_agent([], "what should I watch?", username="ayu", llm=llm)

    assert "Paddington 2" in reply
    assert [t.get("name") for t in trace if t["type"] == "tool"] == ["discover_movies", "where_to_watch"]
    # second model call saw the discover results, with the already-watched film removed
    tool_msg = llm.calls[1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_name"] == "discover_movies"
    titles = [m["title"] for m in json.loads(tool_msg["content"])["results"]]
    assert titles == ["Seen It", "Paddington 2"]  # logged out: nothing to filter
    # mood "Tired" became genre ids on the TMDB request
    assert fake_tmdb[0][1]["with_genres"] == "10751|16|35"


def test_model_cannot_pick_whose_history_it_reads(fake_tmdb, monkeypatch):
    seen = {}

    def fake_history(ctx, limit=15):
        seen["user_id"] = ctx.user_id
        return {"watched": []}

    monkeypatch.setitem(tools.TOOLS, "get_watch_history", fake_history)
    llm = FakeLLM(tool_call("get_watch_history", user_id=4, limit=3), {"content": "ok"})
    run_agent([], "what have I watched?", user_id=7, llm=llm)
    assert seen["user_id"] == 7  # the model's user_id=4 was ignored


def test_logged_out_history_is_refused():
    out = json.loads(tools.run_tool("get_mood_history", {}, tools.ToolContext(user_id=None)))
    assert out == {"error": "User is not logged in"}


def test_unknown_tool_and_string_arguments(fake_tmdb):
    llm = FakeLLM(
        {"content": "", "tool_calls": [{"function": {"name": "nope", "arguments": "{}"}}]},
        {"content": "", "tool_calls": [{"function": {"name": "where_to_watch", "arguments": '{"movie_id": 2}'}}]},
        {"content": "done"},
    )
    reply, trace = run_agent([], "x", llm=llm)
    assert reply == "done"
    tools_run = [t for t in trace if t["type"] == "tool"]
    assert "Unknown tool" in tools_run[0]["result"]
    assert "Netflix" in tools_run[1]["result"]


def test_step_limit_stops_a_looping_model(fake_tmdb):
    llm = FakeLLM(*[tool_call("search_movies", query="x")] * 3)
    reply, trace = run_agent([], "x", llm=llm, max_steps=3)
    assert {"type": "limit", "step": 3} in trace
    assert "circles" in reply
