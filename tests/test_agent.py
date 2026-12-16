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
    ("hi", ["Hi", " there! 👋 How can I help?"], "Hi there! 👋 How can I help?"),
    ("hi", ["Hidden gems coming up!"], "Hidden gems coming up!"),
    ("recommend a film", ["Recommend a film? ", "Sure: Coco."], "Sure: Coco."),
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


# --- Conversation memory -------------------------------------------------

MOVIE_CHAT = [
    {"role": "user", "content": "recommend something light"},
    {"role": "assistant", "content": "Try **Paddington 2** (2017) on Netflix, pure warmth."},
]


def test_small_talk_reads_the_whole_chat(fake_tmdb):
    history = [{"role": "user", "content": f"msg {i}"} for i in range(10)]
    llm = FakeLLM({"content": "Sure!"})
    run_agent(history, "hey again", llm=llm)
    assert len(llm.calls[0]) == 1 + 10 + 1  # system + every earlier message + this one


@pytest.mark.parametrize("text,small", [
    ("any other one?", False), ("what is it about?", False), ("I already asked for something", False),
    ("thanks!", True), ("hey", True),
])
def test_follow_ups_after_movie_talk_are_not_small_talk(text, small):
    assert is_small_talk(text, MOVIE_CHAT) is small


def test_what_is_it_about_uses_tmdb_overview(fake_tmdb, monkeypatch):
    plot = "Paddington, now happily settled with the Brown family, picks up odd jobs to buy a gift."
    monkeypatch.setitem(tools.TOOLS, "search_movies", lambda ctx, query: {"results": [
        {"id": 2, "title": "Paddington 2", "year": "2017", "genres": ["Comedy"], "overview": plot}]})
    monkeypatch.setitem(tools.TOOLS, "where_to_watch", lambda ctx, movie_id: {"stream": ["Netflix"]})
    llm = FakeLLM({"content": "A bear takes odd jobs to buy a gift."})
    reply, trace = run_agent(MOVIE_CHAT, "what is it about?", llm=llm)
    system = llm.calls[0][0]["content"]
    assert plot in system and "overview" in system
    assert any(t.get("name") == "search_movies" and t["args"] == {"query": "Paddington 2"} for t in trace)


def test_any_other_recommendation_redoes_request_without_repeats(fake_tmdb):
    llm = FakeLLM({"content": "How about something else?"})
    reply, trace = run_agent(MOVIE_CHAT, "any other recommendation?", llm=llm)
    system = llm.calls[0][0]["content"]
    assert "Already suggested in this chat (pick something DIFFERENT): Paddington 2" in system
    assert any(t.get("args") == {"mood": "Tired"} for t in trace)  # "light" from the earlier message
    assert llm.calls[0][1:3] == MOVIE_CHAT  # and the model sees the chat itself


def test_titles_in_reply():
    from app.agent import titles_in_reply
    assert titles_in_reply("Try **The Love Bug** (1968). Or *Up* (2009).") == ["The Love Bug", "Up"]
    assert titles_in_reply('I\'ll go with "Forrest Gump" (1994) on Netflix.') == ["Forrest Gump"]


def test_filter_without_genre_does_not_crash(monkeypatch):
    from app import create_app
    import app.movie_filter_utils as mfu
    monkeypatch.setattr(mfu, "fetch_tmdb_with_retry", lambda url, params=None: {"results": []})
    res = create_app().test_client().get("/filter")
    assert res.status_code == 200


def test_tmdb_outage_shows_retry_notice(monkeypatch):
    from app import create_app
    import app.network_utils as nu
    import requests

    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("offline")
    monkeypatch.setattr(nu.requests, "get", boom)
    monkeypatch.setattr(nu.time, "sleep", lambda s: None)
    page = create_app().test_client().get("/filter?genre=Comedy").data.decode()
    assert "couldn't reach the movie database" in page and "Retry" in page
    assert "No movies found" not in page


# --- Follow-ups keep earlier constraints --------------------------------

def test_constraints():
    from app.agent import constraints
    assert constraints("something funny under 2 hours") == {"max_runtime": 120}
    assert constraints("less than 90 mins please") == {"max_runtime": 90}
    assert constraints("something like that but newer") == {"newer": True}


def test_like_that_but_newer_keeps_runtime_and_mood(fake_tmdb, monkeypatch):
    monkeypatch.setitem(tools.TOOLS, "search_movies", lambda ctx, query: {"results": [
        {"id": 120467, "title": "The Grand Budapest Hotel", "year": "2014", "genres": ["Comedy", "Drama"]}]})
    history = [{"role": "user", "content": "something funny under 2 hours"},
               {"role": "assistant", "content": "Try **The Grand Budapest Hotel** (2014)."}]
    llm = FakeLLM({"content": "Try Paddington 2."})
    reply, trace = run_agent(history, "something like that but newer", llm=llm)
    discover = [params for url, params in fake_tmdb if url.endswith("/discover/movie")]
    assert discover and discover[0]["with_runtime.lte"] == 120
    assert discover[0]["primary_release_date.gte"] == "2015-01-01"
    assert discover[0]["with_genres"] == "18,35"  # Comedy and Drama, like the reference film
    system = llm.calls[0][0]["content"]
    assert "under 120 minutes, released 2015 or later" in system
    assert "do NOT pick The Grand Budapest Hotel" in system


def test_whats_x_about_looks_it_up(fake_tmdb, monkeypatch):
    monkeypatch.setitem(tools.TOOLS, "search_movies", lambda ctx, query: {"results": [
        {"id": 27205, "title": query, "year": "2010", "genres": ["Action"], "overview": "A thief who steals secrets."}]})
    monkeypatch.setitem(tools.TOOLS, "where_to_watch", lambda ctx, movie_id: {"stream": []})
    llm = FakeLLM({"content": "A thief steals secrets through dreams."})
    run_agent([], "what's Inception about?", llm=llm)
    assert "Looked up 'Inception'" in llm.calls[0][0]["content"]
    assert "A thief who steals secrets." in llm.calls[0][0]["content"]


def test_made_up_pick_is_sent_back_once(fake_tmdb):
    llm = FakeLLM({"content": "How about *The World's End* (2013)?"}, {"content": "How about *Paddington 2* (2017)?"})
    reply, trace = run_agent([], "something light tonight", llm=llm)
    assert reply == "How about *Paddington 2* (2017)?"
    assert "The World's End is not in the facts" in llm.calls[1][-1]["content"]


def test_made_up_streaming_service_is_corrected():
    from app.agent import fix_streaming
    facts = ("- The Grand Budapest Hotel (2014) · Comedy · not on a subscription service\n"
             "- Paddington 2 (2017) · streams on Netflix, Prime Video")
    assert fix_streaming("Try *The Grand Budapest Hotel* (2014)! Quirky fun. It streams on Prime Video.", facts) == \
        "Try *The Grand Budapest Hotel* (2014)! Quirky fun. It isn't on a subscription streaming service in your region."
    ok = "Try *Paddington 2* (2017). It streams on Netflix."
    assert fix_streaming(ok, facts) == ok
