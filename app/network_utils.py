import logging
import time

import requests


def fetch_tmdb_with_retry(url, params=None, retries=3, delay=0.5):
    """GET a TMDB URL and return its JSON, or None if every attempt fails.
    Never raises, so a flaky connection can't crash a page."""
    for attempt in range(retries):
        try:
            response = requests.get(url, params=params, timeout=8)
            if response.status_code == 200:
                return response.json()
            logging.warning(f"TMDB returned {response.status_code}: {response.text[:200]}")
            if response.status_code in (401, 404):
                return None  # retrying won't help (bad key or unknown id)
        except (requests.exceptions.RequestException, ValueError) as e:
            logging.error(f"TMDB attempt {attempt + 1} failed: {e}")
        time.sleep(delay * (attempt + 1))
    return None
