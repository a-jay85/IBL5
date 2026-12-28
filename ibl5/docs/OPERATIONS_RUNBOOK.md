---
description: Production operations runbook covering deploy, rollback, DB restore, sim-file recovery, logs, secrets, sim recap hosting, the sim recap Discord publisher, the college lookup queue, data retention and account deletion, the admin-only faprep.php report and fa-demands.php generator, and running the app without the Claude Code harness.
last_verified: 2026-12-28
---

# IBL5 Operations Runbook

**Purpose:** How to operate the production application without the Claude Code harness. Deploy, roll back, restore data, read logs, interpret alerts, rotate secrets.

**When to reference:** Emergency response, maintainer unavailability, onboarding a second operator.

---

## 1. Deploy

### Normal deploy (via GitHub Actions)

Push a commit to the `production` branch:

```bash
git push origin <your-branch>:production
```

`.github/workflows/main.yml` fires automatically:

1. **Pre-flight** (`.github/workflows/deploy-rehearsal.yml`) — runs `composer install --no-dev`, pending migrations, and `ibl5/bin/validate-schema` in a dry-run environment. Blocks the deploy on failure.
2. **Build and Deploy** — if pre-flight passes:
   - `git reset --hard origin/production` on the server
   - `composer install --no-dev --optimize-autoloader`
   - `php ibl5/bin/migrate`
   - `php ibl5/bin/validate-schema`
   - SCP compiled CSS (`ibl5/themes/IBL/style/style.css`)
   - OPcache flush
3. **Post-deploy smoke** (`.github/workflows/smoke-prod.yml`) — curls `https://www.iblhoops.net` from the production box's own IP to avoid WAF bans. On real failure, auto-reverts the `production` branch and DMs Discord.
   A check also counts as a real failure when it takes longer than `SMOKE_MAX_SECONDS` (default 8 seconds, after one retry) or hits curl's 30-second timeout, so a slow deploy reverts too.

> **Note — IBLbot slash-command OOM (resolved, #905):** registering IBLbot slash commands during deploy previously ran `tsx src/...`, which transpiles TypeScript through esbuild at runtime. On this memory-tight server the esbuild service was `SIGKILL`ed (`TransformError: The service was stopped`), failing the deploy. Fixed by running the compiled output (`npm run deploy-commands:prod` → `node dist/deploy-commands.js`, no runtime esbuild). The OOM path is gone — not a recurring failure. See the inline comment at `.github/workflows/main.yml` (IBLbot deploy step).

### Manual deploy (if GitHub Actions is unavailable)

SSH to the production box, then:

```bash
cd www
git fetch origin
git reset --hard origin/production

cd ibl5
composer install --no-dev --no-interaction --optimize-autoloader
php bin/migrate
php bin/validate-schema

# Build CSS (requires Node 22)
npm install
npx @tailwindcss/cli -i design/input.css -o themes/IBL/style/style.css --minify

# Flush OPcache — requires an authenticated request or a PHP CLI helper
# if the server exposes an opcache reset endpoint; alternatively restart PHP-FPM:
# sudo systemctl reload php-fpm   (or equivalent for the host)
```

After a manual deploy, trigger `bin/smoke-prod` manually or curl the health endpoint (see §5) to confirm the app is up.

---

## IBL6 Decommission — COMPLETED 2026-07-27

The retired IBL6 SvelteKit app (`ibl6.iblhoops.net`) is torn down. This section is kept as the
record of what changed on the box, plus the host facts the teardown established — the previous
version of this procedure named the wrong docroot, the wrong watchdog, and the wrong resurrection
mechanism.

### Final state

| Thing | State |
|-------|-------|
| pm2 `ibl6` | deleted; `pm2 save` written, so `~/.pm2/dump.pm2` now lists `iblbot` only |
| `localhost:3001` | nothing listening |
| `/home/iblhoops/public_html/IBL6/` | deleted (90M of build output; was untracked by the deploy checkout) |
| `~/ibl6.pid` | deleted |
| `/home/iblhoops/ibl6.iblhoops.net/.htaccess` | served 301s only until 2026-12-28 (below) |
| crontab | two stale `IBL6 self-healing` comment lines removed; all three real jobs untouched |
| Backups | `~/decom-backup-20260727/` — crontab, original `.htaccess`, IBL6 `.env`, `pm2 describe`, pre-teardown `dump.pm2` |

The redirect-only vhost that stayed behind after this teardown was removed on 2026-12-28 (next
section).

### Subdomain removed 2026-12-28

`ibl6.iblhoops.net` no longer exists, so old box score links to it no longer open. ADR-0095's
2026-12-28 addendum records why. Removed from the host:

- the cPanel subdomain and its DNS records (`ibl6` CNAME, `_acme-challenge.www.ibl6` TXT)
- the docroot `/home/iblhoops/ibl6.iblhoops.net/`
- four certificates and their four keys
- the `IBL6_BASE_URL` lines in the prod `ibl5/config.php`
- `~/.pm2/logs/ibl6-*.log`

`~/decom-backup-20261228/` holds the old `.htaccess`, the DNS zone, the vhost data and the two
config lines.

The commands, for the next subdomain. `cpapi2` does not run on this host, so use `uapi`:

```bash
uapi SubDomain delsubdomain domain=<sub>.iblhoops.net    # also drops its main DNS record
uapi DNS parse_zone zone=iblhoops.net                    # look for leftover records
uapi DNS mass_edit_zone zone=iblhoops.net serial=<SOA serial> remove=<line_index>
uapi SSL delete_cert id=<id>
uapi SSL delete_key id=<id>
```

`delsubdomain` leaves the docroot, the certificates and the keys in place. Remove those by hand.

### Host facts this established — read before any future subdomain teardown

These are the four things the old procedure got wrong. They generalize to every subdomain on this
cPanel host, so check them rather than assuming.

All four trace to one habit: the procedure was written by reasoning from repo artifacts — the CI
workflow's `cd www/IBL6`, a healthcheck script that existed in-repo — and both authoring PRs (#1639,
#1655) shipped with "No manual testing needed." Nothing about a production box's layout is
derivable from the repo. **Write host procedures from the host.**

1. **Resolve a subdomain's docroot from `rewriteinfo` — the naming convention varies per
   subdomain.** It is never the app's source directory, but it is also not one fixed pattern:
   `ibl6.iblhoops.net` → `~/ibl6.iblhoops.net/`, while `pre.iblhoops.net` → `~/www-pre/`. The IBL6
   proxy `.htaccess` lived in `/home/iblhoops/ibl6.iblhoops.net/`; `~/www/IBL6/` was only the Node
   build tree, with no `.htaccess` in it at all. Read the map, never guess it:
   ```bash
   cat /home/iblhoops/.cpanel/caches/rewriteinfo     # maps each subdomain -> its docroot
   ```
   Confirm the file you found is the one actually being served before editing it — pick a path its
   rules treat differently (here, `/.well-known/`) and check that the response diverges from `/`.

2. **The box runs LiteSpeed, not Apache.** LiteSpeed tolerates unknown `.htaccess` directives that
   Apache would answer with a 500. The old `.htaccess` carried a stray `EOF` line — a leaked
   heredoc terminator — and still served 200s, so "the site is up" is *not* evidence that an
   `.htaccess` is well-formed here. Check `curl -sI` for `server: LiteSpeed` before reasoning about
   directive errors.

3. **No IBL6 watchdog runs on the box.** The only pm2 cron job is
   `*/2 * * * * /home/iblhoops/public_html/bin/iblbot-healthcheck`, which probes port **50000** and
   restarts **IBLbot**. Stale `# IBL6 self-healing: probe port 3001` comments sat directly above it
   and read as if they described it. A repo script `ibl6-healthcheck` did exist —
   added in PR #1524, deleted in PR #1639 — which is why the old procedure expected a matching cron
   entry; no such entry was on the box. **A script in the repo is not a job on the box, and the
   comment above a cron line is not its documentation — read the script the line actually invokes.**
   Deleting that job would have silently removed the IBLbot watchdog.

4. **pm2 resurrection comes from `~/.pm2/dump.pm2`.** `pm2 delete <app>` alone is undone by the
   next `pm2 resurrect`; the `pm2 save` is what makes it stick. Note that cron *does* write that
   dump indirectly — `bin/iblbot-healthcheck` runs `pm2 save` every 2 minutes, so it can persist
   whatever pm2 holds at that moment. Before deleting an app, check that the healthcheck's
   `ecosystem.config.cjs` does not also declare it (for IBL6 it did not; that file names `iblbot`
   only). Confirm the dump before and after — a `grep` for `"name"` is not a reliable check
   against this file:
   ```bash
   python3 -c "import json;print([a['name'] for a in json.load(open('/home/iblhoops/.pm2/dump.pm2'))])"
   ```

### Whitelist cleanup — DONE 2026-07-28

The `curl` checks below ran while the subdomain was live. They stopped working on 2026-12-28.

The `ibl6` arm was removed from the canonical-domain redirect in `ibl5/.htaccess`
(`RewriteCond %{HTTP_HOST} !^((www|ibl6)\.)?iblhoops\.net$` → `!^(www\.)?iblhoops\.net$`).

**Proof it was safe — the boxscore fingerprint.** `ibl6.iblhoops.net` is served by its *own*
vhost, not by these rules. The load-bearing evidence is a `Location` that only
`/home/iblhoops/ibl6.iblhoops.net/.htaccess` can emit:

```bash
curl -sI 'https://ibl6.iblhoops.net/2008-03-10-game-7/boxscore'
# location: https://iblhoops.net/ibl5/modules.php?name=GameBoxscore&date=2008-03-10&game=7
```

No ruleset in the main docroot can synthesise that Location. The separate docroot is confirmed by
the cPanel rewrite map (`ibl6.iblhoops.net` → `/home/iblhoops/ibl6.iblhoops.net`, outside the main
tree):

```bash
ssh iblhoops.net 'cat /home/iblhoops/.cpanel/caches/rewriteinfo'
```

Corroborators: `curl -sI https://ibl6.iblhoops.net/` → `location: https://iblhoops.net/` (the ibl6
vhost, not the main docroot's `.../ibl5/index.php`); `/.well-known/` returns 200 (ACME exemption
intact). The `pre.iblhoops.net` control passed but is **corroborating only** — `pre /` returned 200
with no `Location`, and `/home/iblhoops/www-pre/ibl5/.htaccess` exists (577 B), so pre carries its
own copy of this guard; the boxscore fingerprint carries the verdict. No live cron/pm2/config caller
targets `ibl6.iblhoops.net` (`dump.pm2` names `['iblbot']` only).

**Bounded worst case — removal can only make the guard stricter.** LiteSpeed routes legitimate
`ibl6.iblhoops.net` traffic at the vhost level (SNI/IP, before any `.htaccess` is read), so it never
evaluates this rule. The sole residual case is a request reaching the *main* vhost under `/ibl5/`
with a spoofed/mismatched `Host: ibl6.iblhoops.net` — which is now 301'd to the canonical host,
exactly what the anti-mirroring rule exists to do. No legitimate user flow depends on the removed
arm.

**Deploy path (why the repo edit is the whole change):** `.github/workflows/main.yml` deploys by
`cd www && git reset --hard origin/production`. `ibl5/.htaccess` is a tracked repo file with no
special handling — no `rsync`, `scp`, template render, or post-deploy `sed` — so the deployed file
is byte-identical to the committed file.

---

## 2. Rollback

### Automatic rollback

The smoke test at `.github/workflows/smoke-prod.yml` auto-reverts on a real failure:

1. `git revert HEAD` on the `production` branch.
2. Push — triggers a fresh deploy of the reverted commit.
3. DM to `OWNER_DISCORD_ID` with the commit SHA and revert status.

The auto-revert is skipped when HEAD is already a revert (loop guard) or when the deploy changed only docs/markdown (cannot affect runtime).

### Manual rollback

```bash
# On your local machine
git log --oneline origin/production   # find the safe SHA
git revert HEAD                       # or: git revert <bad-sha>
git push origin HEAD:production       # triggers a fresh deploy
```

If migrations ran, a data rollback is required before reverting code — see §3.

---

## 3. Database Restore

### Backup location

Daily dumps live on the production box at:

```
~/backups/db/ibl5-<YYYY-MM-DD>.sql.gz
```

14 daily dumps are retained. The CI job at `.github/workflows/db-backup.yml` produces and verifies each dump at 07:30 UTC. "Verified" means the dump was restored into an ephemeral MariaDB container and sanity-checked (≥ 28 teams, > 0 players).

### Restore procedure

```bash
# On the production box, as the deploy user
DB="iblhoops_ibl5"
DUMP="$HOME/backups/db/ibl5-<YYYY-MM-DD>.sql.gz"

mysql -e "DROP DATABASE IF EXISTS \`$DB\`; CREATE DATABASE \`$DB\`;"

{
  echo "SET FOREIGN_KEY_CHECKS=0;"
  gunzip -c "$DUMP" | perl -pe 's/ DEFINER=\S+ / /g'
  echo "SET FOREIGN_KEY_CHECKS=1;"
} | mysql --force "$DB"
```

`--force` is required to continue past `ERROR 1906` (generated-column value warnings) without aborting the import. Disabling FK checks is required: the single-pass dump is alphabetically ordered, so FK parents may appear after children. The `perl` strip removes `DEFINER` clauses that reference production users not present in a fresh database. This mirrors `bin/lib/db-helpers.sh`'s `db_import_sql` function.

### Sanity checks after restore

```bash
mysql "$DB" -e "SELECT COUNT(*) AS teams  FROM ibl_team_info;"   # expect >= 28
mysql "$DB" -e "SELECT COUNT(*) AS players FROM ibl_plr;"        # expect > 0
mysql "$DB" -e "SELECT migration FROM migrations ORDER BY id DESC LIMIT 1;"
```

**Same-host limitation:** The production box is the only host with SSH access to itself, so offsite restoration requires copying the `.sql.gz` file to another machine first.

### Phase Snapshots

A phase snapshot is a DB snapshot captured automatically at each season phase entry (e.g., start of Draft, Free Agency, Regular Season). It lets you reproduce the exact database state that existed when the league entered that phase, without a full prod sync.

**Capture:** Captured automatically by `.github/workflows/db-backup.yml` on each daily run when `bin/phase-snapshot-capture` detects a phase transition.

**Storage on prod:** `~/backups/db/phase-snapshots/`

**Naming:** `<season>-<phase-slug>.sql.gz` plus a `.json` sidecar (e.g., `2026-regular-season.sql.gz` and `2026-regular-season.json`).

**Retention:** Newest 2 seasons per phase (controlled by `RETAIN_SEASONS=2` in `bin/phase-snapshot-capture`).

**Force a dry-run:** Trigger `.github/workflows/db-backup.yml` via `workflow_dispatch` with `dry_run: true` to see what would be captured without writing any files.

**Force a re-capture:** Two gates in `bin/phase-snapshot-capture` stop a repeat capture, and BOTH must be opened or the next run still skips. Deleting only the `.sql.gz` is not enough — `.last-phase` still says the phase was captured. On the prod box:

```bash
rm -f ~/backups/db/phase-snapshots/2026-regular-season.sql.gz \
      ~/backups/db/phase-snapshots/2026-regular-season.json
rm -f ~/backups/db/phase-snapshots/.last-phase
```

Then trigger `.github/workflows/db-backup.yml` via `workflow_dispatch` (leave `dry_run` unchecked). Removing `.last-phase` alone is safe: the capture rewrites it, and the per-file gate still prevents overwriting snapshots that already exist.

**Loading a snapshot locally:** `bin/phase-snapshot-pull` copies snapshots to the gitignored ibl5/backups/phase-snapshots/ directory, then:

```bash
bin/wt-up <worktree-name> --snapshot ibl5/backups/phase-snapshots/2026-regular-season.sql.gz
```

Snapshot mode never contacts production — it needs no prod credentials and no local `mariadb` client. It preserves the same local-only tables a `--prod` sync does (`ibl_api_keys` and the bug-pipeline tables), so re-loading a snapshot into an existing container will not destroy the local bug-bot's API key. Preservation is preserve-**if-exists**: on a brand-new container those tables do not exist yet, so they are created from the snapshot and the local bug-bot still needs its key minted.

The nightly local restore runs the same snapshot mode. The launchd job `com.ibl5.db-sync-nightly` (installed by `bin/db-sync-cron-setup`, 03:20 daily) runs `ibl5/bin/db-sync-now --from-backup`, which downloads the newest prod backup and loads it with `bin/db-sync-prod --snapshot`. The local-only tables survive the nightly restore the same way. Before this change that job imported the backup directly and dropped them every night, which deleted the bug-bot's API key. If the key row is gone, `bin/bug-pipeline-check` reports `VERDICT: degraded` with the `botkey:missing` signal. The daily launchd health check (`bin/launchd-health-check`, 08:45 and at login) runs the checker and DMs `bug-pipeline:botkey:missing` once per day until the key is back. Re-mint the key to clear it.

**Sampling blind spot:** The snapshot inherits `bin/rehearsal-prod-dump`'s sampling: rows with `season_year < MAX(season_year)-1` are excluded from `ibl_box_scores`, `ibl_box_scores_teams`, `ibl_plr_snapshots`, and `ibl_plb_snapshots`. A phase snapshot is accurate for the current and previous season; older-season comparisons may miss data in those four tables.

---

## 4. Sim-File Recovery

Sim files (JSB engine output, `.zip` archives) are stored on the production box at:

```
~/backups/{season-label}/*.zip
```

The iblhoops.net server replicates these files independently from the DB backup workflow.

`ibl5/classes/Updater/Steps/ExtractFromBackupStep.php` reads from `backups/{season-label}/` during season-data imports. If a sim-file archive is missing or corrupt:

1. Check the production box's `~/backups/{season-label}/` directory.
2. Check iblhoops.net for a replicated copy.
3. If neither has the file, it must be regenerated by re-running the JSB engine for that season.

---

## 5. Logs and Alerts

### Log files

Logs are JSON-formatted `RotatingFileHandler` files in `ibl5/logs/`:

| File pattern | Content | Default retention |
|---|---|---|
| `ibl5/logs/ibl5-*.log` | All channels (debug+) | 30 days |
| `ibl5/logs/ibl5-audit-*.log` | Audit channel | 365 days |
| `ibl5/logs/ibl5-admin-*.log` | Admin channel | 365 days |

Log config: `ibl5/config/logging.config.php` (untracked; template at `ibl5/config/logging.config.example.php`).

Each log entry is a JSON object. Fields include `level_name`, `message`, `context`, `extra.url`, `extra.uid` (7-char request ID), and `extra.user` (if authenticated). PII is redacted by `PiiRedactionProcessor` before writing.

### Discord error alerts

When `discord_webhook_url` is set in `ibl5/config/logging.config.php`, any log entry at `discord_alert_level` (default: `error`) or above is sent to that Discord channel via `Logging\DiscordWebhookHandler`.

Point these alerts at the #errors channel. On the production server, set `discord_webhook_url` in `ibl5/config/logging.config.php` to the #errors webhook URL, the same URL as the `DISCORD_ERRORS_WEBHOOK_URL` repo secret. Leave the rest of the file alone. Host failure notices from `bin/discord-dm --error` read `~/.iblbot-errors-webhook-url` and fall back to `~/.iblbot-dev-webhook-url` (ADR-0254).

**A Discord error alert means:** an uncaught exception or explicit `$logger->error(...)` call reached the `error` level. First-response steps:

1. Open the most recent `ibl5/logs/ibl5-*.log` on the production box.
2. Search for the `uid` from the alert (7-char request ID in the Discord message).
3. Check `context.exception` or `context.trace` for the stack trace.
4. If it's database-related, check the `/health` endpoint (below) and recent slow-query entries in the log.

### Health endpoint

```
GET https://www.iblhoops.net/ibl5/api/v1/health
```

No authentication required. Response:

```json
{ "status": "ok", "db": true, "checkedAt": "2026-06-08T12:00:00Z" }
```

HTTP 200 = DB reachable. HTTP 503 = DB unreachable (`"status": "degraded"`).

### Weekly log review

`.github/workflows/log-review.yml` runs every Sunday at 16:03 UTC (the weekly usage reset). It SSHes to the production box, fetches a digest via `bin/log-fetch-prod`, and posts the summary to the #reviews Discord channel. This covers total entry counts, severity breakdown, slow query count, and the top 3 deduplicated messages.

---

## 6. Running Without the Harness

These are the minimum commands to run the app and its tests using plain Docker, Composer, and npm — no `bin/` convenience scripts required.

### Start the app

```bash
docker compose up -d          # from repo root — starts PHP + MariaDB
```

The app is served at `http://main.localhost/ibl5/` once Docker is up (requires Traefik; see `ibl5/docs/DEVELOPMENT_ENVIRONMENT.md` for Traefik setup). Never navigate to the bare root — the app lives under `/ibl5/`.

### Run PHP tests

```bash
cd ibl5
composer install              # install dependencies including test tooling
vendor/bin/phpunit            # run all tests (integration tests require Docker up)
```

For PHPStan analysis:

```bash
# From ibl5/
composer run analyse          # production code
composer run analyse:tests    # test code
```

Never call `vendor/bin/phpstan` directly — the composer scripts add required memory limits and autoload bootstrap.

### Build CSS

```bash
cd ibl5
npm install
npx @tailwindcss/cli -i design/input.css -o themes/IBL/style/style.css
```

For watch mode: `npx @tailwindcss/cli -i design/input.css -o themes/IBL/style/style.css --watch`

### Run database migrations manually

```bash
# From repo root
php ibl5/bin/migrate
php ibl5/bin/validate-schema   # config in ibl5/config/schema-assertions.php
```

---

## 7. Secrets

### Where secrets live

| Secret | Location | Notes |
|---|---|---|
| DB credentials, app key | `ibl5/config.php` | Untracked. DB credential vars in gitignored `ibl5/config.local.php`. Template: `ibl5/config.local.php.example` |
| Logging (Discord webhook) | `ibl5/config/logging.config.php` | Untracked. Template: `ibl5/config/logging.config.example.php` |
| Discord bot config | `ibl5/config/discord.config.php` | Untracked. Template: `ibl5/config/discord.config.example.php` |
| Mail (SMTP) | `ibl5/config/mail.config.php` | Untracked. Template: `ibl5/config/mail.config.example.php` |
| Deploy SSH key | `PRIVATE_KEY` in the `production-deploy` GitHub environment | Private key; public key installed on prod box's `authorized_keys`. Only jobs on `master` and `production` can read it (ADR-0359). Until step 10 of the deploy-key section below, a repository-wide copy also sits in the Actions and Dependabot stores. |
| Rehearsal SSH key | GitHub Actions secret `REHEARSAL_SSH_KEY`, and the Dependabot secret of the same name | Its `authorized_keys` line forces `bin/rehearsal-ssh-gate`. Duplicated because `deploy-rehearsal.yml` runs on `pull_request`, and a Dependabot PR's run reads the Dependabot store. |
| Production host, port, user | GitHub Actions secrets `HOST`, `PORT`, `USERNAME`, and the Dependabot secrets of the same names | Duplicated for the same reason as `REHEARSAL_SSH_KEY`. |
| Sim recap Claude token | GitHub Actions secret `CLAUDE_CODE_OAUTH_TOKEN` | From `claude setup-token`. Actions store only. |
| Sim recap SSH key | GitHub Actions secret `SIM_RECAP_SSH_KEY` | Private half of the restricted `sim-recap-actions` ed25519 key (§ 8). The public half is installed on prod through `bin/sim-recap-ssh-gate --print-key-line`. |
| Sim recap prod paths and DB | GitHub Actions secrets `SIM_RECAP_REMOTE_ROOT`, `SIM_RECAP_DB_USER`, `SIM_RECAP_DB_NAME`, `SIM_RECAP_DB_PASSWORD` | `SIM_RECAP_DB_PASSWORD` is the SELECT-only agent credential from ADR-0093. |
| Sim recap ops alerts | GitHub Actions secrets `SIM_RECAP_OPS_WEBHOOK_URL`, `SIM_RECAP_OPS_ALERT_THREAD_ID` | Optional. The webhook alone turns ops alerts on and posts them to its own channel. Add the thread ID to post into a thread instead. Without the webhook the tick sends no ops alerts. |
| Sim recap dispatch PAT | `ibl5/config/github-dispatch.config.php` on the production box | Untracked. Template: `ibl5/config/github-dispatch.config.example.php`. Fine-grained PAT for `a-jay85/IBL5` with Contents read and write. Actions read and write is optional and enables the run link and the stored run id. An empty token disables dispatch and the 10-minute schedule still drains the queue. |
| Discord notification target | GitHub Actions secret `OWNER_DISCORD_ID` | Snowflake ID for DM delivery |
| CI PAT (auto-revert push) | GitHub Actions secret `CI_PAT`, and the Dependabot secret of the same name | Scoped to push `production` branch. Duplicated because `dependabot-auto-merge.yml` fires on Dependabot's `pull_request`, and that run resolves `secrets.CI_PAT` from the Dependabot store. |
| E2E test login (admin) | GitHub Actions secrets `IBL_TEST_USER`, `IBL_TEST_PASS`, and the Dependabot secrets of the same names | Credentials Playwright's `auth.setup.ts` logs in with. Duplicated because `e2e-tests.yml` runs on `pull_request`, and a Dependabot PR's run reads the Dependabot store. Both fall back to non-secret literals when unset (`ci-e2e-user` / `ci-e2e-pass-not-secret` in `e2e-tests.yml`), and the same fallback seeds the test user in `setup-docker-e2e/action.yml`, so a missing secret is **silent**: the E2E job passes on the non-secret credentials rather than failing. Verify presence with `gh secret list`. |
| E2E test login (regular/non-admin) | GitHub Actions secrets `IBL_TEST_USER_REGULAR`, `IBL_TEST_PASS_REGULAR`, and the Dependabot secrets of the same names | Credentials for `auth-regular.setup.ts`; enable role-gating tests (authenticated non-admin code paths). Duplicated for the same reason as the admin pair. Fall back to `ci-e2e-regular` / `e2e-regular-pass`; a missing secret is **silent**. Seeding and login both resolve the same `||` expression, so the job passes on the fallback credentials. Verify with `gh secret list`. |

None of the sim recap secrets is needed in the Dependabot store, because `sim-recap.yml` never runs on a Dependabot PR.

### Rotation procedure

1. **DB password.** Update on the MariaDB host, then update `ibl5/config.php` on the production box. No redeploy needed; `config.php` is read at runtime.
2. **Deploy SSH key.** Generate a new key pair (`ssh-keygen -t ed25519`), add the public key to `authorized_keys` on the production box, run `gh secret set PRIVATE_KEY --env production-deploy < <private-key-file>`, then remove the old public key. To rotate the rehearsal key, follow steps 2 to 4 of the deploy-key section below, then remove the old `authorized_keys` line. A new rehearsal key also makes the next cached-dump restore a cache miss.
3. **Discord webhook.** Regenerate in Discord server settings, update `ibl5/config/logging.config.php` on the production box.
4. **CI PAT.** Generate a new token in GitHub (scoped to `contents: write` for this repo), update the `CI_PAT` secret in **both** the GitHub Actions and Dependabot stores, then revoke the old token. Skipping the Dependabot copy leaves every Dependabot PR arming auto-merge with a revoked token, and the run still reports success.
5. **Sim recap SSH key.** Generate a new ed25519 key pair. Run `bin/sim-recap-ssh-gate --print-key-line <new-public-key-file>` on the production box and append the printed line to `authorized_keys`. Update the `SIM_RECAP_SSH_KEY` Actions secret, then remove the old line. See section 8 for the install check.
6. **Sim recap dispatch PAT.** Create a new fine-grained token for `a-jay85/IBL5` with Contents read and write, plus Actions read and write if you want the run link and the stored run id (optional). Put it in `ibl5/config/github-dispatch.config.php` on the production box, then revoke the old token. Until it is replaced, dispatch fails quietly and the 10-minute schedule drains the queue.

All config files are `.gitignore`d — never commit them. See the `.example` templates for the expected structure.

---

## Production deploy key environment (ADR-0359)

This setup moves the full deploy key behind the `production-deploy` GitHub environment and gives the deploy rehearsal its own restricted key. Run the steps in order. In the commands, `<user>`, `<host>` and `<port>` are the prod SSH login, and `<root>` is the repo root on prod.

### Read back the live settings

Several steps use this readback. It reads secret names only. Run it from the repo root with your own `gh` login, because the Actions token cannot list secret names.

```bash
d=$(mktemp -d); R=repos/a-jay85/IBL5; E=production-deploy
gh api "$R/environments/$E" > "$d/env.json"
gh api "$R/environments/$E/deployment-branch-policies" > "$d/pol.json"
gh api "$R/environments/$E/secrets?per_page=100" > "$d/es.json"
gh api "$R/actions/secrets?per_page=100" > "$d/rs.json"
gh api "$R/dependabot/secrets?per_page=100" > "$d/ds.json"
bin/check-composite-contracts --environment-readback="$d/env.json" \
  --policies="$d/pol.json" --environment="$E" --env-secrets="$d/es.json" \
  --repo-secrets="$d/rs.json" --dependabot-secrets="$d/ds.json"
```

### Steps

1. Merge the change, then promote `master` to `production`. Check that the gate script reached prod:

   ```bash
   ssh -p <port> <user>@<host> "test -x <root>/bin/rehearsal-ssh-gate && echo GATE_PRESENT"
   ```

   Expected: `GATE_PRESENT`. If it prints nothing, run `chmod +x <root>/bin/rehearsal-ssh-gate` on prod and check again. The gate must exist before its key line does.

2. Make the rehearsal key:

   ```bash
   ssh-keygen -t ed25519 -N '' -C deploy-rehearsal -f ~/.ssh/ibl5_rehearsal
   ssh-keygen -lf ~/.ssh/ibl5_rehearsal.pub
   ```

   Expected: the second command ends with `(ED25519)`.

3. Install the key with its forced command, then test the restriction:

   ```bash
   scp -P <port> ~/.ssh/ibl5_rehearsal.pub <user>@<host>:ibl5_rehearsal.pub
   ssh -p <port> <user>@<host> \
     "<root>/bin/rehearsal-ssh-gate --print-key-line ibl5_rehearsal.pub >> ~/.ssh/authorized_keys && rm ibl5_rehearsal.pub"
   K=(ssh -F /dev/null -o IdentitiesOnly=yes -o IdentityAgent=none \
     -i "$HOME/.ssh/ibl5_rehearsal" -p <port>)
   "${K[@]}" <user>@<host> id
   "${K[@]}" -tt <user>@<host> id
   "${K[@]}" -W 127.0.0.1:3306 <user>@<host> < /dev/null
   "${K[@]}" <user>@<host> "REMOTE_DATABASE='iblhoops_ibl5' bash -s" < /dev/null | wc -c
   ```

   Expected, in order:

   - `id` exits 2 with `rehearsal-ssh-gate: denied: id`.
   - `-tt id` also prints `PTY allocation request failed`.
   - `-W` fails with `administratively prohibited`.
   - The last command prints a number above 1000000.

   **Stop rule.** If `id` prints a uid, the host ignores forced commands. Remove the new line from `authorized_keys`, keep the `PRIVATE_KEY` fallback, and stop here.

4. Store the rehearsal key in both secret stores:

   ```bash
   gh secret set REHEARSAL_SSH_KEY < ~/.ssh/ibl5_rehearsal
   gh secret set REHEARSAL_SSH_KEY --app dependabot < ~/.ssh/ibl5_rehearsal
   gh secret list --json name --jq 'map(.name) | index("REHEARSAL_SSH_KEY") != null'
   gh secret list --app dependabot --json name --jq 'map(.name) | index("REHEARSAL_SSH_KEY") != null'
   ```

   Expected: both list commands print `true`.

5. Run the rehearsal once:

   ```bash
   gh workflow run deploy-rehearsal.yml --ref master
   gh run list --workflow deploy-rehearsal.yml --limit 1 --json conclusion
   ```

   Expected: `success` once the run finishes.

6. Limit the environment to the two deploy branches:

   ```bash
   gh api -X PUT repos/a-jay85/IBL5/environments/production-deploy \
     -F 'deployment_branch_policy[protected_branches]=false' \
     -F 'deployment_branch_policy[custom_branch_policies]=true'
   gh api -X POST repos/a-jay85/IBL5/environments/production-deploy/deployment-branch-policies \
     -f name=master -f type=branch
   gh api -X POST repos/a-jay85/IBL5/environments/production-deploy/deployment-branch-policies \
     -f name=production -f type=branch
   ```

   Expected: the readback exits 1, and its only `FAIL` line names the missing environment secret `PRIVATE_KEY`.

7. Make a new full deploy key and store it in the environment:

   ```bash
   ssh-keygen -t ed25519 -N '' -C ibl5-deploy -f ~/.ssh/ibl5_deploy
   ssh-copy-id -i ~/.ssh/ibl5_deploy.pub -p <port> <user>@<host>
   ssh -F /dev/null -o IdentitiesOnly=yes -o IdentityAgent=none \
     -i ~/.ssh/ibl5_deploy -p <port> <user>@<host> true
   gh secret set PRIVATE_KEY --env production-deploy < ~/.ssh/ibl5_deploy
   ```

   Expected: the `ssh ... true` check exits 0. The readback then prints `ENV OK`, two `WARN` lines about the repository-wide `PRIVATE_KEY`, and 3 `WARN (K1)` lines.

8. Run each workflow that uses the full key, and let the next production deploy run `main.yml`:

   ```bash
   gh workflow run db-backup.yml --ref master
   gh workflow run log-review.yml --ref master
   gh workflow run smoke-prod.yml --ref master
   gh run list --workflow db-backup.yml --limit 1 --json conclusion
   gh run list --workflow log-review.yml --limit 1 --json conclusion
   gh run list --workflow smoke-prod.yml --limit 1 --json conclusion
   ```

   Expected: `success` for each. Then check that another branch is refused:

   ```bash
   git push origin origin/master:refs/heads/env-probe
   gh workflow run log-review.yml --ref env-probe
   ```

   Expected: GitHub rejects the job because `env-probe` is not allowed to deploy to `production-deploy`. Delete the branch with `git push origin --delete env-probe`.

9. Remove the old deploy key from prod. Keep one SSH session open the whole time. On prod, run `ssh-keygen -lf ~/.ssh/authorized_keys`, find the old deploy key, and delete its line. Run the same command again, then:

   ```bash
   gh workflow run deploy-rehearsal.yml --ref master
   gh workflow run db-backup.yml --ref master
   ```

   Expected: the old fingerprint is gone and both runs succeed. The rehearsal success shows it logs in with `REHEARSAL_SSH_KEY`.

10. Delete the repository-wide copies of the full key:

    ```bash
    gh secret delete PRIVATE_KEY
    gh secret delete PRIVATE_KEY --app dependabot
    git push origin origin/master:refs/heads/key-probe
    gh workflow run deploy-rehearsal.yml --ref key-probe
    ```

    Expected: the readback prints `ENV OK` with no `environment-readback: WARN` line. The `key-probe` run log shows `full_key_visible=false`, which shows that a feature branch cannot read the full key. Delete the branch with `git push origin --delete key-probe`.

11. Open a pull request that drops the three `|| secrets.PRIVATE_KEY` fallbacks in `deploy-rehearsal.yml` and the K1 allowlist, with the `k1-real-tree` case expecting 0 `WARN (K1)` lines. Check it with:

    ```bash
    bin/check-composite-contracts 2>&1 | grep -c 'WARN (K1)'
    ```

    Expected: `0`.

---

## 8. Sim Recap (GitHub Actions primary, Mac poller second host)

Recaps run on a GitHub Actions runner from `.github/workflows/sim-recap.yml`. Prod dispatches the workflow when the updater queues a sim. A schedule every 10 minutes covers a lost dispatch and picks up rows whose wait has ended. The Mac poller below is the second host. Both hosts can run at once because the queue claim is an atomic conditional UPDATE scoped by host. The design is in ADR-0154 and ADR-0196.

With no secrets set, the workflow skips every real step and ends green. Merging it before the setup below is safe.

### Secrets

Nine Actions secrets switch the workflow on: `CLAUDE_CODE_OAUTH_TOKEN`, `SIM_RECAP_SSH_KEY`, `SIM_RECAP_REMOTE_ROOT`, `SIM_RECAP_DB_USER`, `SIM_RECAP_DB_NAME`, `SIM_RECAP_DB_PASSWORD`, plus the existing `HOST` and `PORT` and `USERNAME`. Two more are optional ops-alert settings. `SIM_RECAP_OPS_WEBHOOK_URL` turns alerts on, and `SIM_RECAP_OPS_ALERT_THREAD_ID` moves them from the webhook's channel into a thread. The table in section 7 lists where each one lives. If any required secret is empty the workflow skips and prints `secrets not configured, skipping`.

### Installing the restricted key

1. Generate a dedicated key: `ssh-keygen -t ed25519 -f sim-recap-actions -C sim-recap-actions -N ''`.
2. On the production box, run `chmod +x <root>/bin/sim-recap-ssh-gate` if the deploy did not preserve the execute bit, then run `bin/sim-recap-ssh-gate --print-key-line sim-recap-actions.pub`. Append the one line it prints to `~/.ssh/authorized_keys`. Do not edit the line by hand. It carries `restrict`, a `permitopen` for `127.0.0.1:3306`, and the forced `command=`.
3. Store the private key as the `SIM_RECAP_SSH_KEY` Actions secret, then delete the local copy.
4. Check the restriction from any machine with the private key: `ssh -i sim-recap-actions <user>@<host> id`. The reply must be `sim-recap-ssh-gate: denied: id`. Any other reply means the line lost its `command=` and the key has a shell. Remove it at once.
5. Confirm the gate accepts a live queue call: `ssh -i sim-recap-actions <user>@<host> "php <root>/ibl5/scripts/simRecapQueue.php find --sim=1"` must print JSON. The gate compares the root path as a plain string. A `SIM_RECAP_REMOTE_ROOT` secret whose value differs by a symlink or a trailing slash makes the gate deny every call. This step catches the mismatch at install time.

### Dispatch from prod

Copy `ibl5/config/github-dispatch.config.example.php` to `ibl5/config/github-dispatch.config.php` on the production box. Fill in the repo and a fine-grained PAT with Contents read and write. Also grant Actions read and write if you want the run link in #admin-chat and on the simSummaries page. It is optional: the client tries `workflow_dispatch` first, which needs Actions, and falls back to `repository_dispatch` when GitHub refuses it. The updater's `QueueSimSummaryStep` then adds `GitHub Actions run dispatched.` to its message when a sim is queued. An empty token turns dispatch off.

### Manual rerun

Run `gh workflow run sim-recap.yml` for a claim-next drain. Add `-f sim=<N>` to claim a specific sim; only do this after re-queuing it on prod, because the tick exits 1 and turns the job red when that sim is not pending. Watch it with `gh run watch`. The job log stays quiet on purpose, because the repo is public. Read the outcome in the recap viewer or #admin-chat. Prod posts one line there per state change: retrying, waiting for the usage reset, handed to the other host, unavailable, posted, or recovered. A park that retries, waits, or hands off keeps the run green, and a later tick or the other host picks it up. A red run means the sim is terminal (`failed`) and needs a human. The #admin-chat line names the fix. An `auth failed` line in the log means the `CLAUDE_CODE_OAUTH_TOKEN` secret is invalid or expired. Replace it with a fresh token from `claude setup-token`. ADR-0196 has the full routing table.

### The Mac poller is the second host

The Mac poller runs as an active second host (ADR-0196). It claims rows handed to the Mac, and it backs up an unrouted row after 45 minutes without GitHub progress. `bin/lib/launchd-expected-jobs.sh` lists `com.ibl5.sim-recap-poll`, so `bin/launchd-health-check` flags the job when it is missing. Keep it installed.

### Mac poller (second host)

The sim recap poller is a macOS LaunchAgent (`com.ibl5.sim-recap-poll`, label managed by `bin/sim-recap-cron-setup`) that fires `bin/sim-recap-tick` every 300 s.

### Google Sheets refresh cron

The Google Sheets player export has its own prod crontab worker, `ibl5/scripts/googleSheetRefreshTick.php`, separate from the sim recap LaunchAgent. Install, verify, exit codes, key rotation, and the `broken` reasons are in `ibl5/docs/GOOGLE_SHEETS_SETUP.md` section 5. `php ibl5/scripts/googleSheetRefreshTick.php --dry-run` shows the pending queue without calling Google.

### Phase gate: the poller stays loaded

Recap generation is gated to **HEAT and Regular Season** (`RecapPhasePolicy::ENABLED_PHASES`). In a disabled phase (Preseason, or Playoffs onward), a tick that finds no pending sim and `recaps_enabled: false` logs the phase and exits 0. It does the same reclaim-stale and claim-next ssh calls as an idle in-season tick, so a disabled tick costs the same. The job is never booted out.

### Resuming after a phase change

No action is needed. The first tick after the phase becomes HEAT or Regular Season sees `recaps_enabled: true` and runs normally, within about 5 minutes. When the season phase is advanced via the League Control Panel admin, `setSeasonPhase()` posts an informational notice to `#admin-chat` if the new phase is enabled.

Use `--resume` only to manually re-arm a job that is not loaded, for example after a manual bootout:

```bash
bin/sim-recap-cron-setup --resume
```

This runs `launchctl bootout` (no-op if not loaded) followed by `launchctl bootstrap` against the existing plist. It refuses with an error if the plist does not exist. Run `bin/sim-recap-cron-setup --install-schedule` first if the LaunchAgent was never installed.

### Manual-run guards

`bin/sim-recap-tick` has no self-unload path. A manual run with `--dry-run` never touches the queue or the DB, and `--sim=N` skips the phase gate so a specific sim can be processed by hand.

## College lookup queue

The site looks up blank player colleges on the web and asks an admin to approve each one. The design is in ADR-0341.

1. A draft class upload first puts back the colleges already approved for that draft year. It then queues every row that still has a blank college in `ibl_college_lookups` (the CSV's optional college is field 36, after the offseason columns in fields 28-35). A name that already has a queue row for that year, even a rejected one, is not queued again. Last, the upload asks GitHub to start the `College lookup` workflow for that draft year.
2. The `College lookup` workflow (`.github/workflows/college-lookup.yml`) runs `bin/college-lookup-tick --year=YYYY`. One run works one draft year. It claims rows until the queue is empty, an auth or usage-limit failure stops it, or its 30-minute budget ends. An auth or usage-limit stop exits 3, so the job shows red. Each draft year has its own concurrency group, so a waiting run for one year never replaces a waiting run for another. It asks `claude` with only web tools and stores each answer as a suggestion. The job has no DB secret and talks to prod only through `ibl5/scripts/collegeLookupQueue.php` over the sim-recap SSH key.
3. An admin opens `collegeLookupReview.php` from the League Control Panel during the Playoffs or Draft phase. Each row has a text box filled with the suggestion. The admin can change the text, then press Approve. The notice says what was written: the player, or only the draft class prospect. Reject drops the row.
4. Each `.plr` import (Update All The Things) runs `FillCollegeStep`, which copies the college onto the drafted player's row. The import does not delete the draft placeholder rows. An admin does that first, with the button described in "Replace the draft placeholders" below. When a name is shared in a draft year, the step fills nobody. The owner then sets the college by hand (see "Set a college by hand" below).

One rule decides whether a name is shared, and Approve, the class upload, this step and the rookie export all use it (`Draft\ProspectName`). A name is shared in a draft year when two `ibl_draft` slots of that year hold it, two `ibl_draft_class` rows of that year's class hold it (drafted or not), or two `ibl_plr` rows of that `draftyear` hold it. Names are compared on their first 32 characters.

`ibl_draft_class` has no year column, so `ProspectName::CLASS_YEAR_SQL` works out which draft the class belongs to. It is the newest draft with a pick when more than half of that draft's picks are names in the class. Otherwise it is the season's ending year, which covers a new class before its first pick. Approve, the class upload, the import fill and the rookie export all read the year from there.

To queue the 2005 to 2008 players who have no college, run this once from an owner shell on prod:

```bash
php ibl5/scripts/collegeLookupQueue.php enqueue-backfill
```

A second run adds nothing, because each player can hold only one queue row.

To start a run by hand, open Actions, pick College lookup, press Run workflow, and type the draft year. The site starts the same run after each draft class upload. When the upload cannot reach GitHub, the upload still succeeds and you press Run yourself.

A row that fails goes back to `pending` and carries that run's token, so the same run skips it and the next run tries it again. The causes are `flaky`, `usage_limit`, `auth`, `transport`, and `prompt`. After 5 tries a row becomes `unresolved`. An `unresolved` row still shows on the review page, so the admin can type the college by hand. An auth or usage-limit failure ends the run, and the rows it did not reach wait for the next run.

A lookup that finds no college is parked as `prompt` and retried the same way. A low-confidence college is stored as `unresolved` so the admin sees it on the review page, and the Discord summary names it. Approving fills only blank colleges and never overwrites one.

Three notices on the review page say that something did not reach a player:

- "Approved, but nobody with that name was found for that draft" means the row is approved and the college is not saved to anyone yet. A later `.plr` import can save it if exactly one player drafted that year has the name. A draft class upload can save it too, but only when the uploaded class is from the same draft year as the row.
- "The college was not saved to a player: two or more rows from that draft have the name" means nothing was written. The row stays on the review list. If the two rows are one player and that player's leftover placeholder, replace the placeholders (below) and press Approve again. If they are two people, set the college by hand for the right person, then reject the row.
- "No player was changed: that player is gone, or the site already has a college for that name" means nothing was written and the row stays in the list. Reject the row to clear it.

If a second prospect with the same name arrives in a later class upload, an earlier approval fills neither of them. That row has already left the review list, so set the college by hand.

### Replace the draft placeholders

At each pick, the site makes a placeholder row in `ibl_plr` with a `pid` of 90000 or higher. An admin swaps the placeholders for the real rows, in this order:

1. Check that the `.plr` file you will import already holds the drafted players. If the site export writes them (`ibl5/docs/JSB_EXPORT_RUNBOOK.md` § Offseason export), run that export first, because it reads the placeholder rows.
2. In the League Control Panel, during the Free Agency phase, press "Delete Draft Player Placeholders". It deletes every `ibl_plr` row with a `pid` of 90000 or higher.
3. Press "Update All The Things" to import the `.plr`. The import adds the real rows, and `FillCollegeStep` fills their colleges.

If someone imports first and the file gives a player a new `pid`, the placeholder and the real row both hold the name. The name then counts as shared, and nobody gets the college. Press the delete button and import again to fix it.

### Set a college by hand

Use this when two people share a name. Pick the case that fits the person, and run the `SELECT` right before the `UPDATE`. `ibl_plr` holds only the first 32 characters of a name, so cut a longer name there.

**Drafted player.** The player has a row in `ibl_plr`. Find the `pid`, then set the college on it:

```sql
SELECT pid, name, pos, age, draftyear, draftround, draftpickno, college
FROM ibl_plr WHERE name = 'First Last' AND draftyear = 2009;

UPDATE ibl_plr SET college = 'Duke' WHERE pid = 12345;
```

If the `pid` is 90000 or higher, the row may still be the draft placeholder. A college set on a placeholder is lost when an admin deletes it. Finish the steps in "Replace the draft placeholders" first, then run the `SELECT` again and use the `pid` it shows. That `pid` can still be 90000 or higher, because the site export keeps the placeholder's number.

**Undrafted prospect.** The prospect has no `pid` yet, only a row in `ibl_draft_class`. Find the row `id`, then set the college on it:

```sql
SELECT id, name, pos, age, drafted, college
FROM ibl_draft_class WHERE name = 'First Last';

UPDATE ibl_draft_class SET college = 'Duke' WHERE id = 42;
```

A class upload deletes every row and numbers the new ones again. Read the `id` fresh each time and never reuse one from an earlier upload. The upload also clears a college set this way, so put the college in field 36 of the CSV before you upload the class again.

If that prospect is drafted later, the pick copies the college to the placeholder row only. While the name is shared, the import does not carry it to the real row. After the placeholders are replaced, set it again with the drafted player steps.

Each run that had failures posts one summary to the sim-recap ops Discord webhook and thread. Rows the run did not reach stay `pending` for the next run.

The `enqueue-backfill` verb runs from an owner shell on prod. The SSH gate does not admit it. Approval happens only on `collegeLookupReview.php`.

To see the next row without claiming it or running `claude`, run `bin/college-lookup-tick --year=YYYY --dry-run`.

## 9. Data Retention and Account Deletion

The site stores IP addresses and account data only as long as it needs them (backlog#1258). This section lists what is kept, how the nightly purge runs, and how to delete one account by hand.

### What is kept, and for how long

| Data | Kept for | How it goes away |
|------|----------|------------------|
| `auth_users_audit_log` rows (login events, with IP) | 180 days (`DataRetentionService::AUDIT_LOG_RETENTION_DAYS`) | The `purge-audit-log` job in `.github/workflows/db-backup.yml` deletes older rows each night, after the verified dump. |
| `nuke_stories.rating_ip` | Never stored now | Migration 219 reset every old value to `'0'`. |
| `last_moderation_ip` | Never stored now | Migration 073 dropped the column. |
| DB dumps | 14 days | The backup rotation deletes older dumps. A purged or deleted row survives in these dumps until they rotate out. |

### Audit-log purge

Run these from `www` on prod:

```bash
php ibl5/bin/purge-audit-log --dry-run            # count rows older than 180 days
php ibl5/bin/purge-audit-log --days=365 --dry-run # count with a longer window
php ibl5/bin/purge-audit-log                      # delete rows older than 180 days
```

Until the script reaches prod through promote-to-production, the nightly job prints `purge-audit-log: SKIP: script not on prod yet` and passes. When the purge fails, the `notify-purge-failure` job sends the owner a Discord DM. Tonight's verified dump is then the restore point.

### Deleting an account

`ibl5/bin/delete-account` removes one `auth_users` row and every row keyed to it, in one transaction. Without `--confirm` it only counts rows.

1. Take a fresh dump first. The delete cannot be undone any other way.
2. Find the account id: `SELECT id FROM auth_users WHERE username = '...'`.
3. Run the dry run and read the per-table counts and any GM warnings:
   ```bash
   php ibl5/bin/delete-account --user-id=7
   ```
4. Delete for real:
   ```bash
   php ibl5/bin/delete-account --user-id=7 --confirm
   ```

Exit codes: 0 done, 1 failed and rolled back, 2 bad flags or no database, 3 unknown id. The output prints ids, counts, table names, and the name of each team left without a GM. It never prints the account's name or email address.

The script deletes the account's rows in the auth tables (confirmations, OTPs, 2FA, remember-me tokens, password resets, audit log), `ibl_api_keys`, and `ibl_google_sheet_connections`. It sets `admin_id` to NULL on audit rows the account wrote about other users. It sets `ibl_events.username` and `ibl_team_info.gm_username` to NULL where they match the account's username. The `auth_users` row goes last.

### What it does not touch

- The team row, owner fields, and awards stay. A team the account managed has no GM afterward, and the dry run warns about each one.
- Other `ibl_events` columns stay. Only `username` becomes NULL.
- Saved depth charts keep the username. Those rows are team data.
- Rows in `auth_users_throttling` expire on their own.
- The DB dumps keep the account for 14 days.
- An open login session ends when the auth library next re-reads the account, within 5 minutes by default.

### Restoring purged audit rows

Pull the table out of a dump, load it into a scratch database, then `INSERT ... SELECT` the range you need back into `auth_users_audit_log`:

```bash
zcat dump.sql.gz | sed -n '/^-- Table structure for table `auth_users_audit_log`/,/^-- Table structure for table `auth_users_confirmations`/p' > audit.sql
```

## Sim recap Discord publisher

IBLbot posts each finished Regular Season sim into Discord as a slow drip. Prod enqueues the sim from the `notify` verb and pokes IBLbot. The PHP side is in `ibl5/classes/SimRecap/README.md` and the IBLbot side is in `ibl5/IBLbot/README.sim-recap.md`. The publisher stays off until `SIM_RECAP_PUBLISH_TARGET` is set.

Publisher failures go to #errors. To turn on the bot's alerts after this change deploys:

1. On the prod box, open the prod `logging.config.php` and copy the #errors webhook URL the error handler already uses. Never paste it into chat, a ticket, or a commit.
2. Add `SIM_RECAP_ERRORS_WEBHOOK_URL=<that URL>` to the prod IBLbot `.env`.
3. Restart the bot with `pm2 restart <name>`, using the IBLbot name that `pm2 list` shows.
4. Read the bot's startup log. The line `SIM_RECAP_ERRORS_WEBHOOK_URL is not set` must be absent.

Without the key the bot logs failures only, as before.

1. **Discord permissions for IBLbot.** In `#live-sims`: View Channel, Send Messages, Create Public Threads, Send Messages in Threads, Read Message History, and Embed Links. Add a channel-level grant of Mention @everyone, @here, and All Roles so the `@IBL` ping works. The bot sends with `allowed_mentions` set to `parse: []`, which still blocks `@everyone`. In `#injuries`: View Channel, Send Messages, and Read Message History.
2. **Service-tier API key.** Issue a key for `SIM_RECAP_API_KEY` the way the bug-bot key is issued: a row in `ibl_api_keys` with a rate-limit tier of `elevated` or `unlimited`. A `standard` key gets a 403 from every publisher route. Put the key in IBLbot's environment file on the prod box.
3. **Testing-guild dry run.** Do this before you enable prod. Run a local IBLbot with the test bot token. Set `API_BASE_URL` to a worktree stack, `SIM_RECAP_PUBLISH_TARGET=testing`, and `SIM_RECAP_TEST_CHANNEL_ID` to a channel in the testing guild. Then run `publish-enqueue --sim=N` against that worktree DB. The prod row stays untouched, and the testing target strips every mention.
4. **Turning prod on.** Set `SIM_RECAP_PUBLISH_TARGET=prod` in IBLbot's environment file, then run `pm2 restart iblbot`. A sim that was enqueued more than 6 hours ago and has not started is never claimed, so nothing old posts when you switch the publisher on.
5. **Commissioner switch.** After the deploy that added the switch, auto-posting is paused even though prod has `SIM_RECAP_PUBLISH_TARGET=prod`. The League Control Panel setting "Sim recap Discord posting" starts at Off. The commissioner opens the League Control Panel, sets it to On, and submits. While it is Off, `claim-next` answers 204 and the bot claims nothing. A sim enqueued while the switch is off is posted once it goes On, as long as it is no more than 6 hours old and has not started. An older sim that never started is skipped, so a long pause never floods the channel. Switching Off in the middle of a post stops before the next message. Switching On again resumes at the next unposted message, so no message repeats. Each off-then-on cycle during a post costs that sim one claim attempt, and a row stops being claimed at 5 attempts.
6. **Title override.** Before a sim finishes, set its thread name with `php ibl5/scripts/simRecapQueue.php publish-title --sim=N --title="..."`. Use `--clear` in place of `--title` to remove it. The title must be 1 to 100 characters.
7. **Recovery.** A row whose `attempts` reached 5 is never claimed again. Reset it with `php ibl5/scripts/simRecapQueue.php publish-enqueue --sim=N --retry`. It prints `not found or finished` and exits 1 for a missing or finished row. A reset row resumes after the last posted step. To see what a sim would post without posting it, run `publish-script --sim=N`.

## 10. Free Agent Prep Report (faprep.php)

`ibl5/faprep.php` is a standalone admin page. It renders one HTML table of every non-retired player (`ibl_plr` rows with `retired = 0`, ordered by `ordinal`), joined to `ibl_team_info` for the team name. The commissioner uses it to prepare the free agency period.

History: [PR #555](https://github.com/a-jay85/IBL5/pull/555) restored the page after a November 2025 deletion. [PR #1015](https://github.com/a-jay85/IBL5/pull/1015) added the admin gate and output escaping. [PR #2368](https://github.com/a-jay85/IBL5/pull/2368) added the guard test and the Playwright specs.

### Access

- **URL.** Open `/ibl5/faprep.php` directly. No nav menu entry or admin-panel link points to it.
- **Who.** Admins only. The page calls `is_admin()` first and answers HTTP 403 `Forbidden` to everyone else, including logged-in GMs.
- **Routing.** It is a root script. It does not go through `modules.php`.

### How it differs from Free Agency Preview

The public module at `modules.php?name=FreeAgencyPreview` (optional `&year=`) covers a narrower set. It keeps only players whose contract salary for the chosen year is 0, meaning their contracts expire that year. Its table also leaves out coach, stamina, and ordinal. The faprep page lists every active player and includes those columns. The two pages answer different questions, so both stay.

### Tests that guard it

- `ibl5/tests/WideUnit/Scripts/FaprepGuardTest.php` renders the template and asserts the file carries exactly 13 escaped output calls, one per column.
- `ibl5/tests/e2e/smoke/faprep-admin.spec.ts` renders the page as an admin against the CI seed and checks that an anonymous visitor gets 403. A column renamed by a migration breaks this spec in CI.
- `ibl5/tests/e2e/flows/faprep-xss-escape.spec.ts` checks that a script tag in a player name renders as text.
- `ibl5/tests/e2e/flows/role-gating-non-admin.spec.ts` checks that a logged-in regular user gets 403.

### Changing it

When you add, drop, or rename a column, update the SELECT and the template together and escape every new cell. FaprepGuardTest pins the escaped-call count at 13, so update that expected count in the same PR. Run the guard test and the three specs above before shipping.

### FA demands generator (fa-demands.php)

Open `/ibl5/fa-demands.php` as an admin. The page previews the dem1 to dem6 demands for every active player. A confirm button appears only in the Draft or Free Agency phase. Confirming replaces every `ibl_demands` row in one transaction. `import-demands.php` remains for loading a hand-edited CSV.
