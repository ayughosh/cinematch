"""Comfort films: the scoring rules and how Melissa handles comfort requests. No DB needed."""
import pytest

import app.tools as tools
from app import comfort
from app.agent import comfort_request, run_agent
from tests.test_agent import FakeLLM, fake_tmdb  # noqa: F401  (fixture)


def test_watches_alone_still_work():
    assert not comfort.is_comfort(comfort.score(watches=1), None)
    assert comfort.is_comfort(comfort.score(watches=2), None)


def test_signals_add_up():
    points = comfort.score(watches=1, opens=2, mentions=1)  # 3 + 2 + 1
    assert points == comfort.COMFORT_POINTS and comfort.is_comfort(points, None)
    assert comfort.reasons(watches=1, opens=2, mentions=1) == ["Watched 1×", "Opened 2×", "Came up in chat 1×"]


def test_manual_choice_wins():
    assert comfort.is_comfort(0, "added")
    assert not comfort.is_comfort(100, "removed")
    assert comfort.reasons(manual="added", picks=1) == ["You added it", "Went with it 1×"]


@pytest.mark.parametrize("text,expected", [
    ("add Paddington 2 to my comfort films", ("add", "Paddington 2")),
    ("please remove The Love Bug from my comfort list", ("remove", "The Love Bug")),
    ("add it to comfort films", ("add", None)),
    ("make this a comfort film", ("add", None)),
    ("recommend a comfort movie", None),
    ("what are my comfort films?", None),
])
def test_comfort_request(text, expected):
    assert comfort_request(text) == expected


def _fake_comfort_tools(monkeypatch):
    """add/remove tools backed by a dict, like the real ones (manual choice, was-it-comfort-before)."""
    state, calls = {}, []

    def change(action):
        def tool(ctx, title=None, movie_id=None):
            calls.append((action, ctx.user_id, title))
            was = state.get(title, False)
            state[title] = action == "add"
            return {"ok": True, "title": title, "year": "2017", "was_comfort_film": was}
        return tool
    monkeypatch.setitem(tools.TOOLS, "add_comfort_film", change("add"))
    monkeypatch.setitem(tools.TOOLS, "remove_comfort_film", change("remove"))
    return calls


def test_melissa_adds_the_film_she_just_suggested(fake_tmdb, monkeypatch):
    calls = _fake_comfort_tools(monkeypatch)
    history = [{"role": "user", "content": "something light"},
               {"role": "assistant", "content": "Try **Paddington 2** (2017)."}]
    llm = FakeLLM()  # the confirmation is templated: no model call at all
    reply, trace = run_agent(history, "add it to my comfort films", user_id=7, llm=llm)
    assert calls == [("add", 7, "Paddington 2")]
    assert reply == "Added *Paddington 2* (2017) to your Comfort Films. 🧸 It stays there until you remove it."
    assert llm.calls == []


def test_pronouns_remove_then_add_back(fake_tmdb, monkeypatch):
    calls = _fake_comfort_tools(monkeypatch)
    history = [{"role": "user", "content": "add Paddington 2 to my comfort films"}]
    reply, _ = run_agent(history, "add Paddington 2 to my comfort films", user_id=7, llm=FakeLLM())
    history += [{"role": "assistant", "content": reply}, {"role": "user", "content": "thanks"},
                {"role": "assistant", "content": "You're welcome!"}]  # the film isn't in the last reply
    reply, _ = run_agent(history, "take it off my comfort films", user_id=7, llm=FakeLLM())
    assert reply.startswith("Removed *Paddington 2* (2017)")
    history += [{"role": "user", "content": "take it off my comfort films"}, {"role": "assistant", "content": reply}]
    reply, _ = run_agent(history, "add it back to my comfort films", user_id=7, llm=FakeLLM())
    assert reply.startswith("Added *Paddington 2*")  # not "already in your Comfort Films"
    assert [c[0] for c in calls] == ["add", "remove", "add"]


def test_no_film_no_confirmation(fake_tmdb, monkeypatch):
    calls = _fake_comfort_tools(monkeypatch)
    reply, _ = run_agent([], "take it off my comfort films", user_id=7, llm=FakeLLM())
    assert reply == "Which film should I remove from your Comfort Films?" and calls == []
    reply, _ = run_agent([], "add Up to my comfort films", user_id=None, llm=FakeLLM())
    assert reply.startswith("Log in first") and calls == []


def test_melissa_lists_comfort_films_with_reasons(fake_tmdb, monkeypatch):
    monkeypatch.setitem(tools.TOOLS, "get_comfort_films", lambda ctx: {
        "comfort_films": [{"title": "Up", "why": "Watched 2×"}], "nearly_there": [{"title": "Coco", "points": "4/6"}]})
    llm = FakeLLM({"content": "Up, because you've watched it twice."})
    run_agent([], "what are my comfort films?", user_id=7, llm=llm)
    system = llm.calls[0][0]["content"]
    assert "- Up (Watched 2×)" in system and "Coco 4/6" in system


def test_talking_about_a_film_counts(fake_tmdb, monkeypatch):
    seen = []
    monkeypatch.setattr(comfort, "record", lambda *a: seen.append(a))
    monkeypatch.setitem(tools.TOOLS, "search_movies", lambda ctx, query: {"results": [
        {"id": 2, "title": "Paddington 2", "year": "2017", "genres": ["Comedy"], "overview": "A bear."}]})
    monkeypatch.setitem(tools.TOOLS, "where_to_watch", lambda ctx, movie_id: {"stream": []})
    run_agent([], "tell me about Paddington 2", user_id=7, llm=FakeLLM({"content": "A bear."}))
    assert seen == [(7, 2, "Paddington 2", "mention")]
