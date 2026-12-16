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
    try:
        query = request.args.get("q", "")
    except Exception as e:
        print("Error fetching query:", e)
        print(query)

    if not query:
        print("No query provided")
        # Handle the case where no query is provided
        return jsonify({"suggestions": []})

    url = "https://api.themoviedb.org/3/search/movie"
    params = {"api_key": api_key, "query": query}

    response = requests.get(url, params=params)
    data = response.json()
    suggestions = [movie["title"] for movie in data.get("results", [])][
        :5
    ]  # Top 5 matches

    return jsonify({"suggestions": suggestions})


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

    if watch_count >= 3:
        flash(
            f"🎥 '{movie_title}' is now a Comfort Film! You've watched it {watch_count} times! 🧸"
        )
    elif watch_count > 1:
        flash(f"Movie marked as watched! You've watched it {watch_count} times.")
    else:
        flash("Movie marked as watched!", category="success")

    return redirect(request.referrer or url_for("main.home"))


@main.route("/comfort_films")
@login_required
def comfort_films():
    # Inner helper function only for this route
    def get_comfort_movies_for_user(user_id):
        # Only fetch for the logged-in user
        conn = get_db_connection()
        cur = conn.cursor()

        # 📋 Fetch movies where watch_count >= 3
        cur.execute(
            """SELECT movie_id, movie_title, watch_count FROM watched_movies WHERE user_id = %s AND watch_count >= 3""",
            (user_id,),
        )
        rows = cur.fetchall()
        comfort_movies = []

        for row in rows:
            movie_id = row[0]  # (movie_id,) tuple

            # Fetch movie details from TMDB
            tmdb_url = f"https://api.themoviedb.org/3/movie/{movie_id}"
            params = {"api_key": api_key, "language": "en-US"}
            movie_data = fetch_tmdb_with_retry(tmdb_url, params=params)
            if movie_data:
                comfort_movies.append(movie_data)
            else:
                logging.warning(f"⚠️ Failed to fetch movie {movie_id} retries")

        conn.commit()
        cur.close()
        conn.close()
        return comfort_movies

    comfort_movies = get_comfort_movies_for_user(current_user.id)
    # 🎯 Pass these movies to movie_list.html or results.html
    return render_template("results.html", movies=comfort_movies, comfort_mode=True)


@main.route("/filter-form")
def filter_form():
    return render_template("filter.html", language_lookup=language_lookup)


@main.route("/filter")
def filter_movies():
    genre = request.args.get("genre")
    year = request.args.get("year")
    language = request.args.get("language") or ""
    languagecode = map_language_name_to_code(language) if language else None

    genre_ids = map_genre_names_to_ids(genre)
    movies = get_movies_by_filter(genre_ids=genre_ids, year=year, language=languagecode)

    return render_template(
        "results.html", movies=movies, query=f"{genre} {year} {language}"
    )
