"""Agent loop tests with a scripted fake model and stubbed TMDB. No network or DB needed."""
import json

import pytest

import app.tools as tools
from app.agent import detect_title, is_small_talk, run_agent, stream_agent


class FakeLLM:
    """Returns pre-scripted assistant messages and records what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.tools_sent = []

    def chat_stream(self, messages, tools=None, max_tokens=None):
        self.calls.append([dict(m) for m in messages])
        self.tools_sent.append(bool(tools))
        reply = self.replies.pop(0)
        text = reply.get("content") or ""
        if text:  # stream it in two chunks, like Ollama does
            yield "text", text[: len(text) // 2]
            yield "text", text[len(text) // 2:]
        yield "message", reply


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
    llm = FakeLLM({"content": "Hi! I'm great. Want a pick for tonight?"})
    events = list(stream_agent([], "hey, how are you doing?", user_id=7, llm=llm))
    assert "".join(e["text"] for e in events if e["type"] == "text") == "Hi! I'm great. Want a pick for tonight?"
    assert [t["type"] for t in events[-1]["trace"]] == ["chat", "total"]
    assert llm.tools_sent == [False]  # small talk: no tool list sent to the model
    assert fake_tmdb == []  # and nothing was looked up


@pytest.mark.parametrize("text,small", [
    ("hey how are you?", True), ("what's your name", True), ("thanks!", True),
    ("recommend a movie", False), ("I'm tired", False), ("Something like Interstellar", False),
])
def test_small_talk_detection(text, small):
    assert is_small_talk(text) is small


def test_title_is_prefetched_with_streaming(fake_tmdb, monkeypatch):
    monkeypatch.setattr(tools, "fetch_tmdb_with_retry", lambda url, params=None, **kw: (
        {"results": [{"id": 2, "title": "Paddington 2", "release_date": "2017-11-10", "genre_ids": [35]}]}
        if url.endswith("/search/movie") else
        {"results": {tools.WATCH_REGION: {"flatrate": [{"provider_name": "Netflix"}]}}}))
    assert detect_title("Where can I stream Paddington 2?") == "Paddington 2"
    llm = FakeLLM({"content": "Paddington 2 is on Netflix."})
    reply, trace = run_agent([], "Where can I stream Paddington 2?", llm=llm)
    assert len(llm.calls) == 1
    assert "Netflix" in llm.calls[0][0]["content"]
    assert [t["name"] for t in trace if t["type"] == "prefetch"] == ["search_movies", "where_to_watch"]


def test_tool_call_written_as_text_is_still_run(fake_tmdb):
    llm = FakeLLM(
        {"content": 'Let me check. {"name": "where_to_watch", "arguments": {"movie_id": 2}}'},
        {"content": "It's on Netflix."},
    )
    events = list(stream_agent([], "recommend a movie", llm=llm))
    assert {"type": "reset"} in events  # the raw tool-call text is wiped from the screen
    assert events[-1]["reply"] == "It's on Netflix."
    assert any(t.get("name") == "where_to_watch" for t in events[-1]["trace"] if t["type"] == "tool")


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
    reply, trace = run_agent([], "recommend a movie", llm=llm)
    assert reply == "done"
    tools_run = [t for t in trace if t["type"] == "tool"]
    assert "Unknown tool" in tools_run[0]["result"]
    assert "Netflix" in tools_run[1]["result"]


def test_step_limit_stops_a_looping_model(fake_tmdb):
    llm = FakeLLM(*[tool_call("search_movies", query="x")] * 3)
    reply, trace = run_agent([], "recommend a movie", llm=llm, max_steps=3)
    assert {"type": "limit", "step": 3} in trace
    assert "circles" in reply


def test_think_blocks_are_hidden_even_when_split():
    from app.llm import ThinkFilter

    f = ThinkFilter()
    chunks = ["<thi", "nk>let me reason", "</th", "ink>Hi there", "! a<b ok"]
    assert "".join(f.feed(c) for c in chunks) == "Hi there! a<b ok"


@pytest.mark.parametrize("user,chunks,expected", [
    ("Movies like Gone Girl", ["Movies like Gone Girl /no_", "think\n\nHow about ", "Parasite?"], "How about Parasite?"),
    ("I'm tired, something light tonight", ["I'm tired, something light tonight! How", " about Coco?"], "How about Coco?"),
    ("hey how are you", ["I'm", " doing great!"], "I'm doing great!"),
    ("hey", ["Sure /no_think thing"], "Sure thing"),
    ("hey", ["Hey!"], "Hey!"),
])
def test_echo_of_user_message_is_dropped(user, chunks, expected):
    from app.agent import EchoFilter

    f = EchoFilter(user)
    assert ("".join(f.feed(c) for c in chunks) + f.flush()).strip() == expected


def test_model_that_only_parrots_the_question_is_nudged(fake_tmdb):
    llm = FakeLLM({"content": "Movies like Gone Girl /no_think"}, {"content": "Try Parasite (2019)."})
    reply, trace = run_agent([], "Movies like Gone Girl", llm=llm)
    assert reply == "Try Parasite (2019)."
    assert len(llm.calls) == 2
