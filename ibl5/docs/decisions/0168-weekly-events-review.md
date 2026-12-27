---
description: A weekly tool-less model run reads an aggregate digest of ibl_events through the SELECT-only credential and DMs recommendations to the owner. Raw URIs, user agents and identities never leave the database.
last_verified: 2026-12-27
---

# 0168. Weekly product-analytics review from ibl_events

**Amended 2026-11-01 (trigger).** The weekly schedule now lives in a T3 scheduled task on the owner's Mac, titled "Weekly events review", which fires Sundays at 09:25 local time. The task runs `bin/events-review` unchanged. The `com.ibl5.events-review` launchd job is unloaded and removed from `bin/lib/launchd-expected-jobs.sh`. `--install-schedule` and `--uninstall-schedule` still exist, but they are no longer the live trigger. The task runs without `--at-reset`. 09:25 Pacific lands after the 16:00 UTC usage reset in both PST and PDT.

## Status

Accepted

## Context

`ibl_events` has collected per-request analytics since migration 154 and gained `traffic_class`, `session_id`, `http_status`, and `action` in migration 159, but nothing reads it. ADR-0016 removed an earlier analytics layer because it accrued as write-only overhead. The table holds attacker-controllable strings (`request_uri`, `referer`, `route_name` minted from `?name=`) and per-GM identity (`username`, `session_id`). Any reader that hands those rows to a model or to Discord is both a privacy surface and a prompt-injection surface.

## Decision

One script, `bin/events-review`, reads `ibl_events` weekly through the ADR-0093 SELECT-only credential over an SSH tunnel and builds an aggregate digest. Raw `request_uri` and `user_agent` are never selected. `referer` leaves the database only as one of four literals, and identities leave only as counts. An awk allow-list prints a route only when an authenticated GM hit it that week, and folds every other token into `other`. A `claude -p` run with `--tools ""` and `--strict-mcp-config`, from a temp directory outside the repo, drafts 3 to 5 recommendations. The output is defanged and sent only to the owner through `bin/discord-dm`. Nothing is applied automatically. The job runs from launchd on the owner's Mac on the subscription, so the repo gains no API key. A week below the minimum human-event count sends one line and spawns no model.

Enforcement lives in `bin/test-events-review`, which runs in CI and pins the SQL block, the allow-list, the tool lockdown, and the DM defanging.

## Alternatives Considered

- **Extend `bin/sim-recap-tick`.** One fewer script. Rejected because that tick drives a queue and an agent with `Bash(mysql:*)`. This job needs no queue and no tools, so sharing a host would widen the privileged surface.
- **Let the model query the database itself.** Fresher answers. Rejected because it hands a model a production credential and attacker-controlled rows at once. The two-stage digest keeps the model tool-less.
- **A dashboard or stored digest history.** Easier trend views. Rejected because it rebuilds the write-only analytics layer that ADR-0016 removed. The DM is the only output.

## Consequences

- Positive: the owner gets a weekly read of GM behavior and data quality with no manual SQL.
- Positive: the model has no tools, so a prompt-injection in a route name can at worst change the wording of one DM.
- Negative: one Sonnet call per week on the owner's subscription.
- Negative: a new `bin/` script and test harness, accepted under the extend-before-add bar because no existing host owns a read-only analytics surface.
- Negative: the process runs under the owner's account and inherits the Mac's ambient SSH identity. Having no tools at all is the mitigation.

## References

- `bin/events-review`
- `bin/test-events-review`
- `ibl5/classes/EventLog/README.md`
- ADR-0016 (removed analytics layer) and ADR-0093 (SELECT-only production credential)

## Addendum — channel delivery and Sunday schedule (2026-10-20) <!-- slop-ok -->

The Decision above says the output is sent only to the owner through `bin/discord-dm`. That changed. The defanged output is now posted to the #reviews channel through `bin/discord-dm` and the `~/.iblbot-reviews-webhook-url` webhook. Failure notices stay on the default #dev webhook.

The job also gained a fixed schedule. It fires on Sunday at 16:03 UTC, the weekly Claude usage reset. launchd times are local only, so the plist holds two Sunday entries (08:03 and 09:03 local) and passes `--at-reset`. At any other UTC hour the script exits 0, so exactly one of the two fires runs in both PDT and PST. The exception is a catch-up: if launchd ran a fire late (the Mac was asleep) and no review went out in the last 6 days, the script runs at that hour, except on Sunday before 16 UTC, which waits for the 16:xx fire.

Everything else in the Decision is unchanged, including the SELECT-only credential, the tool-less model run, and the defanging.

## Addendum (2026-10-27): 4xx routes, distinct GMs per route, blank-UA crawlers

The digest gained two breakdowns.

Each authenticated route line now carries its distinct-GM count, for example `40  trade (1 GM)`. One GM produced 68 of 69 `trading` views on 2026-10-23, and a raw view count let that one user read as a trend. The count is `COUNT(DISTINCT username)`; `ibl_events` uses `utf8mb4_unicode_ci`, so case variants of one username count once.

A 4xx section reports, per human class, 4xx counts split into 404, 403, and other 4xx; the number of distinct route names that drew a 4xx; and the top 10 of those route names. Route names in this section follow the existing rule: a name renders only if it is one of the week's top 25 GM-viewed routes, and every other name counts into `other`. Probe names are attacker-mintable, so they always fold. The status split and the distinct-name count are the signal that survives the fold. Writing a bot rule still needs the URI or user agent, which the digest never carries; the owner reads `ibl_events` directly for that.

`TrafficClassifier` now files an anonymous request with a missing or blank user agent as `crawler`, and recognizes more HTTP-library user agents (`go-http-client`, `axios`, `scrapy`, `httpclient`, `java/`, `okhttp`, `node-fetch`, `libwww`, `headless`). Existing rows keep their stored class. The human bucket the digest reads gets cleaner from the deploy date on.

The privacy contract is unchanged. Every new statement is a SELECT under the same credential and selects neither `request_uri` nor `user_agent`. Usernames leave the database only as counts.

## Addendum 2026-11-10: likely-bot and Sheets-import split

Prod `ibl_events` for 2026-11-01 to 2026-11-07 showed most `anonymous-human` events coming from cookieless clients. 39,196 events carried a bare-origin Referer, each in its own session. Another 12,425 sessions with no Referer had one event each. Real anonymous readers follow links inside the site, about 2,000 to 3,000 events a week. The old week-over-week line compared two weeks that were mostly bots.

`bin/events-review` now splits `anonymous-human` at report time into likely bot, Sheets import, and anonymous human. The rules live in the Stage A SQL and run the same way on both weeks. Every anonymous-human figure in the digest uses the cleaned group. The digest shows the other two groups as count lines and gives likely bot its own Referer mix with a `bare-origin` bucket.

These options were rejected:

- A per-request classifier rule for no cookie and no Referer. It would mislabel every real visitor's first page view, and the no-Referer traffic caused no 500s.
- A bare-origin rule in `TrafficClassifier`. The edge block planned in a separate change and this report rule cover it.
- A floor on Chrome version. It goes stale as browsers ship.
- IP blocking. The traffic comes from a rotating residential proxy pool.
- A rule keyed on alpha-sorted box-score URLs. It needs `request_uri`, which the report SQL never reads, and the one-event and bare-origin rules already catch that traffic.

The SQL region check in `bin/test-events-review` now allows `user_agent` inside a `WHEN` test, the same way it already allowed `referer`. A `THEN` or `ELSE` value may not name either column, so only fixed labels leave the database. `request_uri` stays banned.

## Addendum 2026-12-06: high-volume sessions

The 2026-12-06 review reported anonymous-human traffic up 243%. Two sessions caused it. One made 8,692 hits on 2026-11-29, and the other made 8,405 hits on 2026-12-04. Each ran for about 90 minutes and stopped at 4,000 player pages and 4,000 box scores. Every hit carried an internal Referer, so the one-event and bare-origin rules passed both sessions. From 2026-10-04 to 2026-12-05 the largest other anonymous session made 284 hits in a week, and the largest authenticated session made 141.

`bin/events-review` now sets aside any anonymous session with 1,000 or more hits in a window as likely bot. The rule counts hits per session, so it needs no new column.

A Referer of the site root with a trailing slash stays human. The root URL only redirects to `/ibl5/index.php`. The site sends `strict-origin-when-cross-origin`, so a visitor who moves between the `www` and bare host, or from `http` to `https`, sends exactly that origin-only Referer.

## Addendum 2026-12-20: 90-day page list

The digest printed a page name only when a logged-in user opened that page in the same week. In the week of 2026-12-13 no GM opened a player page or a box score. Both names left the visitor list, and the review could read that as traffic falling to 0. After the bot split, visitors still opened 128 player pages that week, down from 419.

`bin/events-review` now also prints any page that an account with a team opened in the last 90 days. The owner chose this over a fixed list of names, which someone would have to keep current. On 2026-12-20 the 90-day list held 55 names, all real pages. It left 21 of 23,230 visitor hits on named pages folded into `other`, and one of those names was made up.

The longer window gives a bad name more time to appear, so the 90-day list counts only rows with a `team_id`. A spam account that signs up and logs in has no team and cannot add a name to it. The name shape check still applies, and names that only visitors used still fold.

Each Top routes list now ends with a count of events that have no route name, such as the home page. That was 22 of 48 logged-in events in the same week.

## Addendum 2026-12-20: sessions that start from the site root

This replaces the last paragraph of the 2026-12-06 addendum, which kept a trailing-slash root Referer as human. That paragraph was reasoned from browser behavior and not checked against traffic.

The check matched the week of 2026-12-13 to the web server log. In that week 524 anonymous sessions began with a root Referer. They made 1,505 of the 2,442 events the digest called human. None of those visitors loaded a stylesheet, script or image within 10 minutes. The same test found page files for 36 of 48 logged-in GM events.

`bin/events-review` now sets aside an anonymous session as likely bot when its first event in the window has the root Referer. Over 90 days only 3 of 1,602 logged-in sessions began that way, so few real people should match. A root Referer later in a session still counts as human.

A rule for a first Referer equal to the requested URL was rejected. 119 of the same 1,602 logged-in sessions match it.

`TrafficClassifier` now files the `Lightpanda` robot browser as `crawler`. Rows already stored keep their class. The one-event rule was already catching most of them in the digest.

## Addendum 2026-12-27: fast sessions

The digest for the week of 2026-12-20 reported anonymous-human traffic up 125%, from 937 to 2,108. Link walkers caused it. In that week 28 anonymous sessions opened 20 or more pages at one page per second or faster, 1,363 events in all. A typical one opened 26 different pages in 4 seconds. Each hit carried an internal Referer and no session reached 1,000 hits, so the earlier rules passed them.

`bin/events-review` now sets aside an anonymous session as likely bot when it has 20 or more events in the window and averages at least one per second from first to last. With the rule, the same week reads 745 against 937, down 20%.

The rule was checked against logged-in sessions from 2026-09-28 to 2026-12-27. None of the 1,373 matched, and the fastest one with 20 or more events averaged 0.53 events per second. A real visitor who opens many tabs at once and then leaves could still match.
