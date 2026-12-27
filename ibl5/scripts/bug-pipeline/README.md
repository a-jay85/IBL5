---
description: Bug-pipeline PHP CLI layer. How to exercise it end-to-end against a scratch DB, the operator_context row field, and the behavioural gotchas (UTC timestamps, claim-loser semantics, tick sequencing) the shell harnesses cannot prove.
last_verified: 2026-12-26
---

# Bug Pipeline CLI

These scripts are the PHP CLI layer of the Discord bug pipeline. The bash driver
`bin/bug-pipeline-tick` is fully env-seamed, so a whole tick can run against throwaway
targets — scratch DB, stub `claude`/`gh` binaries, and a fake bot HTTP responder.

## Running it end-to-end

Use the provisioned harness, not a hand-rolled one:

```bash
bin/bug-pipeline-test-env                       # scratch DB + stubs + test bot
source /tmp/bug-pipeline-test-env.sh
BUG_PIPELINE_E2E=1 bin/bug-pipeline-e2e         # real DB writes + a real tick
bin/bug-pipeline-test-env --teardown
```

`bin/bug-pipeline-test-env` loads these files from `ibl5/migrations/` into the scratch DB:

- `ibl5/migrations/153_create_bug_pipeline_tables.sql` creates the bug-pipeline tables.
- `ibl5/migrations/158_create_bug_report_attachments.sql` adds attachments. Without it the
  claim's attachment join fatals.
- `ibl5/migrations/177_add_filed_status_to_bug_reports.sql` adds the `filed` status.
- `ibl5/migrations/178_add_roster_error_class_to_bug_reports.sql` adds the `roster_error` class.
- `ibl5/migrations/198_bug_pipeline_dormant_and_operator_context.sql` adds the `dormant`
  status and the operator-context table.
- `ibl5/migrations/221_create_ibl_bug_issue_notices.sql` creates the issue-notice table.

It exports `DB_HOST`/`DB_USER`/`DB_PASS`/`DB_NAME`, `BOT_BASE_URL`,
`CLAUDE_BIN`, and `GH_BIN`. The `DB_*` redirection only takes effect when the `ibl5/config.php`
that `_bootstrap.php` requires still carries the legacy `getenv('DB_*')` fallback lines, which is
the shape of the main checkout's untracked file that `bin/wt-new` copies into each worktree. A
`config.php` built from the current `ibl5/config.php.example` ignores those variables and reads
`$dbhost`/`$dbuname`/`$dbpass`/`$dbname` from the gitignored `ibl5/config.local.php`; under that
shape the CLI scripts write into whatever database `config.local.php` names. The
three-barrier isolation design is
`ibl5/docs/decisions/0111-bug-pipeline-test-isolation.md`.

It also exports `BUG_OPERATOR_DISCORD_ID`. The test bot reads that variable from
`.env.bugbot.test` and refuses to start without it.

## Operator context in the row JSON

`list-active-conversations.php` and `claim-next.php` add an `operator_context` array to each
row. Each entry carries `message_id` (a string), `created_at` and `content`. The tick renders
the entries into the trusted `<operator>` prompt block and drops those message ids from the
transcript. Dormant rows never appear in either script's output (ADR-0213).

`bin/bug-pipeline-e2e` Phase 8 covers the wake path. Case 8.1 checks that enqueue lands in
`dormant` and stays out of the enumerator. Cases 8.2 to 8.6 call the real wake endpoint: a
non-operator is rejected, a wake moves `dormant` to `queued`, a re-mention appends, a replayed
message id is a no-op, one real tick classifies the woken row, and a stopped row restarts. They
print `SKIP` unless `BUG_PIPELINE_API_BASE_URL` and `API_KEY` are exported.

This is the layer worth running before merging a bug-pipeline PR. The shell harnesses
(`bin/test-bug-pipeline-classify` and siblings) stub the PHP layer, so they **cannot** prove
that a transition option actually round-trips into a DB column — the E2E run can. That is how
`--thread-id` on the `queued --class=bug` transition was proved to persist, and how
reconcile's PR post was proved idempotent across ticks.

## Poking the scratch DB by hand

The main stack's MariaDB container `ibl5-mariadb` publishes host `127.0.0.1:3306`, creds
`root`/`root`. The Homebrew `mysql` client defaults to requiring TLS, which that server does
not offer, so **`--skip-ssl` is mandatory** — without it you get `ERROR 2026 TLS/SSL error`:

```bash
mysql --skip-ssl -h 127.0.0.1 -P 3306 -u root -proot "$DB_NAME" -e "SELECT id,status FROM ibl_bug_reports"
```

## There is no enqueue CLI script

This directory has claim-next, transition, the `list-*` and `issue-notice-*` scripts,
`report-issue-renumber.php`, and the reporter-tech-level pair. None of them enqueues. Ingestion
is HTTP-only, and that path cannot run against the scratch DB. The scratch DB holds only the
bug-pipeline tables, so there is no `ibl_api_keys` and no `ibl_team_info`, and both the API-key
check and `isKnownDiscordID()` fail. To seed a row outside the E2E harness, call the repository
directly. Host PHP is installed, so no container is needed:

```bash
(cd ibl5 && DB_HOST=127.0.0.1 DB_USER=root DB_PASS=root DB_NAME="$DB_NAME" php -r '
require __DIR__ . "/scripts/bug-pipeline/_bootstrap.php";
$r = new \BugPipeline\BugReportRepository($mysqli_db);
echo $r->enqueueAuthorizedAndAdvance("<author_snowflake>","<channel>","<message>","bug text"), "\n";')
```

The `DB_*` prefix on that command redirects the connection only under the legacy `config.php` shape described above. Under the `config.local.php` shape the variables are ignored and the connection goes to the database `config.local.php` names.

Then walk the row through:
`transition.php <id> queued --class=bug --thread-id=<snowflake>` →
`claim-next.php --owner=<token>` →
`transition.php <id> pr_open --pr=<n> --release-lease` → `fixed`.

The option is `--pr=`, **not** `--pr-number=`; `transition.php` rejects unknown options and
prints the full valid list.

## Gotchas

**The bash driver and the DB both use UTC.** `bin/bug-pipeline-tick`'s `epoch_of` and
`future_ts` force `TZ=UTC`, so DB timestamps compare correctly on a host in another time zone.
Seed test rows with `NOW()` offsets and no skew allowance.

**A claim loser returns nothing — it does not fall through.**
`BugReportClaimRepository::claimNextHuntable()` picks the oldest huntable row, then
`claimQueued()` re-asserts `status='queued'`; on a lost race it returns null rather than
trying the next row. So "N racers get N distinct ids" is a **wrong** assertion. The
discriminating one: fire 8 concurrent `claim-next` processes at 4 huntable rows → 3 are
claimed, each by exactly one `lease_owner`, no id twice, and the losers exit 0 silently.

**Tick sequencing.** `main()` runs `reconcile_pr_open_rows` → `maybe_hunt` → classify. A row
classified on tick N is claimed by the hunter on tick N+1, which tries `bin/wt-new` against
the fake repo and fails — harmless, it logs, releases the lease, and re-queues. To exercise
only classify + reconcile, run **one** tick and read the DB.

**`CLAUDE_BIN` must emit the full envelope**, not the bare schema object. `run_structured_call`
reads `.result` off a `{"is_error":false,"result":{…}}` wrapper; a bare object logs
"envelope is_error/unparseable — safe fallback, row unchanged". The `GH_BIN` stub echoes an
issue URL on `issue create` and a bare PR number on `pr list` — the driver's `--jq` is already
applied, so it emits the final value.
