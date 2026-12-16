# app/routes.py
from flask import Blueprint, redirect, render_template, flash, url_for
import psycopg2
import time
from app.genre_mapping import get_genre_names, map_genre_names_to_ids
from app.movie_filter_utils import get_movies_by_filter
from app.mood_utils import map_mood_to_genres, analyze_sentiment_polarity
from flask_login import login_required, current_user
from app.database_utils import get_db_connection

from app.user import User
from app.language_mapping import (
    get_language_name,
    map_language_name_to_code,
    language_lookup,
)
from flask import jsonify
from flask import request, json
from app.network_utils import fetch_tmdb_with_retry
from app import comfort
from concurrent.futures import ThreadPoolExecutor
import os
import requests
import logging
from dotenv import load_dotenv

load_dotenv()
api_key = os.getenv("TMDB_API_KEY") or os.getenv("tmdb_api_key")
main = Blueprint("main", __name__)


def log_mood(user_id, mood):
    """Record a mood pick so the agent's mood-history tool has data."""
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO mood_logs (user_id, mood, timestamp) VALUES (%s, %s, NOW())",
            (user_id, mood),
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:  # logging a mood must never break recommendations
        logging.warning(f"Could not log mood: {e}")


@main.route("/")
def home():
    return render_template("home.html")


@main.route("/search")
def search():
    query = request.args.get("query", "").strip()
    if not query:
        return redirect(url_for("main.home"))

    url = "https://api.themoviedb.org/3/search/movie"
    params = {"api_key": api_key, "query": query}
    data = fetch_tmdb_with_retry(url, params=params)
    movies = data.get("results", []) if data else []
    for movie in movies:
        overview = movie.get("overview", "")
        movie["predicted_mood"] = analyze_sentiment_polarity(overview)
        genre_ids = movie.get("genre_ids", [])
        language_codes = movie.get("original_language", "")
        movie["genre_names"] = get_genre_names(genre_ids)
        movie["original_language"] = get_language_name(language_codes)
    return render_template("results.html", movies=movies, query=query)


@main.route("/suggest", methods=["GET"])
def suggest():
    """Title autocomplete. Never errors: on any TMDB problem it just suggests nothing."""
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"suggestions": []})
    data = fetch_tmdb_with_retry(
        "https://api.themoviedb.org/3/search/movie",
        params={"api_key": api_key, "query": query},
        retries=1,
    )
    results = (data or {}).get("results", []) if isinstance(data, dict) else []
    return jsonify({"suggestions": [m.get("title") for m in results if m.get("title")][:5]})


@main.route("/mood")
def mood_recommendation():
    mood = request.args.get("mood", "").capitalize()
    if mood == "Tired":
        selected_mood = "tired"
    elif mood == "Happy":
        selected_mood = "happy"
    elif mood == "Romantic":
        selected_mood = "romantic"
    elif mood == "Intense":
        selected_mood = "intense"
    elif mood == "Thrilling":
        selected_mood = "thrilling"
    else:
        selected_mood = "sad"
    genre_ids = map_mood_to_genres().get(mood, [])
    if current_user.is_authenticated and mood in map_mood_to_genres():
        log_mood(current_user.id, mood)
    url = "https://api.themoviedb.org/3/discover/movie"
    params = {
        "api_key": api_key,
        "with_genres": ",".join(genre_ids),
        "sort_by": "vote_average.desc",
        "vote_count.gte": 300,  # skip obscure films rated 10/10 by a handful of people
    }
    movie_data = fetch_tmdb_with_retry(url, params=params)
    # response = requests.get(url, params=params)
    # data = response.json()
    if movie_data is None:
        flash(
            "⚠️ Could not fetch movie data from TMDB. Please try again shortly.",
            "warning",
        )
        return redirect(url_for("main.home"))

    movies = movie_data.get("results", [])
    # 2. Add analyzed mood sentiment (from overview)
    for movie in movies:
        overview = movie.get("overview", "")
        movie["predicted_mood"] = analyze_sentiment_polarity(overview)
        genre_ids = movie.get("genre_ids", [])
        language_codes = movie.get("original_language", "")
        movie["genre_names"] = get_genre_names(genre_ids)
        movie["original_language"] = get_language_name(language_codes)

    return render_template(
        "results.html", movies=movies, query=mood, selected_mood=selected_mood
    )


@main.route("/couple-form", methods=["GET", "POST"])
def couple_form():
    if request.method == "POST":
        # Capture form data and pass it as query parameters via redirect
        mood_a = request.form.get("mood_a", "")
        genres_a = request.form.getlist("genres_a")
        mood_b = request.form.get("mood_b", "")
        genres_b = request.form.getlist("genres_b")

        return redirect(
            url_for(
                "main.couple_recommendations",
                mood_a=mood_a,
                mood_b=mood_b,
                genres_a=genres_a,
                genres_b=genres_b,
            )
        )

    return render_template("couple_form.html")


@main.route("/couple", methods=["GET"])
def couple_recommendations():
    # Get moods from both users and normalize
    mood_a = request.args.get("mood_a", "").capitalize()
    mood_b = request.args.get("mood_b", "").capitalize()

    print("Mood A:", mood_a)
    print("Mood B:", mood_b)
    # get selected genres as lists

    genres_a = request.args.getlist("genres_a")
    genres_b = request.args.getlist("genres_b")

    print("Genres A:", genres_a)
    print("Genres B:", genres_b)

    # set mood based genres, map genres to mood of both users and merge them
    mood_genres = set(
        map_mood_to_genres().get(mood_a, []) + map_mood_to_genres().get(mood_b, [])
    )

    # Merge genres for both
    selected_genres = set(genres_a + genres_b)

    final_genres = list(
        mood_genres & selected_genres
        or mood_genres | selected_genres
        or selected_genres
    )

    # Prepare TMDB API request
    url = "https://api.themoviedb.org/3/discover/movie"
    params = {
        "api_key": api_key,
        "with_genres": "|".join(final_genres),  # any of the couple's genres
        "sort_by": "vote_average.desc",
        "vote_count.gte": 300,  # skip obscure films rated 10/10 by a handful of people
    }
    try:
        movie_data = fetch_tmdb_with_retry(url, params=params)
        # response = requests.get(url, params=params)
        # data = response.json()
        movies = movie_data.get("results", []) if movie_data else []
    except requests.exceptions.RequestException as e:
        print("URL:", url)
        print("Params:", params)
        print("❌ TMDB request failed:", e)
        movies = []
    for movie in movies:
        overview = movie.get("overview", "")
        movie["predicted_mood"] = analyze_sentiment_polarity(overview)
        genre_ids = movie.get("genre_ids", [])
        language_codes = movie.get("original_language", "")
        movie["genre_names"] = get_genre_names(genre_ids)
        movie["original_language"] = get_language_name(language_codes)
    return render_template(
        "results.html", movies=movies, query=final_genres, couple_mode=True
    )


@main.route("/mark_watched", methods=["POST"])
@login_required
def mark_watched():
    movie_id = request.form.get("movie_id")
    movie_title = request.form.get("movie_title")
    if not movie_id:
        flash("Could not tell which movie to mark.", "warning")
        return redirect(request.referrer or url_for("main.home"))

    conn = get_db_connection()
    cur = conn.cursor()
    # One row per (user, movie); bump the count if it already exists.
    cur.execute(
        """
        INSERT INTO watched_movies (user_id, movie_id, movie_title, watch_count, last_watched)
        VALUES (%s, %s, %s, 1, NOW())
        ON CONFLICT (user_id, movie_id)
        DO UPDATE SET watch_count = watched_movies.watch_count + 1, last_watched = NOW()
        RETURNING watch_count
        """,
        (current_user.id, movie_id, movie_title),
    )
    watch_count = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()

    film = comfort.status(current_user.id, movie_id)
    was_comfort = film and film["manual"] is None and film["points"] - comfort.POINTS["watch"] >= comfort.COMFORT_POINTS
    if film and film["comfort"] and not was_comfort and film["manual"] is None:
        flash(f"🧸 '{movie_title}' is now a Comfort Film! ({' · '.join(film['reasons'])})")
    elif watch_count > 1:
        flash(f"Movie marked as watched! You've watched it {watch_count} times.")
    else:
        flash("Movie marked as watched!", category="success")

    return redirect(request.referrer or url_for("main.home"))


@main.route("/comfort_films")
@login_required
def comfort_films():
    """Comfort films with the reasons each one is there, plus films that are nearly there."""
    films = comfort.comfort_films(current_user.id)

    def details(film):
        data = fetch_tmdb_with_retry(
            f"https://api.themoviedb.org/3/movie/{film['movie_id']}", params={"api_key": api_key, "language": "en-US"}
        ) or {"id": film["movie_id"], "title": film["title"]}
        data["genre_names"] = [g["name"] for g in data.get("genres", [])]
        data["comfort"] = film
        return data

    with ThreadPoolExecutor(max_workers=6) as pool:
        movies = list(pool.map(details, films))
    return render_template(
        "results.html", movies=movies, comfort_mode=True,
        nearly=comfort.nearly(current_user.id), comfort_points=comfort.COMFORT_POINTS, points=comfort.POINTS,
    )


@main.route("/comfort/<action>", methods=["POST"])
@login_required
def comfort_change(action):
    """Add or remove a film by hand ('auto' hands it back to the signals)."""
    movie_id, title = request.form.get("movie_id"), request.form.get("movie_title")
    states = {"add": "added", "remove": "removed", "auto": None}
    if action not in states or not (movie_id or "").isdigit():
        flash("Could not tell which movie you meant.", "warning")
    else:
        comfort.set_manual(current_user.id, int(movie_id), title, states[action])
        flash({"add": f"🧸 Added '{title}' to your Comfort Films.",
               "remove": f"Removed '{title}' from your Comfort Films.",
               "auto": f"'{title}' is back to automatic."}[action])
    return redirect(request.referrer or url_for("main.comfort_films"))


@main.route("/film-signal", methods=["POST"])
def film_signal():
    """The page reports when you open a film's details or click Where to watch (counts toward comfort films)."""
    data = request.get_json(silent=True, force=True) or {}
    if current_user.is_authenticated and data.get("kind") in ("open", "pick") and str(data.get("movie_id", "")).isdigit():
        comfort.record(current_user.id, int(data["movie_id"]), str(data.get("title", ""))[:200] or None, data["kind"])
    return ("", 204)


@main.route("/filter-form")
def filter_form():
    return render_template("filter.html", language_lookup=language_lookup)


@main.route("/filter")
def filter_movies():
    genre = request.args.get("genre") or ""
    year = request.args.get("year") or ""
    language = request.args.get("language") or ""
    languagecode = map_language_name_to_code(language) if language else None

    genre_ids = map_genre_names_to_ids(genre) if genre else []
    movies = get_movies_by_filter(genre_ids=genre_ids, year=year or None, language=languagecode)

    return render_template(
        "results.html", movies=movies, query=" ".join(p for p in (genre, year, language) if p) or "All movies"
    )
