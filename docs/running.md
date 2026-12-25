# Running it

## On your computer

You need [uv](https://docs.astral.sh/uv/) and Node.js 22.12 or newer.

```sh
cd api && uv run python dev.py        # the API and a worker, with a PostgreSQL of their own in api/.dev
cd web && npm ci && npm run dev       # the website on http://localhost:5173, reloads when you change something
```

After a change in `web/schemas.py` or a route, run `npm run types` in `web`, so that TypeScript knows about it.

## On a server, with Docker

```sh
cat > .env <<'END'
OWNER_PASSWORD=<a long random password>
APP_PASSWORD=<another one>
ORIGIN=https://clawback.example.com
DEMO=0
TRUST_PROXY=1
END
docker compose up --build --detach
```

This starts the database, creates the tables, and runs one web server on port 8000 and one worker. Put a proxy in front of it that
adds HTTPS and sets `X-Real-IP`, such as Caddy or nginx. Without such a proxy keep `TRUST_PROXY=0`, or visitors could choose
their own address and get around the limits.

More invoices than one worker can read: `docker compose up --detach --scale worker=3`.

## On Vercel, with a hosted PostgreSQL

`vercel.json` describes the website and the API as one project. There is no worker there, so set `INLINE_READING=1`, and the API
reads an invoice while the person waits. Reminders by email need a worker and are not sent there.

1. Create a PostgreSQL database. Any version from 16 on works.
2. Create an ordinary user for the app. Hosts often give you one that can ignore row-level security, and Clawback refuses to
   start with it.
   ```sql
   CREATE ROLE clawback_app LOGIN PASSWORD '<a long random password>';
   ```
3. Create the tables from your computer:
   ```sh
   cd api
   DATABASE_URL=<as clawback_app> ADMIN_DATABASE_URL=<as the owner> uv run python -m clawback migrate
   ```
4. Set `DATABASE_URL` (as `clawback_app`), `ORIGIN`, `TRUST_PROXY=1` and `INLINE_READING=1` in the project, and deploy.

## Settings

All settings are environment variables. [`.env.example`](../.env.example) explains each of them.

## Looking after it

- **Is it alive?** `GET /api/health` answers 200, or 503 if the database can't be reached. It also gives the age of the oldest
  file that waits to be read. If `oldest_seconds` keeps growing, add workers. If `failed_today` is high, look at the logs of the
  worker.
- **Logs** are JSON, one line per event, without names, links or addresses. Each answer has an `X-Request-Id`, and the same id is in
  the log and in the message that a person sees after an error.
- **Check a server from outside:** `python3 deploy/smoke.py https://clawback.example.com photo.jpg` adds a photo to the demo and
  waits until it has been read. It needs `DEMO=1`.
- **Backups:** everything is in PostgreSQL, including the photos. `pg_dump` is a full backup, and `pg_restore` brings everything back.
- **Updates:** run `migrate` first, then the new version. A worker finishes the invoice it's reading before it stops, for which it
  needs up to a minute.
- **Somebody forgot their password** and the server can't send email: `python -m clawback reset-password their@email`.
