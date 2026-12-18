FROM python:3.12-slim

WORKDIR /app

# Install dependencies first, from requirements.txt alone, so this layer is
# cached and code changes don't reinstall everything. psycopg2-binary ships its
# own libpq, so no apt packages are needed.
# The pip cache mount and generous timeout/retries make slow or flaky
# connections much less likely to fail the build.
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --default-timeout=100 --retries 10 -r requirements.txt

# Now copy the code (changes here only rebuild this fast layer)
COPY . .

EXPOSE 5000

# gthread workers keep long, streamed Melissa replies alive (sync workers were killed after 120s)
# One worker (with threads) so the TMDB cache and the "cancel this reply" list are shared by every request.
CMD ["gunicorn", "-w", "1", "--worker-class", "gthread", "--threads", "16", "--timeout", "300", "-b", "0.0.0.0:5000", "run:app"]
