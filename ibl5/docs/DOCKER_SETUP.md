---
description: Docker Compose setup for local PHP-Apache + MariaDB stack.
last_verified: 2026-12-21
---

# Docker Development Setup

The entire IBL5 dev stack runs via Docker Compose: PHP-Apache, MariaDB, Mailpit (email testing), and Adminer (DB browser).

## Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [Bun](https://bun.sh/) (for CSS builds, PHPUnit, and Playwright)

## Quick Start

```bash
# Canonical entry point — boots stack and streams a full prod sync
bin/dev-up

# Containers only (empty DB — populate manually with bin/db-sync-prod)
docker compose up -d --build

# Or from ibl5/
bun run docker:up
```

**First-time setup** — create the shared Docker network (once):

```bash
docker network create ibl5-proxy
```

The site is available at **http://main.localhost/ibl5/**.

## Services

| Service | URL | Purpose |
|---------|-----|---------|
| PHP-Apache | http://main.localhost/ibl5/ | Application |
| MariaDB | localhost:3306 | Database |
| Mailpit | http://localhost:8025 | Email testing UI |
| Adminer | http://adminer.localhost/ | Database browser |
| Traefik Dashboard | http://localhost:8081 | Reverse proxy routes |

### Adminer Login

- System: MySQL
- Server: `mariadb`
- Username: `root`
- Password: `root`
- Database: `iblhoops_ibl5`

## Port 80 Conflict

If another web server is bound to port 80, stop it before `docker compose up -d`. DB credentials live in the gitignored `ibl5/config.local.php`, copied from `ibl5/config.local.php.example`, whose defaults (`mariadb` / `root` / `root` / `iblhoops_ibl5`) match this compose stack and the Adminer login above. A `config.php` built from `ibl5/config.php.example` has no env-var fallback and exits 1 when `config.local.php` is missing. The main checkout's untracked `ibl5/config.php` may still carry the older `getenv('DB_*')` fallback lines; in that shape the `DB_HOST` value the compose file exports into the PHP container wins, and a host shell uses the file's fallback.

## Development Workflow

Tools that run on the **host** (not inside Docker):

- **CSS:** The `ibl5-tailwind` sidecar container handles Tailwind rebuilds automatically — no manual `bun run css:watch` needed
- **PHPUnit:** `cd ibl5 && vendor/bin/phpunit` — connects to Docker MariaDB on localhost:3306
- **Playwright:** `bun run test:e2e` — hits http://main.localhost/ibl5/ served by Docker PHP
- **PHPStan:** `cd ibl5 && composer run analyse`

Code edits on the host are immediately reflected in the container (bind mount: `./ibl5 -> /var/www/html/ibl5`).

## OPcache

The Docker PHP container has OPcache enabled with `validate_timestamps=1` and `revalidate_freq=0`. This means PHP checks file modification times on every request, so code edits are visible immediately — no cache clearing needed. OPcache eliminates redundant parsing/compilation, making PHP requests 2-4x faster.

To verify OPcache is loaded:

```bash
docker compose exec php php -m | grep OPcache
```

## Email Testing with Mailpit

To capture outgoing emails in Mailpit, update your local `ibl5/config/mail.config.php` (copy from `ibl5/config/mail.config.example.php` if it does not exist — the real file is gitignored):

```php
'transport' => 'smtp',
'smtp' => [
    'host' => 'mailpit',
    'port' => 1025,
    'encryption' => '',
    'username' => '',
    'password' => '',
],
```

All sent emails appear in the Mailpit UI at http://localhost:8025.

## Convenience Scripts

```bash
bun run docker:up     # Start all containers
bun run docker:down   # Stop all containers
bun run docker:logs   # Follow PHP container logs
```

## Container Logs

```bash
docker compose logs -f php      # PHP-Apache logs
docker compose logs -f mariadb  # Database logs
```

## Multi-Worktree Environments

Run multiple worktrees simultaneously, each with its own PHP-Apache container and isolated MariaDB database. Traefik routes requests by hostname (`*.localhost`).

### Quick Start

```bash
# Start a worktree environment
bin/wt-up my-feature              # → http://my-feature.localhost/ibl5/

# With test seed data
bin/wt-up my-feature --seed       # Import ci-seed.sql (schema + CI seed)

# With production data (default if no data flag) — streams live prod
bin/wt-up my-feature --prod       # Sync live prod DB via bin/db-sync-prod (requires .env REMOTE_* creds)

# Schema only, no seed data
bin/wt-up my-feature --no-data

# Use PR number as URL
bin/wt-up my-feature --pr         # → http://pr-42.localhost/ibl5/

```

### Switching the preview you look at

You can only look at one worktree preview at a time, so run one at a time:

```bash
bin/wt-preview my-feature          # stop the other previews, bring this one up
bin/wt-preview my-feature --fresh  # rebuild it with bin/wt-up (fresh DB)
bin/wt-preview my-feature --seed   # any bin/wt-up flag also means a rebuild
bin/wt-preview 3890                # a PR number means the worktree on that PR's branch
```

`bin/wt-preview` stops every other running worktree stack with
`bin/wt-down --stop`, which keeps its data. It never touches the main stack. It
leaves a stack up when an agent may be using it: `bin/wt-stack` started it, an
automouse queue entry names the worktree, or a `com.ibl5.` launchd label ends in
`-<name>` or `.<name>`. A `com.ibl5.postplan-now-<name>-<number>` label also
counts. A short worktree name can match an unrelated label, which only keeps a
stack up. Then it restarts the
target's stopped containers with the same DB. If the target has no containers,
it runs `bin/wt-up`.

> **Vendor updates:** If `composer.lock` changes, run `cd ibl5 && composer install` on the host.
> Docker picks up updated packages automatically via bind mount.

### How the prod sync connects

`bin/db-sync-prod` reaches prod MySQL through an SSH tunnel to `REMOTE_HOST`. SSH
encrypts the dump, and the tunnel works when port 3306 is firewalled. So
`ssh <REMOTE_HOST> true` must work without a password prompt. Set
`REMOTE_SSH_HOST` in `.env` to tunnel through a different SSH host, or to `none`
to connect to `REMOTE_HOST:REMOTE_PORT` directly.

### Without prod credentials

Without `REMOTE_*` credentials in the repo-root `.env`, the live-sync path
(`bin/dev-up`, `bin/wt-up --prod`) fails fast. The credential-free alternatives:

- `bin/wt-up <name> --seed` — imports the deterministic CI fixture
  (`ibl5/tests/e2e/fixtures/ci-seed.sql`).
- `bin/wt-up <name> --no-data` — schema only, no rows.
- `docker compose up -d` — empty DB; populate manually with `bin/db-sync-prod`
  once credentials are available.

### Managing Environments

```bash
# List all running worktree environments
bin/wt-list

# Stop a worktree environment
bin/wt-down my-feature

# Stop and remove database volume
bin/wt-down my-feature --volumes

# Tear down all worktree environments
bin/wt-down --all --volumes
```

### How It Works

- **Traefik** (port 80) routes by `Host` header — `main.localhost` goes to the main repo, `<slug>.localhost` goes to each worktree
- A single static compose file (`docker/worktree-compose.yml`) is reused for all worktrees — Docker Compose interpolates `${SLUG}`, `${WORKTREE_PATH}`, and `${REPO_ROOT}` from exported environment variables (no per-worktree compose files are generated)
- Each worktree gets its own MariaDB container with an isolated database
- `*.localhost` resolves to `127.0.0.1` natively in Chrome and Firefox (RFC 6761)
- **Safari** requires manual `/etc/hosts` entries (the script prints a reminder)

### Adminer Access

Connect to any worktree's database via Adminer at http://adminer.localhost/ (routes through Traefik):
- Server: `ibl5-db-<slug>` (e.g., `ibl5-db-my-feature`)
- Username: `root`
- Password: `root`

### CLI Database Access

```bash
docker exec -it ibl5-db-<slug> mariadb -u root -proot iblhoops_ibl5
```

### Convenience Scripts

```bash
bun run wt:up -- my-feature       # Start worktree environment
bun run wt:down -- my-feature     # Stop worktree environment
bun run wt:list                   # List all environments
```

### Resource Usage

Each worktree MariaDB uses ~100-200MB of memory. Tear down environments when not in use:

```bash
bin/wt-down --all --volumes
```
