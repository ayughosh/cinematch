# Cinematch

Cinematch helps you decide what to watch tonight. You can pick by mood, choose together in couple mode, keep track of comfort films, or ask **Melissa**, an AI agent who picks one film and tells you where to stream it.

## Run it

```bash
cp .env.example .env      # fill in TMDB_API_KEY, SECRET_KEY, POSTGRES_PASSWORD
docker compose up --build
```

On first start, Ollama downloads Melissa's model (`OLLAMA_MODEL`, default `qwen3:4b`), which takes a few minutes. The schema in `db/schema.sql` is loaded into a fresh database automatically. For an existing database, run:

```bash
docker compose exec -T db psql -U postgres -d cinematch < db/schema.sql
```

## How Melissa works

The agent is hand-written, with no framework, so each part is easy to read:

| File | What it does |
|---|---|
| `app/llm.py` | Posts the conversation and tool descriptions to Ollama's `/api/chat` |
| `app/agent.py` | The loop: ask the model, run any tools it requests, feed the results back, and stop on a plain-text answer or after 6 steps |
| `app/tools.py` | Tool schemas and their Python implementations: `search_movies`, `discover_movies`, `where_to_watch`, `get_watch_history`, `get_mood_history` |

Tools that read personal data get the user from the login session, never from the model. The chat page has a "How Melissa decided" panel that shows every tool call.

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest
```

The agent tests use a scripted fake model and a stubbed TMDB, so they need no network.

Movie data from [TMDB](https://www.themoviedb.org/). Streaming availability from JustWatch via TMDB.
