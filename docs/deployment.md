# Deployment

The repository has been run with Docker Compose on one machine. It has not been deployed to a public
server, so treat the section on public servers as a checklist and not as a tested recipe.

## One machine

```bash
python scripts/make_env.py
docker compose up --build --detach --wait
```

| Service | Port on this machine | Notes |
|---|---|---|
| `web` | 3000 | Dashboard |
| `api` | 8000 | API and `/docs` |
| `worker` | | Jobs, sweeps and retention |
| `postgres`, `redis` | | Reachable only from the other containers |
| `migrate` | | Runs once before the API starts |

All ports are bound to `127.0.0.1`. The application containers run without root and without Linux
capabilities. The Python containers have a read-only file system.

## Configuration

[.env.example](../.env.example) lists all settings. The two secrets are required, have no default,
and `make_env.py` fills them with random values. Provider keys are optional and reach only the worker.

| Setting | Consider changing it when |
|---|---|
| `TRACEPROOF_INSECURE_COOKIES` | **Set it to `false` behind HTTPS** |
| `TRACEPROOF_RATE_LIMIT_PER_MINUTE` | Many applications share one key |
| `TRACEPROOF_JOB_CONCURRENCY` | Jobs wait mostly for providers |
| `TRACEPROOF_DEFAULT_PROVIDER_CONCURRENCY` | A provider allows more, or fewer, calls at once. It counts for each workspace |
| `TRACEPROOF_MAX_PROVIDER_CONCURRENCY` | No workspace may choose more than this |
| `TRACEPROOF_ALLOW_REGISTRATION`, `TRACEPROOF_PROVIDER_WORKSPACES` | Others can reach the server |

## A public server

1. **HTTPS.** Put a reverse proxy such as Caddy or nginx in front of `web`, and of `api` if
   applications send traces from outside. Then set `TRACEPROOF_INSECURE_COOKIES=false`.
2. **Client addresses.** The proxy must *overwrite* `X-Forwarded-For`, not append to it. Next.js passes
   on what it receives, and login limits per address would otherwise be easy to avoid. If the proxy
   calls the API directly, add its address to `FORWARDED_ALLOW_IPS`.
3. **Sign-up and keys.** Close registration, or choose which workspaces may use the provider keys. See
   [security](security.md#before-others-can-reach-your-server).
4. **Metrics.** Do not route `/metrics` to the outside.
5. **Database.** Use a managed PostgreSQL, or back up the volume. Redis needs no backup.

## Backup and restore

```bash
docker compose exec -T postgres pg_dump -U traceproof -Fc traceproof > traceproof.dump
docker compose exec -T postgres pg_restore -U traceproof -d traceproof --clean --if-exists < traceproof.dump
```

Try the restore before you need it. `docker compose down` keeps the data; adding `--volumes` deletes it.

## Upgrade

```bash
git pull
docker compose up --build --detach --wait
```

Migrations run before the new API starts. Make a backup first, because going back to an older version
means restoring it.

## Scaling

- **API:** add processes or containers. They share nothing but the database and Redis.
- **Worker:** add containers. Locks and provider limits hold across all of them. Run `--beat` in only
  one; a second would send harmless repeats.
- **Database:** the first limit to expect. See [the decision](decisions/002-postgresql-for-traces.md) for
  when to move traces elsewhere.

## When something is wrong

| Symptom | Look at |
|---|---|
| Runs stay `QUEUED` | `docker compose ps worker`, then its logs. After an outage a sweep needs up to a minute |
| A run stays `RUNNING` | The worker may have been killed. The job is picked up after 10 silent minutes |
| Signed out at once | Cookies are `Secure` but the page is not HTTPS |
| 429 on sign-in | The limit per address and minute |
| Something failed | Search the logs for the `request_id` in the error message |
