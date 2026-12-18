"""Posters for the 3D wall (home page and login).

/poster-wall.json lists popular film posters from TMDB (cached for a few hours).
/tmdb-img/<size>/<file> serves a TMDB poster from Cinematch's own address, so the
3D scene can use it as a WebGL texture without cross-origin trouble.
Both fail softly: the wall falls back to the classic posters from the old collage.
"""
import os
import re
import threading
import time

import requests
from flask import Blueprint, Response, abort, jsonify

from app.network_utils import fetch_tmdb_with_retry, http

posters_bp = Blueprint("posters", __name__)

SIZES = {"w185", "w342", "w500"}
FILE_RE = re.compile(r"^[A-Za-z0-9_-]{5,64}\.(jpg|jpeg|png)$")
CACHE_SECONDS = 6 * 3600
_wall = {"at": 0.0, "posters": []}
_lock = threading.Lock()


def popular_posters():
    """Poster file names of currently popular films, newest list cached for 6 hours."""
    with _lock:
        if _wall["posters"] and time.time() - _wall["at"] < CACHE_SECONDS:
            return _wall["posters"]
    api_key = os.getenv("TMDB_API_KEY") or os.getenv("tmdb_api_key")
    found = []
    for page in (1, 2):
        data = fetch_tmdb_with_retry(
            "https://api.themoviedb.org/3/movie/popular",
            params={"api_key": api_key, "page": page}, retries=1,
        )
        if not data:
            break
        for movie in data.get("results", []):
            path = (movie.get("poster_path") or "").lstrip("/")
            if FILE_RE.match(path):
                found.append({"file": path, "title": movie.get("title", "")})
    with _lock:
        if found:
            _wall.update(at=time.time(), posters=found)
        return _wall["posters"]


@posters_bp.route("/poster-wall.json")
def poster_wall():
    return jsonify(posters=popular_posters())


@posters_bp.route("/tmdb-img/<size>/<filename>")
def tmdb_image(size, filename):
    if size not in SIZES or not FILE_RE.match(filename):
        abort(404)
    try:
        r = http.get(f"https://image.tmdb.org/t/p/{size}/{filename}", timeout=8)
    except requests.exceptions.RequestException:
        abort(502)
    if r.status_code != 200 or not r.headers.get("Content-Type", "").startswith("image/"):
        abort(404)
    return Response(r.content, mimetype=r.headers["Content-Type"],
                    headers={"Cache-Control": "public, max-age=604800, immutable"})


@posters_bp.route("/client-log", methods=["POST"])
def client_log():
    """Browser-side 3D problems (script errors, lost WebGL), so they show up in the server logs."""
    from flask import request
    import logging
    if (request.content_length or 0) > 4096:
        return ("", 413)
    raw = request.stream.read(2000).decode("utf-8", "replace")
    ua = request.headers.get("User-Agent", "")[:120]
    # repr-style escaping keeps a newline in the text from faking extra log lines
    clean = lambda s: s.encode("unicode_escape").decode("ascii")
    logging.warning("CLIENT 3D: %s | %s", clean(raw), clean(ua))
    return ("", 204)
