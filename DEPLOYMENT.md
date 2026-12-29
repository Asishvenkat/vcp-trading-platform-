# Run and recover a local paper desk

PivotFlow is a single-operator simulator. Keep it on a trusted computer. The browser, API, database and worker have no route for sending orders to an exchange. Broker data is optional and remains separate from replay. There is no production deployment or live trading switch.

## Quick start

From the repository root on Linux or macOS with Bash, Python 3.12+, Node 24.15+ and npm installed, run `./demo`. On first use, allow time for dependencies, migrations and the client build. Visit [127.0.0.1:3000](http://127.0.0.1:3000). The local demo signs in automatically on first visit. Select **Open demo** if signed out. No API keys are required.

The script starts one FastAPI process with the built React UI and in-process scheduling. The default database is `backend/pivot.sqlite`. To change the port use `PORT=3001 ./demo`. Stop the server with Ctrl+C. Replay and orders survive restarts. Pause replay before stopping if you want to resume manually.

## Local Docker Compose stack

Use Docker with BuildKit and Compose v2.20+ for the PostgreSQL 17 and Redis 7.4 configuration. A fresh checkout only needs a random, URL-safe database password. This command creates a private file and refuses to overwrite an existing one.

```bash
umask 077
python3 - <<'PY'
from pathlib import Path
import secrets
template = Path(".env.example").read_text()
with Path(".env").open("x") as destination:
    destination.write(template.replace("POSTGRES_PASSWORD=", "POSTGRES_PASSWORD=" + secrets.token_hex(32)))
PY
docker compose config --quiet
docker compose up --build --wait
docker compose ps
curl --fail http://127.0.0.1:3000/api/health
```

If `.env` already exists, set `POSTGRES_PASSWORD` in it to a fresh hexadecimal value before creating the database. Keep the same value for an existing volume. Changing the file alone cannot rotate an initialized PostgreSQL password. Use `PIVOT_PORT=3001` to run Compose alongside the lightweight demo. These two configurations use independent databases.

Only the app port is published, on loopback. The database, Redis queue and worker communicate over the Compose network. The app applies Alembic migrations before serving and waits for healthy dependencies. The worker starts after the app health check succeeds. Keep one API process and one worker. Redis uses AOF in the redis-data volume for scheduled jobs. PostgreSQL stores the desk, journal, imported instruments, candles and login sessions.

Use `docker compose logs --tail=100 app worker` for diagnostics and `docker compose exec worker arq --check app.jobs.WorkerSettings` for worker health. Stop with `docker compose down`. Retain the named database volume. Run `docker compose up --build --wait` again after code or configuration changes.

## Credentials and defaults

- The sample settings are in [.env.example](.env.example). The lightweight process uses `DATABASE_URL` and `REDIS_URL`. Compose supplies its own values for both. Leave `REDIS_URL` empty for in-process jobs. `ENABLE_SCHEDULER=false` disables wall-clock maintenance. User-controlled market replay is independent.
- An empty `PASSWORD_HASH` permits anyone with local access to enter the same demo. For a password-protected desk, generate an Argon2id hash with the command below after installing backend dependencies, set `OPERATOR_NAME` and paste the hash into `.env` as a **single-quoted** value. Restart the app and worker. Password mode disables demo login. `SECURE_COOKIE=true` requires HTTPS.
- Keep `.env` private, outside shared archives and Git. Avoid commands that print resolved Compose settings. Protect access to the Docker daemon. Do not embed secrets in the frontend, Docker build arguments or Git history.
- See [BROKERS.md](BROKERS.md) for the optional read-only FYERS connector. Use `WITH_FYERS_SOCKET=true` before rebuilding the image to include the optional socket library. An external broker token, client secret or Telegram token requires a password-protected desk. Leave all external credentials empty during tests and restores.

```bash
backend/.venv/bin/python -c 'from argon2 import PasswordHasher; from getpass import getpass; print(PasswordHasher().hash(getpass("Operator password: ")))'
```

## Backup and restore

Pause replay. Use a private backup location outside the repository, restrict file permissions and encrypt off-machine copies. Keep the source version, operator settings and database backup together in your recovery plan. Store secrets separately. Use only trusted backups.

### SQLite

The SQLite backup API includes committed changes in the write-ahead log. The following example creates a fresh snapshot of the default local desk and clears session tokens only in the copy.

```bash
umask 077
python3 - <<'PY'
from pathlib import Path
import sqlite3
target = Path("../pivot-backup.sqlite")
target.touch(exist_ok=False)
with sqlite3.connect("file:backend/pivot.sqlite?mode=ro", uri=True) as source, sqlite3.connect(target) as backup:
    source.backup(backup)
    backup.execute("DELETE FROM login_session")
    assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
PY
```

To restore, stop the server, copy the backup to a **new** filename and start the desk against the copy. This preserves both the original database and backup.

```bash
cp -n ../pivot-backup.sqlite backend/restored.sqlite
DATABASE_URL=sqlite:///./restored.sqlite ./demo
```

Use the same `DATABASE_URL` for subsequent starts once verified. If the destination already exists, choose another filename to avoid reusing an older database.

### PostgreSQL

Create a custom-format archive without login sessions. The following commands assume Compose is running under its default project name. Use a unique archive name for each run.

```bash
umask 077
docker compose exec -T db pg_dump -U pivot -d pivot -Fc --exclude-table-data=public.login_session > ../pivot-backup.dump
docker compose exec -T db pg_restore --list < ../pivot-backup.dump
```

To rehearse a restore, choose a new Compose project name and an unused local port. Start only its database, restore the archive, then allow the app to migrate it. Use a copy of the environment settings with external credentials removed.

```bash
docker compose -p pivot-restore up --wait db
docker compose -p pivot-restore exec -T db pg_restore --exit-on-error --no-owner -U pivot -d pivot < ../pivot-backup.dump
PIVOT_PORT=3001 docker compose -p pivot-restore up --build --wait
curl --fail http://127.0.0.1:3001/api/health
```

Check the journal, current positions, catalog counts and paper account reconciliation before adopting the restored copy. Keep using the chosen project name and port for that copy. Stop it with `docker compose -p pivot-restore down`. Redis jobs are not restored.

## Private VPS deployment checklist

Keep the deployment single-operator. Use an isolated host, restrict inbound access to the operator's VPN or IP addresses, and keep the application on loopback. Configure Argon2id login and secure cookies before enabling traffic. Use a host Caddy service with [the example Caddyfile](ops/Caddyfile), set PIVOT_DOMAIN for that service, point DNS to the host, and allow certificate validation. Validate with `caddy validate --config ops/Caddyfile --adapter caddyfile`. Proxy the WebSocket and HTTP on the same origin. Set the upstream port to match PIVOT_PORT. Check that HTTP redirects to HTTPS, a signed-out API request returns 401 and a signed-in browser receives fresh desk updates.

Compose uses restart-unless-stopped and rotating local logs (five 10 MB files per service). Run `docker compose ps`, `docker stats --no-stream` and `docker system df` regularly. Monitor storage growth, database backups, failed jobs and queue heartbeats. Reports and health displays credential presence, not proof of provider connectivity. Use Broker settings to test FYERS. Restart both processes after secret rotation. Keep the same operator name when changing a password. Revoke old sessions and broker grants at the provider. A renamed operator receives a separate signal namespace. Never share a database between unrelated users.

PostgreSQL is authoritative. Schedule the following in the host's private crontab after substituting the actual installation and encrypted storage paths. Use the same Compose project and database as the service.

```cron
15 21 * * * cd /srv/pivotflow && BACKUP_DIR=/mnt/encrypted/pivotflow ./ops/backup.sh
```

The script excludes login rows, validates the archive directory, and renames a completed dump atomically. Monitor cron failures and replicate encrypted backups off-host. Retention is operator managed. No automatic deletion occurs. Test restoration to a fresh database using the restore steps above. Do not restore an older Redis queue alongside newer account data. Disable schedulers and provider credentials during restore validation.

Before updates, pause new entries, snapshot the database and record the running image digest and Git revision. Validate the new image, migrations, reconciliation, health and queue on a disposable stack first. Roll back by switching to the prior image and restoring the matching backup into a separate volume. Verify counts and reconciliation before redirecting traffic. Migration 0004 is additive. Downgrading it removes experiment history, so never downgrade an active user database. CI builds and tests changes. Production release remains an explicit operator action.
