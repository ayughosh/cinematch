"""Tools Melissa can call.

Each tool has two parts:
  - a JSON-schema description (TOOL_SPECS) that the model reads
  - a plain Python function that does the work

Tools that touch personal data take the user from ToolContext, which the
server fills in from the login session. The model never chooses whose data
it reads.
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Optional

from app import comfort
from app.database_utils import get_db_connection
from app.genre_mapping import genre_lookup, get_genre_names, map_genre_names_to_ids
from app.language_mapping import map_language_name_to_code
from app.mood_utils import map_mood_to_genres
from app.network_utils import fetch_tmdb_with_retry

TMDB = "https://api.themoviedb.org/3"
WATCH_REGION = os.getenv("WATCH_REGION", "IN")


@dataclass
class ToolContext:
    user_id: Optional[int] = None


def _api_key():
    return os.getenv("TMDB_API_KEY") or os.getenv("tmdb_api_key")


def _tmdb(path, retries=2, **params):
    params["api_key"] = _api_key()
    return fetch_tmdb_with_retry(f"{TMDB}{path}", params=params, retries=retries)


def _brief(movie, overview_chars=120):
    return {
        "id": movie.get("id"),
        "title": movie.get("title"),
        "year": (movie.get("release_date") or "")[:4],
        "rating": movie.get("vote_average"),
        "genres": get_genre_names(movie.get("genre_ids", [])),
        "overview": (movie.get("overview") or "")[:overview_chars],
    }


def _watched_ids(user_id):
    if not user_id:
        return set()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT movie_id FROM watched_movies WHERE user_id = %s", (user_id,))
    ids = {row[0] for row in cur.fetchall()}
    cur.close()
    conn.close()
    return ids


# ---- tool implementations ---------------------------------------------------

def search_movies(ctx, query):
    data = _tmdb("/search/movie", retries=3, query=query)  # a dropped connection shouldn't lose a lookup
    if not data:
        return {"error": "TMDB search failed"}
    # The best match gets its full plot summary, so Melissa can describe it without guessing.
    return {"results": [_brief(m, 500 if i == 0 else 120) for i, m in enumerate(data.get("results", [])[:5])]}


def discover_movies(ctx, genres=None, mood=None, year=None, language=None, min_rating=6.5, exclude_watched=True, match_all=False,
                    max_runtime=None, min_year=None, max_year=None):
    genre_ids = map_genre_names_to_ids(genres or [])
    if mood:
        genre_ids += map_mood_to_genres().get(str(mood).capitalize(), [])
    params = {
        "sort_by": "popularity.desc",
        "vote_average.gte": min_rating,
        "vote_count.gte": 200,  # skip obscure titles with a handful of votes
    }
    if genre_ids:
        params["with_genres"] = ("," if match_all else "|").join(sorted(set(genre_ids)))  # all / any of these genres
    if year:
        params["primary_release_year"] = year
    if min_year:
        params["primary_release_date.gte"] = f"{int(min_year)}-01-01"
    if max_year:
        params["primary_release_date.lte"] = f"{int(max_year)}-12-31"
    if max_runtime:
        params["with_runtime.lte"] = int(max_runtime)
    if language:
        params["with_original_language"] = map_language_name_to_code(language) or language
    data = _tmdb("/discover/movie", **params)
    if not data:
        return {"error": "TMDB discover failed"}
    seen = _watched_ids(ctx.user_id) if exclude_watched else set()
    movies = [_brief(m) for m in data.get("results", []) if m.get("id") not in seen][:5]
    # Attach streaming info up front so the model rarely needs a where_to_watch round-trip.
    with ThreadPoolExecutor(max_workers=5) as pool:
        for movie, providers in zip(movies, pool.map(_streaming, [m["id"] for m in movies])):
            movie["stream"] = providers or "not on a subscription service"
    return {"results": movies}


def _streaming(movie_id):
    info = where_to_watch(None, movie_id)
    return info.get("stream") if info.get("available", True) and "error" not in info else []


def where_to_watch(ctx, movie_id):
    data = _tmdb(f"/movie/{int(movie_id)}/watch/providers")
    if not data:
        return {"error": "TMDB providers lookup failed"}
    region = data.get("results", {}).get(WATCH_REGION)
    if not region:
        return {"region": WATCH_REGION, "available": False}
    names = lambda key: [p["provider_name"] for p in region.get(key, [])]
    return {
        "region": WATCH_REGION,
        "stream": names("flatrate"),
        "rent": names("rent"),
        "buy": names("buy"),
        "source": "JustWatch via TMDB",
    }


def get_watch_history(ctx, limit=15):
    if not ctx.user_id:
        return {"error": "User is not logged in"}
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT movie_id, movie_title, watch_count, last_watched FROM watched_movies
           WHERE user_id = %s ORDER BY last_watched DESC LIMIT %s""",
        (ctx.user_id, int(limit)),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    comfort_ids = {f["movie_id"] for f in comfort.comfort_films(ctx.user_id)}
    return {
        "watched": [
            {"title": t, "times": c, "last": d.strftime("%Y-%m-%d"), "comfort_film": i in comfort_ids}
            for i, t, c, d in rows
        ]
    }


def get_mood_history(ctx, days=7):
    if not ctx.user_id:
        return {"error": "User is not logged in"}
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT mood, timestamp FROM mood_logs
           WHERE user_id = %s AND timestamp >= NOW() - make_interval(days => %s)
           ORDER BY timestamp DESC""",
        (ctx.user_id, int(days)),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {"moods": [{"mood": m, "when": t.strftime("%a %d %b")} for m, t in rows]}


def get_comfort_films(ctx):
    """The user's comfort films, each with why it's there, plus films nearly there."""
    if not ctx.user_id:
        return {"error": "User is not logged in"}
    films = comfort.films(ctx.user_id)
    return {
        "comfort_films": [{"title": f["title"], "why": ", ".join(f["reasons"])} for f in films if f["comfort"]],
        "nearly_there": [{"title": f["title"], "points": f"{f['points']}/{comfort.COMFORT_POINTS}"}
                         for f in films if not f["comfort"] and not f["manual"] and f["points"] >= 2][:5],
    }


def _resolve(title=None, movie_id=None):
    """(id, title, year) for a film, from its id or its title. An exact title match beats TMDB's first result."""
    if movie_id:
        data = _tmdb(f"/movie/{int(movie_id)}") or {}
        return int(movie_id), data.get("title") or title, (data.get("release_date") or "")[:4]
    data = _tmdb("/search/movie", retries=3, query=title) if title else None
    if title and data is None:
        return None, title, "unreachable"
    found = (data or {}).get("results", [])
    exact = [m for m in found if (m.get("title") or "").lower() == title.lower()]
    best = (exact or found or [None])[0]
    if not best:
        return None, title, ""
    return best["id"], best["title"], (best.get("release_date") or "")[:4]


def _set_comfort(ctx, title, movie_id, state):
    if not ctx.user_id:
        return {"error": "The user must log in to keep comfort films."}
    movie_id, title, year = _resolve(title, movie_id)
    if not movie_id:
        if year == "unreachable":
            return {"error": "The movie database (TMDB) didn't answer. Try again in a moment."}
        return {"error": f"Couldn't find a film called '{title}'."}
    before = comfort.status(ctx.user_id, movie_id)
    comfort.set_manual(ctx.user_id, movie_id, title, state)
    return {"ok": True, "title": title, "year": year, "comfort_film": state == "added",
            "was_comfort_film": bool(before and before["comfort"])}


def add_comfort_film(ctx, title=None, movie_id=None):
    return _set_comfort(ctx, title, movie_id, "added")


def remove_comfort_film(ctx, title=None, movie_id=None):
    return _set_comfort(ctx, title, movie_id, "removed")


# ---- registry ---------------------------------------------------------------

def _spec(name, description, properties, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required)},
        },
    }


GENRES = sorted(genre_lookup.values())
MOODS = sorted(map_mood_to_genres().keys())

TOOL_SPECS = [
    _spec("search_movies", "Find movies by title or keywords.",
          {"query": {"type": "string", "description": "Title or keywords"}}, ["query"]),
    _spec("discover_movies",
          "Find well-rated movies by genre, mood, year or language. Skips watched films. Results include where they stream.",
          {
              "genres": {"type": "array", "items": {"type": "string", "enum": GENRES}},
              "mood": {"type": "string", "enum": MOODS},
              "year": {"type": "integer"},
              "min_year": {"type": "integer"},
              "max_runtime": {"type": "integer", "description": "minutes"},
              "language": {"type": "string", "description": "e.g. English, Hindi, Korean"},
              "min_rating": {"type": "number", "description": "TMDB rating 0-10, default 6.5"},
          }),
    _spec("where_to_watch", f"Streaming, rent and buy options for a movie in region {WATCH_REGION}.",
          {"movie_id": {"type": "integer", "description": "TMDB movie id from another tool"}}, ["movie_id"]),
    _spec("get_watch_history", "The logged-in user's recently watched movies and comfort films.",
          {"limit": {"type": "integer"}}),
    _spec("get_mood_history", "Moods the logged-in user picked recently.",
          {"days": {"type": "integer", "description": "How many days back, default 7"}}),
    _spec("get_comfort_films", "The user's comfort films and why each is there.", {}),
    _spec("add_comfort_film", "Add a film to the user's comfort films when they ask.",
          {"title": {"type": "string"}}, ["title"]),
    _spec("remove_comfort_film", "Remove a film from the user's comfort films when they ask.",
          {"title": {"type": "string"}}, ["title"]),
]

TOOLS = {
    "search_movies": search_movies,
    "discover_movies": discover_movies,
    "where_to_watch": where_to_watch,
    "get_watch_history": get_watch_history,
    "get_mood_history": get_mood_history,
    "get_comfort_films": get_comfort_films,
    "add_comfort_film": add_comfort_film,
    "remove_comfort_film": remove_comfort_film,
}


def run_tool(name, args, ctx):
    """Run a tool and return its result as a JSON string for the model."""
    fn = TOOLS.get(name)
    if not fn:
        return json.dumps({"error": f"Unknown tool {name}"})
    allowed = set(fn.__code__.co_varnames[1:fn.__code__.co_argcount])
    clean = {k: v for k, v in (args or {}).items() if k in allowed}
    try:
        return json.dumps(fn(ctx, **clean), default=str)
    except Exception as e:  # report tool errors to the model instead of crashing the chat
        return json.dumps({"error": f"{type(e).__name__}: {e}"})
