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


def test_melissa_adds_the_film_she_just_suggested(fake_tmdb, monkeypatch):
    added = []
    monkeypatch.setitem(tools.TOOLS, "add_comfort_film",
                        lambda ctx, title=None, movie_id=None: added.append((ctx.user_id, title)) or {"ok": True, "title": title})
    history = [{"role": "user", "content": "something light"},
               {"role": "assistant", "content": "Try **Paddington 2** (2017)."}]
    llm = FakeLLM({"content": "Done! Paddington 2 is now a comfort film."})
    reply, trace = run_agent(history, "add it to my comfort films", user_id=7, llm=llm)
    assert added == [(7, "Paddington 2")]
    assert "Done: added Paddington 2 to the user's Comfort Films." in llm.calls[0][0]["content"]
    assert llm.tools_sent == [False]  # already done in code: no tool list needed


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
