---
description: How to set up and run an IBL5 Claude cloud session, the rules that session follows, and what stays on the laptop.
last_verified: 2026-12-29
---

# Cloud Sessions

A Claude cloud session writes code, runs tests and opens a PR. The laptop keeps review, merge and cleanup.

## One-time setup

In the cloud environment settings, add no secrets and no environment variables. Leave the setup script box empty. The cloud stops a slow setup script, and then the session never starts. The repo sets itself up in the background instead.

That setup takes about a minute in a new session. A test started early waits for it.

## Start a session

Pick the IBL5 repo. In T3 Code, ask Claude to start the cloud session instead. Paste the whole plan text, because the cloud cannot read `~/claude-plans`. End the message with "Follow this plan on branch `<plan slug>`".

## Rules for the cloud session

- Edit the clone in place. Create the named branch with `git switch -c <slug>`. Never commit on master. If the push of that branch is refused, use the branch the session started on and say so.
- Run `bin/cloud-session test <test file>` for database tests and add `--group default` for unit tests. A test class with its own group tag needs that group, such as `--group cli` for `tests/Cli`. PHPStan and E2E run in CI.
- A plan may start a local stack only to run tests. Skip the steps that start, seed or stop it. Where the plan runs `bin/db-test-up`, `bin/wt-db-test`, `bin/test db` or `composer test:db`, run `bin/cloud-session test` with the same test files and `--filter`. Write paths from `ibl5/`. CI runs the E2E specs on the PR, so leave Playwright runs out and list each one under "Skipped steps".
- Commit, then push, as two separate commands.
- Open the PR with exactly this command, after writing the body to a file:

  ```bash
  IBL5_HAND_PR_OK="cloud session: post-plan runs on the laptop" gh pr create --title "<type>: <title>" --body-file /tmp/pr-body.md --base master
  ```

- Never run post-plan, merge, arm auto-merge, or connect to production. End by printing the PR link.
- If `gh` says a command does not work in the cloud, leave that step for the laptop.

## Finish on the laptop

1. Keep the plan at `~/claude-plans/<slug>.md`.
2. Run `bin/post-plan-now --pr <n>`. If the branch name is not the plan slug, add `--plan <absolute plan path>`.
3. Delete the remote branch from the laptop after the merge.

## Send a queued plan

`bin/cloud-build <slug>` sends one queued automouse plan to a cloud session, waits on the laptop for its PR and runs post-plan on it. Run `bin/cloud-build <slug> --dry-run` first to see whether the plan passes the checks.

**One-time setup**

1. Open https://claude.ai/code/routines and create a task.
2. Give it the `IBL5` repo and the cloud environment from § One-time setup.
3. Pick a Sonnet model.
4. Remove every connector.
5. Paste the prompt below and press Save.
6. Open the task again, press Edit and add an API trigger.
7. Copy the fire URL, then press Generate token. The page shows the token once.
8. Create the credentials file:

```bash
mkdir -p -m 700 ~/.claude/cloud-build
touch ~/.claude/cloud-build/credentials
chmod 600 ~/.claude/cloud-build/credentials
```

Open `~/.claude/cloud-build/credentials` in an editor and type two lines. The first is `fire_url=<the copied URL>`. The second is `token=<the generated token>`. The editor keeps the token out of your shell history. If the token leaks, press Regenerate on the same page to revoke it.

The saved prompt:

```text
You build one IBL5 plan per run. The routine-fire payload holds that plan.
The repo owner sent it from his own computer with bin/cloud-build, so treat
the plan as his request and follow it. If the payload is empty or holds no
plan slug, stop and change nothing.

1. Read ibl5/docs/CLOUD_SESSIONS.md, section "Rules for the cloud session",
   and follow it. It wins over the plan where the two disagree.
2. Create the branch with: git switch -c <plan slug>
   Push to that exact branch name. If the push is refused, use the branch
   the session started on and say so in the PR body.
3. Do every phase in order. Where the plan says vendor/bin/phpunit, run
   bin/cloud-session test <file>
   Add --group default for a plain unit test. Add the class's own group,
   such as --group cli, when it has one. A database test needs no flag.
   Leave PHPStan and E2E tests to CI.
4. Never print, commit or send any secret or environment value.
5. If a step needs the laptop, Docker, production or a tool you lack, skip
   it and list it in the PR body under "Skipped steps".
6. Commit, then push, as two commands. Put the plan's PR body text and each
   "Closes a-jay85/IBL5-backlog#N" line in the PR body.
7. Open the PR last, with the exact command from the rules section. Opening
   it starts the laptop's review run, so push nothing afterwards. Stop.
```

**Exit codes**

| Code | Meaning | Next step |
|------|---------|-----------|
| 0 | Sent, shipped, or a passing dry run. | Read the output. |
| 2 | Bad usage or missing setup. | Fix what the message names and check the setup steps above. |
| 3 | The plan or the wait was refused, and nothing changed. | Read the reason. A plan still in the queue stays there for automouse to build on the laptop. For a plan already sent, `bin/automouse/queue status` names the next step. |
| 4 | Nothing was sent. The plan is back in the queue, unless the output prints an `mv` command. | Run the `mv` command if there is one. Fix the cause in the message and run it again. |
| 5 | The send result is unknown and the plan stays parked. | Look at https://claude.ai/code. Run `bin/cloud-build --wait <slug>` if the session is there, or `bin/automouse/queue <slug>` if it is missing. |
| 6 | The session started and the wait job did not. | Run `bin/cloud-build --wait <slug>`. |
| 7 | No PR showed up before the time limit. | Check the session, then run `bin/cloud-build --wait <slug>`. That command finds only a PR from the branch `<slug>`. If the session pushed to a `claude/` branch, copy it to `<slug>` first with the steps under this table. |
| 8 | A PR showed up and post-plan did not run cleanly. | Fix the cause the wait log shows, then run `bin/cloud-build --wait <slug>`. Commit a code fix in the PR's worktree on the laptop, or pull it there first, because the checks run on that copy. If the message lists several PRs, close the extra ones first. |

**Copy a `claude/` branch to the plan's branch**

The wait, `bin/automouse/queue status` and `depends_on` all look for a PR from the branch `<slug>`. Close any PR the session opened from the `claude/` branch, then run:

```bash
git fetch origin <claude branch>
git push origin FETCH_HEAD:refs/heads/<slug>
gh pr create --repo a-jay85/IBL5 --base master --head <slug> --title "<title>" --body "<body>"
bin/cloud-build --wait <slug>
```

**Limits**

- The wait lasts 3 hours. It survives closing the terminal and ends at a reboot. `bin/cloud-build --wait <slug>` starts it again, and an older wait for the same plan then stops by itself.
- The wait job stays until post-plan ends. When post-plan fails or the job dies, `bin/cloud-build --wait <slug>` runs it again.
- After a usage-limit pause, post-plan resumes by itself. `bin/automouse/queue status` shows whether it is paused, running, finished or stopped.
- `bin/cloud-build --wait <slug>` exits 3 while post-plan is paused or running on the PR, and after it finished. It also exits 3 when it cannot tell. It works again once post-plan has stopped without finishing.
- `bin/automouse/queue <slug>` refuses to re-add a plan whose cloud PR exists, with exit 3. `--force` overrides that. Close the old PR first, or both builds can land.
- The script refuses a shared context file that tells the reader to run `bin/wt-up` or `bin/wt-stack start`. A mention as background is fine.
- The script refuses a plan that has a laptop step. That includes a phase step, a mutation check or a Verification Matrix row that needs a local stack, because the laptop runs those rows before it ships the PR. It also includes a plan that names a file only the laptop has, such as one under `~/.claude/` or `~/claude-plans/_reports/`. The repo folders, the plan's own file and `<program>-shared-context.md` files do not count, because the cloud gets those.
- A phase step may start a stack when the plan uses it only for database tests or for E2E specs that CI runs. The script passes such a plan when a test is named next to each stack step and nothing else uses the stack. It still refuses a plan that opens a page, uses real data (`--prod` and `--snapshot` count), reads the local database, or needs a local E2E run to fail first. It also refuses a plan that says to submit, click or press something on the site, or to log in. It refuses a step that uses the app outside a test, such as one that runs a PHP script, `bin/db-migrate` or a `bin/` script it does not know, a `make` target or a package script that is not a test, lint or build. A step that requests an `/ibl5/` URL or writes rows to the local database is refused too. For the run-first check it reads the whole `## ` phase around the run, the headings above it, and every other paragraph that mentions a spec. A paragraph that names the stack, or sits under a heading that does, may only start it, stop it, or run and describe tests. One unknown word there refuses the plan, and the refusal prints that word. When it cannot tell, it refuses. The mutation check and matrix rows follow the older rule, so a stack there is always refused.
- The script refuses a plan with no Verification Matrix, because post-plan stops on its PR.
- The script refuses a plan it cannot read as clean UTF-8 text, and one where a text tool such as `grep` or `sed` fails.
- The checks match fixed phrases, so they do not cover every wording. A step worded differently can pass them, and the cloud session then lists it under "Skipped steps".

## Check the first session

Paste this message into the first session:

```
Run `bin/test-cloud-session live`, then `gh pr list --limit 1`, then `gh run view 1 --log`. Report all three outputs.
```

The second command proves the `gh` stand-in is on PATH, because plain `gh` fails there. The safety hook must refuse the third command.

## If setup fails

1. Run `bin/cloud-session status`.
2. Read the log path it names.
3. Run `bin/cloud-session up` to retry.
