---
description: How to set up and run an IBL5 Claude cloud session, the rules that session follows, and what stays on the laptop.
last_verified: 2026-12-20
---

# Cloud Sessions

A Claude cloud session writes code, runs tests and opens a PR. The laptop keeps review, merge and cleanup.

## One-time setup

In the cloud environment settings, add no secrets and no environment variables. Paste this optional setup line. It only makes later starts faster.

```bash
git clone -q --depth 1 https://github.com/a-jay85/IBL5.git /opt/ibl5-setup && CLAUDE_CODE_REMOTE=true timeout 280 /opt/ibl5-setup/bin/cloud-session cache; exit 0
```

## Start a session

Pick the IBL5 repo. Paste the whole plan text, because the cloud cannot read `~/claude-plans`. End the message with "Follow this plan on branch `<plan slug>`".

## Rules for the cloud session

- Edit the clone in place. Create the named branch with `git switch -c <slug>`. Never commit on master. If the push of that branch is refused, use the branch the session started on and say so.
- Run `bin/cloud-session test <test file>` for database tests and add `--group default` for unit tests. PHPStan and E2E run in CI.
- Commit, then push, as two separate commands.
- Open the PR with exactly this command, after writing the body to a file:

  ```bash
  IBL5_HAND_PR_OK="cloud session: post-plan runs on the laptop" gh pr create --title "<type>: <title>" --body-file /tmp/pr-body.md --base master
  ```

- Never run post-plan, merge, arm auto-merge, or connect to production. End by printing the PR link.
- If `gh` says a command does not work in the cloud, leave that step for the laptop.

## Finish on the laptop

1. Keep the plan at `~/claude-plans/<slug>.md`.
2. Run `bin/post-plan-now --pr <n>`.
3. Delete the remote branch from the laptop after the merge.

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
