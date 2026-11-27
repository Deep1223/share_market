# CandleCast production deployment

This package deploys one CandleCast application process behind Caddy. Caddy owns ports 80/443 and provisions and
renews HTTPS automatically. The application, backup worker and proxy use Docker restart policies, persistent named
volumes, bounded logs and health checks.

One application process is intentional: the SQLite databases and CandleCast's background schedulers must not be
duplicated across multiple Uvicorn workers.

## 1. Server and DNS

Use a Linux server with Docker Engine and the Docker Compose plugin. Point the chosen domain's `A` record (and
`AAAA` only when IPv6 is actually routed) to the server. Permit inbound TCP 80/443, UDP 443, and restrict SSH to
your administration addresses where practical. Do not publish port 8000; Compose exposes it only to Caddy.

Copy the project to the server, then:

```sh
cd candlecast/deploy
cp .env.example .env
chmod 600 .env
```

Edit `.env`. `CANDLECAST_DOMAIN` is only the hostname, for example `app.example.com`. It must not contain
`https://`, a port or a path. `ACME_EMAIL` receives certificate notices. This file contains no application secret.

```sh
python3 preflight.py
```

## 2. Build and initialize the owner

Validate and build before opening the site:

```sh
docker compose --env-file .env config --quiet
docker compose --env-file .env build --pull
docker compose --env-file .env run --rm app python -m app.auth setup
```

The password prompt is interactive and does not put the password in an environment variable, command argument,
image layer or shell history. Auth, TOTP, OpenAlgo and R2 credentials live in the private `candlecast_secrets`
Docker volume; the application writes the credential files with mode `0600`.

If migrating an existing installation, copy consistent database snapshots into the `candlecast_data` volume while
the stack is stopped. The current model files are included as image seeds and copied only when the models volume is
empty. Never copy live SQLite files without using SQLite backup or stopping the source application first.

## 3. Start and verify

```sh
docker compose --env-file .env up -d
docker compose --env-file .env ps
docker compose --env-file .env logs --tail=100 app caddy backup
curl --fail --silent --show-error "https://${CANDLECAST_DOMAIN}/healthz"
```

Caddy redirects HTTP to HTTPS. The application cookie is `Secure`, `HttpOnly` and `SameSite=Strict` in production;
unrecognized host headers are rejected. Caddy adds HSTS, CSP, clickjacking, MIME-sniffing, referrer and permissions
headers. Enable TOTP from Settings after the first sign-in.

## 4. Backups

The `backup` service creates a transactionally consistent SQLite backup every six hours, runs `quick_check`, verifies
row counts from the archive manifest, retains at least four archives and removes archives older than the configured
retention (14 days by default). Backups live in the persistent `candlecast_backups` volume.

```sh
docker compose --env-file .env exec backup python -m app.local_backup list
docker compose --env-file .env exec backup python -m app.local_backup verify
docker compose --env-file .env exec backup python -m app.local_backup once
```

Local backups do not survive loss of the whole server. Configure the existing Cloudflare R2 copy interactively,
then make and verify the first off-site copy:

```sh
docker compose --env-file .env exec app python -m app.cloud configure
docker compose --env-file .env exec app python -m app.cloud push
docker compose --env-file .env exec app python -m app.cloud verify
```

R2 credentials are entered without terminal echo and stored in the secrets volume, never `.env`, Git, access logs
or Docker image history.

To export local archives away from the server, mount the backup volume into a one-shot copy container or use the
host's encrypted backup agent. A backup is not complete until one verified copy is off the server.

## 5. Monitoring and automatic restart

- `app` health checks `/healthz`, including both writable SQLite databases.
- Caddy actively checks the same endpoint before proxying.
- `backup` becomes unhealthy if no verified backup succeeds within its allowed window.
- All three services use `restart: unless-stopped` and bounded Docker JSON logs.
- CandleCast's own Health Monitor continues to check model/scheduler threads and outbound API policy.

Useful operations:

```sh
docker compose --env-file .env ps
docker inspect --format '{{json .State.Health}}' candlecast-app-1
docker compose --env-file .env logs --since=30m app backup caddy
docker compose --env-file .env restart app
```

Enable Docker itself at boot (`systemctl enable --now docker` on a systemd host). Docker then restores these
`unless-stopped` containers after a reboot. For independent alerting, point an external uptime monitor at
`https://DOMAIN/healthz`; monitoring from inside the same server cannot report a full server or network outage.

## Updates

```sh
git pull --ff-only
cd deploy
docker compose --env-file .env build --pull
docker compose --env-file .env up -d --remove-orphans
docker compose --env-file .env ps
```

Do not run `docker compose down -v`: `-v` deletes the named data, model, secret, certificate and backup volumes.
