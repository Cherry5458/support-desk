# Runbook

**Set up and run:** see the README. **Test:** `python manage.py test`.

**Redis and MongoDB (optional):** `docker compose --profile nosql up` with
`REDIS_URL=redis://redis:6379/0` and `MONGO_URL=mongodb://mongo:27017` in `.env`.

## Deploy (Render and Neon)

1. Create a Neon database. Locally, set `DATABASE_URL` to it and run `python manage.py setup`.
   This empties the store tables first. The local database was 97 MB.
2. Render web service: build `pip install -r requirements.txt`, start
   `uvicorn app.api:app --host 0.0.0.0 --port $PORT`.
3. Set `DATABASE_URL`, `OPENAI_API_KEY`, `STAFF_API_KEY`. Set `DEMO_MODE=1` only for a public
   demo on synthetic data, and keep the rate limit low.

## Troubleshoot

| Symptom | Cause and fix |
|---|---|
| `/chat` returns 503 | no `SERVICE_API_KEY` and demo mode off |
| every case escalates, "assistant is unavailable" | OpenAI key, model name or quota; see the log |
| connection refused on 5440 | `python manage.py db-start` |
| `initdb` or `pg_ctl` not found | add PostgreSQL's `bin` folder to PATH |
| sealed hash error | the file was edited; restore it |
