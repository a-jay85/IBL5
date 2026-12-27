---
description: Fire-and-forget product-analytics request logging to the ibl_events table, with traffic classification and domain-event instrumentation.
last_verified: 2026-12-27
---

# EventLog

Single repository class (`EventLogRepository`) that writes request events to the `ibl_events` database table for product analytics. The pattern is fire-and-forget: `EventLogger::flush()` wraps the write in a `try/catch` and never rethrows on failure, so a logging error never disrupts the request. String fields are pre-truncated by the bootstrap step before they go into the `PendingEvent`, to avoid column-width violations.

## Columns (migration 159)

Four columns were added in migration 159:

- **`session_id`** (`VARCHAR(64) NULL`): SHA-256 hash of `session_id()`. The column holds the hash and never the raw session token. The hash is one-way and cannot be replayed. Rotates on login (`session_regenerate_id(true)` at `classes/Auth/AuthService.php`), so one visit spanning a login produces two distinct hashes. `NULL` when no PHP session is active. Do not treat this as a stable visit key.
- **`http_status`** (`SMALLINT NULL`): HTTP response code, captured at shutdown by `EventLogger::flush()`. `NULL` when the code is outside 100 to 599 (or absent). A request hard-killed before shutdown has no row at all.
- **`traffic_class`** (`VARCHAR(32) NULL`): Reporting label derived from the user agent and username. One of exactly five literals, evaluated in this order: `smoke-test`, `authenticated`, `crawler`, `spam`, `anonymous-human`. **NEVER use this column for authorization or rate-limiting**. It is a reporting label only, and an attacker can self-select into any class by crafting their user agent. An anonymous request whose user agent is missing, empty, or whitespace-only is a `crawler`; a logged-in GM with a blank user agent stays `authenticated`.
- **`action`** (`VARCHAR(64) NULL`): Domain-event literal set by a controller via `EventLogger::setAction()`. Always a hardcoded PHP string literal at the call site. It is never derived from `$_POST`/`$_GET`. `NULL` for plain pageviews.

## Lifecycle

The write is deferred past the response. `RequestEventLoggingBootstrap::boot()` captures the request fields into a `PendingEvent` and arms the shutdown flush. It touches no database:

```php
EventLogger::arm(new PendingEvent(/* ... */, requestTime: $requestTime), $db);
```

POST handlers set the domain event on their success path:

```php
EventLogger::setAction('trade_offer_submitted');
```

At shutdown, PHP calls `EventLogger::flush()`. It reads the response status, calls `litespeed_finish_request()` (when the SAPI has it) so the visitor is not kept waiting, then issues one `EventLogRepository::insert()`. That INSERT carries `max_statement_time=1` (`SET STATEMENT ... FOR`), so a stalled DB host cannot hold the worker for long. Finishing the response there is safe because `ErrorHandlerRegistrar` registers its shutdown handler in an earlier bootstrap step, so its output still reaches the client.

- **One write, one warning.** There is no INSERT-then-UPDATE. A failed write logs a single perf-channel warning (`Request event logging failed`). The repository's logger is muted, so a timeout does not also post a db-channel ERROR to Discord.
- **Hard kill.** If the PHP process is killed before shutdown, the row is absent. It is not a row with a NULL status.
- **`created_at`** is the request start time (`$_SERVER['REQUEST_TIME']`).
- The flush is self-resetting via `finally`, so a second call is a no-op. It runs after `exit`/`die` and after `HtmxHelper::redirect()`, which is why 302 responses are captured.

## Adding a new domain event

Call `\EventLog\EventLogger::setAction('your_event')` on the **success path** of the POST handler, **before** any redirect or `exit`. Use a hardcoded snake_case literal ≤ 64 chars. Never use a value derived from `$_POST`/`$_GET`. The call must be placed *below* any CSRF or validation guard so failed attempts never inflate conversion metrics.

## Weekly review

`bin/events-review` is the only reader of `ibl_events` outside the backup workflow. launchd runs it Sundays at 16:03 UTC (08:03 and 09:03 local entries plus `--at-reset`, so one fire runs across the PDT/PST switch) on the owner's Mac. It reads the last 7 days through the ADR-0093 SELECT-only credential and builds a digest with these sections: traffic classes against the prior week, active GMs and an event-count histogram, top routes for logged-in GMs (each with its distinct-GM count, e.g. `40  trade (1 GM)`) and for anonymous humans, domain actions, status classes, a 4xx breakdown (counts by 404 / 403 / other 4xx, the number of distinct route names drawing 4xx, and the top 4xx routes per human class), referer buckets, and a per-day trend. A tool-less `claude -p` run drafts 3 to 5 recommendations. The reply is defanged and posted to the #reviews channel through `bin/discord-dm`. Nothing is applied automatically. A week with fewer than 20 human events sends one line and spawns no model. The decision record is `ibl5/docs/decisions/0168-weekly-events-review.md`.

**Privacy contract.** The aggregate never selects `request_uri` or `user_agent`. It reduces `referer` to four literals: `none`, `internal`, `search`, `external`. `username` and `session_id` reach the output only as counts.

**Rendering rule for authors of new events.** An `action` literal must match `^[a-z][a-z0-9_]{0,47}$` or the digest folds it into `other`. A route renders only if a logged-in user hit it that week or an account with a team hit it in the last 90 days. Every other route name folds into `other`, because `route_name` comes from `?name=` and anyone can mint one. The 4xx route list uses the same fold set: the week's top 25 routes by logged-in views plus the 90-day list. A 4xx name outside that set folds. Events with no `route_name` print as a `no route name` count under each Top routes list.

**Setup, in this order:**

1. On prod, confirm the ADR-0093 SELECT-only user can read `ibl_events`. The script's preflight fails loudly if it cannot.
2. Write that user's password to a mode-600 file outside the repo.
3. Export the four `EVENTS_REVIEW_*` variables: `EVENTS_REVIEW_SSH_HOST`, `EVENTS_REVIEW_DB_USER`, `EVENTS_REVIEW_DB_NAME`, `EVENTS_REVIEW_DB_PASSWORD_FILE`.
4. Run `bin/events-review --print-schedule` to inspect the plist, then `--install-schedule` from the main checkout.
5. Run `bin/events-review --dry-run` for an on-demand look with no model call and no DM.

## Report-time traffic split (bin/events-review)

The weekly digest splits `anonymous-human` events into three groups when it builds the report. The logged `traffic_class` stays as `TrafficClassifier` wrote it.

- **Likely bot.** An event counts here when any of these holds:
  - its session has one event in the window and its Referer is absent, the bare site origin, or another site;
  - its Referer is the bare origin (`https://iblhoops.net` or `https://www.iblhoops.net`, either scheme, any case);
  - its user agent contains `MSIE` or `Trident`;
  - its user agent carries a `+http` contact link and is not the Google Sheets agent;
  - its session has 1,000 or more events in the window;
  - its session has 20 or more events and averages at least one per second from first to last;
  - the first event of its session in the window has the site root with a trailing slash as its Referer (`https://iblhoops.net/`). The root only redirects and links to nothing. A root Referer later in a session does not count.
- **Sheets import.** The `GoogleDocs; apps-spreadsheets` user agent. These are GMs pulling pages into their own spreadsheets with IMPORTHTML.
- **Anonymous human.** Everything left over. The week-over-week line, routes, 4xx rows, sessions, Referer mix, and daily rows all use this group for both weeks.

Events with no session id count as one-event sessions, so each one is judged alone.

The digest calls the first group likely bot because the rules are heuristics. About 1,250 one-event visits a week with no Referer use a current Chrome build. Some of those could be real people who opened a single page. Read the likely-bot line as an upper bound on bot traffic.

The Referer mix has a `bare-origin` bucket ahead of `internal`. It shows up in the likely-bot mix, since every bare-origin event lands in that group.
