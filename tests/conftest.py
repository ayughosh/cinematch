import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SECRET_KEY", "test")
os.environ.setdefault("TMDB_API_KEY", "test")

import pytest


@pytest.fixture(autouse=True)
def _fresh_tmdb_cache():
    """Each test starts with an empty TMDB cache, so one test's data can't leak into another."""
    from app import network_utils
    network_utils._cache.clear()
    yield
    network_utils._cache.clear()
