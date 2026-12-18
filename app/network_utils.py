import copy
import logging
import threading
import time
from urllib.parse import urlencode

import requests
from flask import g, has_app_context
from requests.adapters import HTTPAdapter

# One shared connection pool for TMDB. Reusing open connections skips a fresh
# TLS handshake on every call, which is both the slow part and the part this
# network keeps resetting.
http = requests.Session()
http.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=32))


def _flag(problem):
    """Remember for this request that TMDB failed, so the page can say so instead of "No movies found"."""
    if has_app_context():
        g.tmdb_error = problem


# Recent TMDB answers, so going back to a mood or a search is instant and
# doesn't depend on the network a second time. TMDB data changes slowly.
CACHE_TTL = 15 * 60
CACHE_MAX = 300
_cache = {}
_cache_lock = threading.Lock()


def _cache_key(url, params):
    # urlencode escapes "&" and "=" inside values, so a search like "a&b=c" can't collide with other params
    return url + "?" + urlencode(sorted((params or {}).items()), doseq=True)


def fetch_tmdb_with_retry(url, params=None, retries=3, delay=0.5):
    """GET a TMDB URL and return its JSON, or None if every attempt fails.
    Never raises, so a flaky connection can't crash a page."""
    key = _cache_key(url, params)
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return copy.deepcopy(hit[1])  # callers edit what they get
    for attempt in range(retries):
        try:
            response = http.get(url, params=params, timeout=8)
            if response.status_code == 200:
                data = response.json()
                with _cache_lock:
                    if len(_cache) >= CACHE_MAX:
                        _cache.pop(next(iter(_cache)))
                    _cache[key] = (time.time(), copy.deepcopy(data))
                return data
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
