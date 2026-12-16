# Cinematch

Cinematch helps you decide what to watch tonight. You can pick by mood, choose together in couple mode, keep track of comfort films, or ask **Melissa**, an AI agent who picks one film and tells you where to stream it.

## Run it

```bash
cp .env.example .env      # fill in TMDB_API_KEY, SECRET_KEY, POSTGRES_PASSWORD
docker compose up --build
```

On first start, Ollama downloads Melissa's model (`OLLAMA_MODEL`, default `qwen3:1.7b`), which takes a minute or two. The schema in `db/schema.sql` is loaded into a fresh database automatically. For an existing database, run:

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

Small talk ("hey, how are you?") skips the agent entirely: one short call with no tools, which takes about a second. Replies stream word by word. For movie asks: small local models are slow, and every loop step is a full model call. So the agent *prefetches* in code what it almost always needs: your watch history, plus candidate films (with where they stream) when your message names a mood, and the film itself (or similar films) when you name a title. Most chats then finish in a single model call. The model is kept loaded (`OLLAMA_KEEP_ALIVE`) and warmed up when you open the chat page.

**Speed tips:** pick a smaller model in `.env` (see the list in `.env.example`). On a Mac, or a PC with a GPU, install Ollama natively and set `OLLAMA_BASE_URL=http://host.docker.internal:11434`. Docker can't use the Mac GPU, so the native app is much faster.

Tools that read personal data get the user from the login session, never from the model. The chat page has a "How Melissa decided" panel that shows every prefetch, tool call and model call with its time, so you can compare models.

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest
```

The agent tests use a scripted fake model and a stubbed TMDB, so they need no network.

Movie data from [TMDB](https://www.themoviedb.org/). Streaming availability from JustWatch via TMDB.
