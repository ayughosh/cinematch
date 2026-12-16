import logging
import time

import requests
from flask import g, has_app_context


def _flag(problem):
    """Remember for this request that TMDB failed, so the page can say so instead of "No movies found"."""
    if has_app_context():
        g.tmdb_error = problem


def fetch_tmdb_with_retry(url, params=None, retries=3, delay=0.5):
    """GET a TMDB URL and return its JSON, or None if every attempt fails.
    Never raises, so a flaky connection can't crash a page."""
    for attempt in range(retries):
        try:
            response = requests.get(url, params=params, timeout=8)
            if response.status_code == 200:
                return response.json()
            logging.warning(f"TMDB returned {response.status_code}: {response.text[:200]}")
            if response.status_code == 401:
                _flag("key")
                return None  # retrying won't help: the API key is wrong
            if response.status_code == 404:
                return None  # unknown id
        except (requests.exceptions.RequestException, ValueError) as e:
            logging.error(f"TMDB attempt {attempt + 1} failed: {e}")
        if attempt < retries - 1:
            time.sleep(delay * (attempt + 1))
    _flag("unreachable")
    return None
