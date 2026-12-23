---
name: pr-burndown
description: "Burn down the open PRs that are stuck. A background fix job per PR rebases, fixes review findings and CI failures, and arms auto-merge unless the slim review seat holds the PR. The owner sees only the decisions that are theirs (UI sign-off, manual-test boxes, a design fork, a hold or a close) on one scoreboard page, with a full card per row and a recommended option. The owner answers in a batch."
last_verified: 2026-12-22
---

# /pr-burndown

Get stuck PRs moving with as few owner round-trips as possible. Background sessions fix
every PR that is red, conflicted, NOT READY or has open review threads. The owner sees only the
decisions that are theirs, as a batch of cards.

<user_request>
$ARGUMENTS
</user_request>

The request may name PR numbers, a count cap, or a filter such as "feat only". With no
request, walk every open PR that is stuck or waits on the owner.

This skill moves existing PRs. To find and queue new work, run `/reset-ready` first.

## Rules

- CI decides merges. Post-plan arms auto-merge unless the slim review seat holds the PR (ADR-0328). An important finding or a degraded seat leaves the PR unarmed and held for the owner. Once armed, the required
  checks gate it (`.claude/rules/auto-commit.md` § Merging). The `human-signoff` check
  holds a UI diff until the owner adds the `human-approved` label.
- **Merge brake.** While master is red, `bin/settle-pr-status` holds `All checks settled`
  pending with a `MASTER-RED:` description on each PR that would otherwise pass, and
  `bin/pr-triage` buckets the PR `MASTER-RED-HOLD` with the action
  `wait for master to go green`. No change to the PR clears it. A PR labeled `hotfix` is
  exempt and can merge while master is red. The brake runs only while the
  `MASTER_RED_BRAKE` repo variable is `1`.
- Fix without asking. Rebasing, fixing review findings and CI failures, regenerating
  snapshots and golden fixtures, writing tests the plan promised, and re-firing post-plan on a
  PR that is NOT READY or has commits the review never saw need no owner call. Neither does a
  page defect you can see in a screenshot, such as an unstyled page, cut-off text or columns
  that don't line up. Fix it before the owner sees the page.
  Step 4 runs them. Its hold and ask-first rules list the facts that must be clean before you
  launch or re-fire without asking.
- Ask the owner for everything else: a UI sign-off, a manual-test box, a design fork (the
  fix could go two ways), a one-way door on an unarmed PR whose `human-signoff` passes (the
  `Merge danger:` line says so, and nothing holds it automatically), and a hold or a close.
  Never guess one of these.
- An answer the owner already gave stays given. Before you make a card, read the PR's comments
  and this run's chat for an earlier pick. Carry that pick out. Don't send an unchanged card
  again in a follow-up. Say in one line that it still waits.
- Each owner decision gets its own card, and the owner's answer names its PR. Several
  cards may share one message. Never fold them into a ranked list with one answer for all.
- Every card stands alone. The owner may read it hours later, cold, without the earlier
  messages. A follow-up card repeats the full context. A card that only names a PR and asks
  "merge?" is a vague prompt. The owner treats it as unsafe and won't answer it.
- Say what a thing is. A bare label tells the owner nothing. The owner can't decode
  internal names: a manual-test row number ("row 43"), a check name with no gloss, a
  post-plan phase, a finding tag ("MISSING-FILE"), or a script name with no gloss. Write
  the meaning in plain words. Add the label after it in parentheses only when the owner
  needs it to act. For example, write "the live test: a GM connects a real Google account,
  the sheet shows up in Drive, and Refresh updates it (manual test row 43)". Never write
  "test row 43".
- Every claim on the card comes from live state fetched this turn. A scout summary or an
  earlier fetch is not evidence. A "green, just click" summary has been wrong before.
- No card for a PR whose live state you can't read. When a `--card` field prints
  `unknown (fetch failed)` or a line is missing, make no card for that PR and ask nothing
  about it. Name it in the reply as unread, and the next run tries again.
- An answer the owner already gave stays given. Each card's `memory:` lines are the owner's earlier picks and complaints, read from marked PR comments, each with the commit it was given on. Also read this run's chat for an earlier pick.
  - Same commit: do not ask again. Carry out the pick. `bin/pr-burndown-gadget` refuses an owner question on a commit that already has an answer. Two cases lift this. The owner asks in chat to see the PR again, or Step 4 § When a round ends says to ask again after a stuck fix job. Then set `"ask_again": true` and `"ask_again_why"` on its entry, as the `ask_again` rule under the judgment fields says.
  - Newer commit: the page shows "You picked ... on an older commit". Ask only if the new commits change the answer, or if Step 4 § When a round ends says to ask again.
  - A complaint stays open until the owner picks on a card from a later commit. Check that the new commits fix it before you show the card.
  - A held PR stays off the page until its head moves. Hide it with `{"number": N, "owner_call": false}` in `judgment.json`. Leaving it out of the judgment does not hide it, because the page still shows a row for every held PR. List it in the status line as `#N: held on your earlier pick`. Ask about it again only when the owner asks in chat. A stuck fix job does not lift a hold. Then give it `owner_call: true`, `"ask_again": true` and `"ask_again_why": "You asked to see it again."`.
- Ask about a PR only through a card on the page. The one exception is the question whether to re-fire (Step 4 § Hold and ask-first rules). Never list a PR in the reply as "still
  waiting on you" without one. A NOT READY PR, or one whose review is older than its code, never
  gets a card. The bot fixes it and reviews it again first, always.
- You tick a manual-test box only after the owner confirms it for that specific PR in chat.
- When the owner says "merge it" on a non-UI PR, run `gh pr merge <N> --squash --auto`. On a
  UI PR, run that command and also `gh pr edit <N> --add-label human-approved`.
- Skip draft PRs. The Step 1 gather leaves them out. Don't read a draft's text, launch a job
  on it, make a card for it or list it in the reply. The one exception is a draft the request
  names by number: save it to `$D/pr/N.json` with the Step 1 `gh pr view` line.
- Do not arm a PR this run did not fix.
- The fix job never fires post-plan, never waits on a post-plan verdict and never opens an
  interactive repair run.
- Never touch a PR's worktree while a post-plan run is live in it. Check `launchctl list`
  first (Step 6 has the command). A run started from a terminal has no launchctl label,
  so also treat a `post-plan-running` label or a `pgrep -f <abs worktree path>` hit as
  live. On 2026-11-08 a terminal run on #3793 showed only those two signs.
- A visual or design change comes back to the owner for a look before it merges, even
  after they pick a direction.
- The PR title type follows `.claude/rules/commit-conventions.md`. Never retitle a feat
  to dodge the sign-off.

## Step 1: Gather

Use a scratch dir unique to this run. Other skills wipe their own `/tmp` folders, and a
shared folder breaks running jobs.

```bash
D=/tmp/pr-burndown/$(date +%Y%m%d-%H%M%S); mkdir -p "$D/pr" "$D/jobs"
for n in $(gh pr list --state open --draft=false --limit 100 --json number --jq '.[].number'); do
  gh pr view "$n" --json number,title,createdAt,additions,deletions,changedFiles,mergeable,mergeStateStatus,isDraft,autoMergeRequest,labels,body,comments,statusCheckRollup,headRefName,headRefOid,baseRefName > "$D/pr/$n.json" &
done; wait
# gather:begin
set -o pipefail
{ bin/pr-triage --stuck > "$D/held.txt.tmp" && mv "$D/held.txt.tmp" "$D/held.txt"; } || : > "$D/gather.failed"
{ bin/pr-triage | awk '$2=="OPEN-THREAD" && $3=="armed,"' > "$D/stalled.txt.tmp" && mv "$D/stalled.txt.tmp" "$D/stalled.txt"; } || : > "$D/gather.failed"
# gather:end
```

The gather takes minutes. When the Bash call times out and moves to the background, wait
with Monitor on `until [ -e "$D/held.txt" ] && [ -e "$D/stalled.txt" ] || [ -e "$D/gather.failed" ]; do sleep 5; done`.
The final files appear only through `mv` after a clean run, so their existence means the
gather is done. When `$D/gather.failed` exists, stop the skill with an error that names the
failed gather. Never read a `.tmp` file.

`bin/pr-triage --stuck` lists every open non-draft PR that needs an owner or bot
step before it can merge, with every reason. It lists each PR without auto-merge,
whoever opened it. It lists an armed PR only for a blocker that waiting will not
clear: a failing or cancelled required check, a merge conflict, or an open review
thread. Pending checks and a BEHIND branch never list an armed PR. A `MASTER-RED:` brake hold never
lists one either, because waiting clears it. Step 2 routes each row.
`stalled.txt` lists the armed PRs that GitHub won't merge because a review thread
is still open.

Each Bash call is a fresh shell, so `$D` is gone after this block. Print it
(`echo "$D"`), note the path, and write that literal path into every later command and
job prompt. Every later step writes into this one `$D`, the Step 3 judgment and page too.

Read what earlier runs already did before you rank anything. An earlier run may have
the owner's pick, a finished fix job, or pictures this run needs. On 2026-12-11 a run
asked again about four PRs that a run one hour earlier had settled, and it launched a
second fix job on a PR whose first job had just landed.

```bash
D=<D>
bin/pr-burndown-read "$D" --results
. bin/lib/burndown-memory.sh
for f in "$D"/pr/*.json; do
  lines=$(jq '[.comments[] | select(.author.login == "a-jay85")]' "$f" | bm_card_lines)
  [ -z "$lines" ] || printf '#%s\n%s\n' "$(jq -r .number "$f")" "$lines"
done
```

`<D>` is the Step 1 scratch path, written in literally on the first line. `--results`
prints the newest `.result` and every `pN-*.png` picture for each open PR, across all
earlier runs. It leaves out closed PRs. The last loop
reads the comments the first block already saved in `$D/pr/N.json`, so it makes no API
calls.

Step 6 records every owner pick and complaint with `bm_post`, as a PR comment that starts
`<!-- pr-burndown-memory:v1`. The loop prints each one as `pick <sha> <text>` or
`complaint <sha> <text>`, the same lines a card's `memory:` field shows. The repo is
public, so only a comment whose author is `a-jay85` counts. The loop drops every other
author.
For each PR with a pick, a `.result`, or pictures in an earlier run's `jobs/` folder:

- A pick that is done, such as an arm that landed: make no card and launch no job.
- A pick still in progress: carry it out (Step 6). Do not ask the owner again.
- A `.result` that names the PR's live head SHA: use its pictures on the card.

Then find the newest fix job of every PR that still has a problem. Do this for a PR with a
printed result too, because a later job may have ended without writing one:

```bash
bash -c 'ls -t /tmp/pr-burndown/*/jobs/pN.{pid,rc,result} 2>/dev/null | head -n 1'
```

The folder of the file it prints holds the newest job, and that job counts as this run's job
for the PR. Ignore an older `.result`. A `pN.txt` with none of those files beside it is a
prompt that no job ran, so it does not count. Step 4 § When a round ends says whether to
launch another job. When the command prints nothing, the job files are gone or the PR never had
a job. The PR's newest `pr-burndown fix round` comment then stands for the job: it says what the
job was for and which head it started from. With no such comment, the PR has had no job.

Read PR text through the digest. Name only the PRs you need:

```bash
bin/pr-burndown-read <D> 4698 4827
```

Never print `.body` or `.comments` from `$D/pr/N.json` with `jq`. On 2026-12-16 raw PR
text and job results filled the session, and it compacted before it built a card. The
digest keeps every owner comment, an entry for every finding in a review comment, and the
newest review. It shortens long text and marks each cut. When a cut hides something the card needs, such as a manual-test row, run
`bin/pr-burndown-read <D> --full N` and filter it to that part.

## Step 2: Sort and rank

Order the PRs that need work:

1. Things GMs feel soon: a broken live feature, rule bugs, then new GM-facing `feat:`
   PRs closest to merging.
2. PRs that unblock the most other work, such as backlog items or stacked PRs.
3. Dev tooling `chore:` PRs last. Offer to batch these once the GM-facing ones are done.

A merge conflict (`DIRTY`) or an out-of-date branch (`BEHIND`) never drops a PR from
the list or moves it down. Rank it as if it were clean.

Then put each PR in one pile:

- **Fix pile.** The PR is red, conflicted, has unresolved review threads, or its last
  verdict is NOT READY. No chore needs
  an owner call. It goes to Step 4 now. Its card waits until the fix job lands, and goes
  out only if the PR then still needs the owner. When the PR already had a job, Step 4
  § When a round ends says whether to launch another. A held PR stays held, as the Rules section says. A PR with a real red check goes here even
  when it also waits on `human-signoff`. `bin/pr-triage --stuck` marks it
  `fix-first (<checks>)`. Fix it first, and send its card after.
  A NOT READY PR gets no card. Fix what the verdict names, then re-fire post-plan for a
  new verdict. An out-of-date verdict needs only the re-fire
  (Step 4 § Re-fire post-plan on a NOT READY or out-of-date verdict).
- **Owner cards.** The PR needs a decision only the owner can make. A card is one of four
  kinds: UI sign-off, manual-test boxes, design fork, or hold or close.

Find the stacked PRs before you launch any job. A PR whose `baseRefName` in
`$D/pr/N.json` is not `master` sits on top of another PR's branch:

```bash
jq -r 'select(.baseRefName != "master") | "\(.number) on \(.baseRefName)"' <D>/pr/*.json
```

A stacked PR often fixes its base PR's review findings. Before you launch a fix job on
the base PR, read the stacked PR's body and commits. When the stacked PR already fixes a
finding, the base PR's job leaves that finding alone, and the base PR's card says which
PR fixes it. Rank the base first: the stacked PR merges only after its base. On
2026-12-11 a run nearly sent a job to fix two findings on
[#4649](https://github.com/a-jay85/IBL5/pull/4649) that the PR stacked on it,
[#4697](https://github.com/a-jay85/IBL5/pull/4697), already fixed.

Before you put a review finding in a design-fork card, read the commits after the review
(`git -C <wt> log --oneline --since=<review time>`). A later commit may already have
picked a side.

### Stuck PRs

Each `held.txt` row names why the PR can't merge without a step. Route each reason:

- `human-signoff check failing`. The check holds a UI diff until the owner adds the
  `human-approved` label. When no other check is red, the PR only waits for the owner:
  give it a UI sign-off card in Step 3, and leave the check and the branch alone. When any
  other check is red, the PR goes to the fix pile first. On a Dependabot PR the failure may predate a rule change, such as the
  dev-bump exemption. Confirm no post-plan run is live on it, then run
  `gh pr update-branch N`. The new head re-runs the check under the current rules. Do this
  even when GitHub does not show `BEHIND`, which it shows only while master's protection
  is strict.
- `merge brake: master is red (lifts when master goes green)`. Waiting clears it. Give it
  no fix job and no card for this reason, and route any other reason on the row as usual.
  A `BLOCKED-CHECK` row in plain `bin/pr-triage` output names the review seat in its
  action when the status says `REVIEW-WAIT:` or `REVIEW-HOLD:`.
- Post `@dependabot recreate` only when the owner wants a fresh version bump. Do not post
  Dependabot's own rebase command. Dependabot refuses it once anyone else has pushed to
  the branch.
- `open review thread (...)`. The fix pile covers it. The job fixes each thread and
  resolves it. Where the owner defers a thread, file an issue in `a-jay85/IBL5-backlog`,
  reply "Deferred to a-jay85/IBL5-backlog#M" on the thread, and resolve it.
- `check failing` or `check cancelled`. The fix pile covers it: fix the failure or re-run
  the check.
- `could not read PR comments` or `could not read check runs`. Run the Step 1
  `--stuck` line once more. If the read still fails, list the PR in Step 7 as unread.
- `opened by <login>` on a PR without auto-merge. Follow § Unarmed PRs below.
- `post-plan held: <why>`. Post-plan left the PR unarmed for this reason. If the why is a
  review-tree move, such as
  `reviewer-arming-hold — phase7 fix loop moved the branch past the reviewed tree`, or an
  owner-asked scope note, and every check is green, give it a hold or close card with
  "arm it" as the pick. On the card, say what changed after the review: find the
  reviewed commit (`git reflog` in the worktree, matching the verdict's reviewed tree) and
  diff its own changes against the head's. Otherwise route the why like the matching
  reason above.
- `post-plan held: slim review found N important finding(s): <title>`. Read the finding in
  the verdict comment. The fix pile covers it. When the finding asks for the owner's pick,
  look for that pick first in the PR body's Owner request block, the PR comments and the
  session that block names. Only a pick you can't find makes a design-fork card.
- `post-plan held: slim review did not complete (<why>)`. The review never ran on this head.
  The verdict is out of date, so follow Step 4 § When a round ends. Make no card until a new
  verdict lands.
- `no hold reason found`. No live state or verdict explains the hold. This is a pr-triage
  bug: say so in the reply and file it to a-jay85/IBL5-backlog.

### Unarmed PRs

Do not arm a PR this run did not fix.

Some open PRs are unarmed on purpose, because the owner or a plan holds them. Every other
open unarmed PR gets one hold or close card with three choices: arm it, keep it held, or
close it. Say on the card why the PR looks unarmed (the PR body, the plan's
`auto_merge: false`, or a comment). Run the merge line below only on the owner's "arm it" answer.

```bash
gh pr merge <N> --squash --auto --match-head-commit <head sha>
```

A `manual-testing rows unresolved` reason can show on a PR whose rows are all ticked.
`pr_manual_testing_clearance` in `bin/lib/pr-armable.sh` reads GitHub's rendered HTML of
the body through `tools/postplan-harness/harness/manual_html.py`. The section runs from a
Manual Testing `<h2>` to the next top-level `<h1>` or `<h2>`. It holds on any open box, and
on a section with neither a ticked bold-led row nor the `No manual testing needed` line. Read the section before the card
says a row is open.

Tell the owner the count in each pile and name the PRs that need a card.

## Step 3: Build the card

Build the cards for owner decisions right away. Build a fix-pile PR's card once its job is
done, and only if the PR still needs the owner. Send the cards together, each with its own
options. A batched card uses the full shape below. Never shrink a card to a title and
options to fit more cards in one message. Even the shortest card carries:

- What the PR is for, in plain words a GM would follow, and who notices the change.
- What merging changes, and what a revert does and doesn't undo.
- What each option does, in words. Never point back at an earlier card ("you OK'd this
  in M1") in place of the facts.
- Each risk or open question, with the evidence for it.
- Each failing test, open comment, hold reason or check that blocks the merge or bears on
  the call, by what it does or checks, in plain words.

Read failing test names from the card's `failing-tests:` line. Never run `gh run view --log`
yourself, because the card already holds the filtered lines. Open each screenshot before you
write its `screenshots` description.

A picture goes on the card only when it shows the change working. A before and after pair
that looks the same proves nothing, so leave it off and say so. Look for better pictures in
this run's and earlier runs' `jobs/` folders (`pN-*.png`) and in the PR comments. When a
job built a demo page, link the live demo and check it loads (`curl -s -o /dev/null -w
'%{http_code}'` prints 200). Put that link where the owner looks for it: in the PR body on the Manual Testing row, on
the Decision line, and as the first line above the demo's pictures. The card then lists it
as a clickable link on its `Screenshots:` line, because the card's `visual:` field picks up
every `a-jay85.github.io/IBL5/` link in the PR body and comments. Describe it in
`screenshots` under its URL, starting `Live demo:`. Never write the link in card text: the
page shows card text unlinked and refuses a commit hash there. A still shot of a demo never
stands in for the link.
On 2026-12-11 the
[#4657](https://github.com/a-jay85/IBL5/pull/4657) card showed two identical home-page
shots, while an earlier job had already built a demo that shows the slider move. Its link
returned 404, because nobody published the gallery for that head.

Recommend no `merges: true` option while the card's
real failures are not `none`, because the script exits 2 on it.

The card carries only what bears on the call. The gritty detail stays in the PR body.
Write `does`, `undo`, `risks`, `evidence` and the options as the effect on the call, in
plain words. Leave out code, SHAs, function names and file paths. For example, write
"A CI fix changed how win% compares. It sorts the same, and it adds two tests." Don't
write "Commit 8366cb0 swaps (float) $b['pct'] <=> (float) $a['pct']".

Re-fetch the PR right before you show it with one call:

```bash
bin/pr-triage --card N
```

It prints the live state the card needs:

- **Head:** the merge state, labels, and auto-merge. The page never shows the SHA.
- **CI:** real failures, split from the gate checks that only wait on the owner
  (`human-signoff`, `needs-a-human label`, `auto-mergeable label`).
- **Review threads:** the open threads that are not outdated, each with its first line.
- **Review verdict:** the last `<!-- pr-ready-verdict -->` comment. The line reads
  `verdict: <banner> (reviewed tree <7 chars>)`. It informs the card and gates nothing.
- **Door and blast radius:** the `Merge danger:` line in the PR body.
- **Visual links:** the `a-jay85.github.io/IBL5/...` URLs from the comments and the PR body.
- **Live run and worktree:** any live post-plan label, and the PR's worktree path.

When a field prints `unknown (fetch failed)` or a line is missing, the page leaves that PR
off and names it under the table as unread. A `memory:` line fetched as unknown leaves the PR
unread too, because the page cannot tell which answers the owner already gave. A card from an
older pr-triage with no `memory:` line still renders. Never fill it from an earlier fetch. Read the
thread bodies or the full verdict only when the card needs more than the first line.

Check one more thing yourself:

- **Does it do the job where it runs?** Read the diff against how the code deploys. For
  example, a Docker-only change does nothing on prod, which deploys by `git pull` onto a
  plain server. Put it in the card's `risks` when the PR misses its own goal.

Show the cards as one page. `bin/pr-burndown-gadget` builds it from live `bin/pr-triage --card` and `bin/pr-triage --stuck` data, so the layout is the same every run. It fetches each card again as it builds the page. You write only the judgment: the plain title, your call, short notes for red cells, the card text, the options and your pick.

An armed PR counts as "will merge" only when every required check on its live head
is green or pending and no review thread is open. Read the checks with
`gh pr checks N --required`, which prints one line per required check with
pass, fail, pending or skipping. A `skipping` line counts as a pass. The card's fail
count can't tell you this, because the card counts `human-signoff` as an owner wait.

Write the judgment as JSON with one entry per PR you looked at this run, in rank order:

```json
{"version": 1, "prs": [
  {"number": 4244, "owner_call": true,
   "title": "<plain title a GM would follow>",
   "why_next": "<one line: why this PR is next>",
   "call": "<the one decision, in a few plain words>",
   "notes": {"bot_review": "<2 or 3 words>", "easy_undo": "<what can't be undone>"},
   "does": ["<GM-visible effect>", "<who notices it>"],
   "undo": "<what a revert does and doesn't undo>",
   "risks": [{"risk": "<risk or open question>", "evidence": "<the live fact behind it>"}],
   "options": [{"label": "Merge it", "does": "<what you'll do>", "merges": true},
               {"label": "Hold", "does": "<what happens then>", "merges": false}],
   "recommend": {"option": 1, "why": "<one or two lines>"},
   "media": [{"path": "<absolute path>.png or .mp4", "caption": "<what to look at>"}],
   "screenshots": {"<exact visual URL from the card>": "<what you saw in that image>"}},
  {"number": 4250, "owner_call": false}
]}
```

- Set `"ask_again": true`, with `owner_call: true` and a one-line `"ask_again_why"`, in exactly two cases: the owner asked in chat to see a PR they already answered on this commit, or Step 4 § When a round ends says to ask again after a stuck fix job. The card prints the reason after "Asking you again:". A held PR stays held. The script exits 2 on `ask_again` without a reason, and on a reason without `ask_again`.
- Set `owner_call` to true when the owner has a decision on the PR. Set it to false when
  the bot is handling the PR, such as a fix job in the fix pile.
- The page hides a PR whose verdict is NOT READY and names it under the table, because the bot fixes it first. No field turns this off.
- A merge conflict that needs the owner's call takes `owner_call: true`, `"conflict_needs_you": true` and an option for it. Leave the field out when the bot will rebase.
- With `owner_call: true`, every field above is required except `why_next`, `notes` and `risks`. The `notes` keys are `tests`, `comments`, `bot_review` and `easy_undo`, at most four words each. A note shows only on a red or risky cell.
- Every option carries `merges`: true when choosing it merges the PR or arms auto-merge, false otherwise. A missing or non-boolean `merges` exits 2. The script refuses to recommend a `merges: true` option while the card's real failures are not `none`. It also refuses one on a behavior PR whose outcome is broken, could-not-check, stale, missing, garbled, unreadable or absent. A UI PR that only waits on `human-signoff` has no real failures, so it passes.
- With `owner_call: true`, `screenshots` has one entry per visual link on the card. Key each entry by the exact URL and write one line saying what you saw after you opened that image. A card with no visual links takes no `screenshots`. The script refuses a missing description and a URL the card does not hold. It shows a direct `.png` link as an image with its description below it. A gallery link stays a link. When the card has `media`, every CI screenshot stays a link.
- A PR that waits on `human-signoff` needs `media`, or the script exits 2. The owner can't judge a visual change from words. Start the PR's site with `bin/wt-stack start <slug>`, take the shots with Playwright, and stop the site after. When the change shows on no page, such as a Discord bot change, give `no_picture` in place of `media`: one line saying why there is nothing to see. The script refuses it when the card has visual links.
  - Show today and the new version in one picture, one above the other, with each labeled. Crop it to the part that changed, because the page is about 700 pixels wide. The script refuses a picture over 1500 pixels on a side.
  - For a hover, put the mouse on the element before the shot.
  - For anything that moves, such as loading, an animation or a popup, make a side-by-side video. Use the same slow network for both sides. Playwright's own recording skips the blank start, so save the `Page.startScreencast` frames with their times and join them with `ffmpeg`.
  - Look at each file before you write its caption. When the numbers you measure disagree with the PR body, put the measured ones on the card.
- Write no hold codes such as "(7)". The script refuses them and strips any SHA.

Run `bin/pr-burndown-gadget --judgment=FILE --out=FILE` in one block:

```bash
D=<D>
cat > "$D/judgment.json" <<'JSON'
<the judgment JSON>
JSON
bin/pr-burndown-gadget \
  --judgment="$D/judgment.json" --out="$D/scoreboard.html"
```

`<D>` is the Step 1 scratch path, written in literally on the first line.

It prints `wrote <path> shown=K hidden=H fetch_failed=F`. Exit 2 means the judgment broke a rule, and the message names the field. Fix that field and run it again. Show the file with the `html_render` tool (load it with ToolSearch). When `html_render` is not available, run the same command with `--format=markdown --out=<D>/scoreboard.md` and paste the file into your reply. The markdown table has the same columns.

The page has one row per PR that needs the owner. Each status cell holds one of four icons: ✅ fine, ⏳ running or waiting, ❌ broken, 🚨 risky. A ✅ or ⏳ cell holds the icon alone, except the bot review cell on a UI diff. That cell shows ⏳ and "READY on code only. Nobody has looked at the page yet", because a green check says nothing about the page. The script shows that note on a READY verdict when `human-signoff` failed or the PR is held for UI sign-off. The card's `ui-verdict:` line says why the check failed, so read that line. A `vr-missing` verdict means E2E has not posted screenshots for the head yet, and the script shows no note. Treat that as a fix: wait for E2E or re-run it, then build the card again. Do not ask the owner to sign off on it. A ❌ or 🚨 cell adds two or three red words. Easy undo is ✅ for a two-way door and 🚨 for a one-way door. A PR with a field that fetched as `unknown (fetch failed)`, or with a line missing, gets no row and no card. A line under the table names each one as unread. Rows with `owner_call: false` are hidden, and one line under the table counts them. A held PR missing from the judgment still gets a row, unless its verdict is NOT READY. Its screenshots show only as plain links marked "(not described)". A branch that is only behind master shows nothing. A real conflict that needs your call shows "Conflicts with master" in red in Your call.

Each row has a "more" link that opens its full card. A card asked again shows "Asking you again:" and the reason from `ask_again_why`. The card shows why the PR is next, what it does, any screenshot links, what undo means (with the merge danger when the door isn't two-way), each risk with its evidence, a "Waiting on you" list, a "Waiting on the bot" list, the numbered options and your 💡 pick. The two lists name only what must change before the PR can merge, each thing once. The script sorts each live field and hold reason onto one list, and a hold reason it has no rule for goes to "Waiting on you". Failing checks, open comments, a running bot and a missing review wait on the bot. A READY review and the auto-merge state never print there. "Waiting on you" always prints, and says "Just your pick below. Nothing else blocks it." when both lists are empty. "Waiting on the bot" prints only when it has an item. The card has the full shape the bullets at the top of this step ask for, so each card stands alone.

Your reply carries only what the page does not show: the one-line status, any fetch failure the script printed, and the line "Answer with one line per PR, like `4244: 1`." Each answer names its PR, so one message can answer several cards. When the owner writes `N: k`, act on option k for PR N. When N is not on the page or k is not one of its options, ask again about that PR alone. A PR on the page with no answer stays open for the next run.

Before you recommend an option, read the plan's Architectural trade-offs and "Must
preserve" sections (`ls ~/claude-plans/<branch>.md`). If the plan already rejected the
approach an option takes, say so on that option and don't recommend it.

The script picks every icon from the live card data by fixed rules. You never pick an icon or write one into the judgment.

A branch that is only behind master shows nothing on the page, and it is not a hold reason. If the PR shows `BEHIND`, the merge line updates it once the PR is armed. The fix job rebases a `DIRTY` PR. Neither state makes a "fix conflicts first" option or a recommendation to wait. When the clash is with another PR in this run, add a `risks` entry saying this PR rebases after that one merges. The one exception is a conflict that needs the owner's call to resolve, such as two PRs that change the same rule in opposite ways. Set `conflict_needs_you` and put the call in the options.

Start every reply with a one-line status of each background job that has moved since the
last card. Use these icons there: ✅ done or armed, ⏳ running, ❌ blocked.

## Step 4: Run the fix job

Every PR in the fix pile gets one fix job. A fix job is one plain Claude session per PR,
headless from the PR's worktree (Step 6 launches it) or in-session. It does these in
order:

1. Rebase on `origin/master`.
2. Fix the review findings and CI failures. For a review thread, also fix every site its
   "other instances" line names.
3. Run the checks for the touched files.
4. Commit and push to the PR branch.
5. Resolve the threads it fixed.
6. Arm the PR with the merge line under "Unarmed PRs" above. The job
   leaves a NOT READY PR and an "Owner decides" PR (§ Hold and ask-first rules) unarmed.

The job never fires post-plan, never waits on a post-plan verdict and never opens an
interactive repair run.

### Re-fire post-plan on a NOT READY or out-of-date verdict

The fix changes the code, but the old verdict stays until post-plan runs again. A verdict is
out of date when one of these is true:

- The card's `verdict:` line ends in `N newer commits`. A fix job's own commits count. A rebase
  alone adds none.
- It says NOT READY, and every check, thread and finding it names is now green, resolved or
  fixed.
- Post-plan held the PR because the slim review did not complete.
- The PR has no verdict, and a fix job ran on it or its last post-plan run died.

The page hides a PR with newer commits until the review covers them. `bin/pr-cycle-tick` won't
fire the re-review: it skips a PR whose checks are green. The Step 6 waiter fires it when the
job's result starts with `pass:` and the PR head moved.

This session fires it by hand when § When a round ends says to. That turns on live state only.
It does not matter whether a job ran, or whether the last waiter fired, skipped or died.

First find out whether the last post-plan run died. A refused run and a run whose slim review did
not complete count as died. Read the waiter log (`wN.out`), the newest
`/tmp/post-plan-now-<slug>-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]-*.log`
and the PR's newest failure comment. `<slug>` is the branch name with each `/` written as `-`. The
date and time digits keep a `<branch>-followup` log out. When it died, deal with what stopped it,
or the next run dies the same way:

- The log says `RESULT: post-plan PAUSED`. The run resumes on its own, so it counts as live.
  Wait for it.
- The cause is in the PR, such as a pre-fire check that fails on its code. That is a problem, so
  launch a round with it as a chore.
- The cause is outside the PR, such as Docker being down. Clear it, then fire. When you can't
  clear it, don't fire. Name the PR in the reply with the cause and what would clear it.
- Nothing shows the cause. Fire once more. When the PR already has two failure comments on this
  head with no cause, don't fire. Name the PR in the reply.

Then apply the hold and ask-first rules below, do the Step 6 live-run check, and fire:

```bash
(cd <abs worktree path> && bin/post-plan-now --auto --allow-test-only)
```

`--allow-test-only` keeps the command from refusing a PR that only touches tests.

#### Hold and ask-first rules

A READY verdict can arm the PR. Post-plan treats a plan's `auto_merge: false` and a one-way
door as advisory notes, so neither stops the arm. Check these rules before you launch a fix job
and before you fire by hand. Read each fact yourself, even when a waiter's DM says it could not.

Launch with the waiter, or fire, without asking only when you read all four facts and each one
is clean:

1. **No hold.** No PR comment and no line in the PR body asks to hold the merge. Step 6 records
   an owner's hold as a PR comment, and the waiter reads no comments.
2. **No open owner decision.** Nothing the Rules section gives to the owner still waits, and the
   last job was not a "Come back" job the owner has yet to look at. A design fork that ended a
   job `blocked:` is open until the owner picks. A pick is open until it is carried out. A UI
   sign-off alone does not count, because `human-signoff` holds that merge. A PR does not count
   just because it is unarmed.
3. **Plan.** You read the PR's plan and its frontmatter has no `auto_merge: false`. The plan is
   `~/claude-plans/<branch>.md`, or the highest-numbered `<branch>-N.md`. A PR with no plan file
   fails this fact, and so does a plan that only matches under another name.
4. **Door.** The PR body has exactly one `Merge danger:` line. It parses, says `Door: two-way`
   and has no `Self-governing: yes`. A missing, second or garbled line fails this fact.

Every other PR takes one of two paths:

- **Held.** Fact 1 found a request to hold. Launch nothing and fire nothing. Name the PR in the
  reply as held by the owner.
- **Owner decides.** This is every PR that is neither clean nor held. A fact you could not read
  puts the PR here, and so does a state these rules do not name. Build its fix job with
  `--end not-ready`, so the job does not arm it. Read two live states on the head you see now:
  `gh pr view N --json autoMergeRequest --jq '.autoMergeRequest != null'` and
  `gh api 'repos/a-jay85/IBL5/commits/<head SHA>/status' --jq '[.statuses[] | select(.context == "human-signoff") | .state][0] // "missing"'`.

For an "Owner decides" PR, the first row that matches wins:

| State | Before a fix job | Before a re-fire by hand |
|---|---|---|
| Fact 1 could not be read, or fact 2 is not clean | Launch without a waiter, and apply these rules again once the job lands | Ask |
| Auto-merge is `true`, or `human-signoff` is `failure` | Launch with the waiter | Fire |
| `human-signoff` is `pending` or `missing` | Launch with the waiter | Read again for up to 30 minutes, then ask if it has not changed |
| Anything else, such as `success`, `error` or a failed read | Launch without a waiter, and apply these rules again once the job lands | Ask |

The waiter checks facts 3 and 4 and both live states again after the job's push. It cannot see
facts 1 and 2, so the first row starts no waiter. The reply says the waiter decides and promises
no fire.

To ask, name the PR in the reply without a card. Say what is open or what you could not read, and
that a re-review may merge the PR. Ask whether to fire. Don't fire until the owner says yes in
chat. That yes still counts when the run it started dies. When the owner answers the open
decision instead, carry that answer out. A late /pr-review can arm the PR too. Don't make the
PR a draft to hold it: /pr-review skips a draft, and its tail then writes a clean done marker,
so the review never runs.

### Rebase only what the merge line can't fix

A PR that shows `BEHIND` needs no hand rebase; the merge line updates it after it is armed.
GitHub shows `BEHIND` only while master's protection is strict. Master then takes a PR only
when it is up to date, so hand rebases of several PRs at once waste CI runs. On every master push,
`.github/workflows/update-behind-prs.yml` (`bin/merge-line-watch` locally) asks
`bin/merge-line-select` for the oldest armed PR with no conflict and no red required
check, and updates only that one (ADR-0081).

- **`BEHIND` with no conflict, and nothing to fix.** Don't rebase it.
- **`DIRTY`.** Rebase it in the job. The merge line skips conflicted PRs, so nothing else
  will.
- **Two PRs that clash with each other.** Fix and arm the higher-ranked one first. Hold
  the other's rebase until the first merges, then launch its job.
- **Arm order.** The merge line goes by the time each PR was armed, oldest first, with
  `hotfix` PRs ahead. Arm in the Step 2 rank order, so they merge in that order.

### When a round ends

There is no limit on fix rounds, and the owner is never asked whether to run another one. The
owner settled that on 2026-12-22: the answer is always yes. A round is one fix job with its
re-fire. The re-fire has its own hold and ask-first rules (§ Hold and ask-first rules).

When a job has ended, or the verdict is out of date with no job run, read the PR live and take the
first row that matches. The first word of the `.result` does not matter: a job can pass and push,
and then a check fails in CI on the new head.

| Live state | Next step |
|---|---|
| You could not read the checks, threads, verdict or live runs | Launch nothing and fire nothing. Name the PR in the reply as unread. The next run tries again |
| A job, a waiter or a post-plan run is live | Wait for it to end, then read this table again |
| The owner holds the PR | Launch nothing and fire nothing. It stays held |
| A problem is left that a new round may work on | Launch the next round |
| A problem is left, every one needs the owner or has a stuck job, and the verdict is out of date | Get a current verdict first, because a card needs one. § Hold and ask-first rules says whether to fire or ask. After a fire, read this table again |
| A problem is left, and every one needs the owner or has a stuck job | Tell the owner, as the end of this section says |
| No problem is left, and the verdict is out of date | The same: § Hold and ask-first rules says whether to fire or ask |
| No problem is left, and the verdict covers the head | No job and no re-fire. Step 2 routes whatever still holds the merge |

Both re-fire rows start with the died-run check in § Re-fire post-plan on a NOT READY or
out-of-date verdict. An owner decision with no answer yet, or a pick not carried out, always means
ask. That question is then the one next step, and it covers telling the owner. When the died-run
check stops the fire, name the PR in the reply as that check says.

`launchctl list | grep 'com.ibl5.pr-refire-N$'` finds a live waiter. Step 6 has the check for a
live post-plan run.

A problem is one of these:

- A failed check. One that is still running is not a problem yet, and it does not delay a
  re-fire: `All checks settled` stays pending until the re-review ends. `human-signoff` does not
  count, because it waits on the owner.
- A merge conflict with master.
- An open review thread.
- An important finding in the newest review that no later commit fixed.
- A NOT READY verdict that is not out of date.
- An owner's pick that is not carried out yet.
- Something in the PR that made its last post-plan run die.

A nit or an out-of-date verdict alone is not a problem. A new round may work on a problem unless
it needs a decision the Rules section gives to the owner, such as a design fork, or a job got
stuck on it and the stuck-job rules below allow no relaunch. Leave those problems out of the new
round's chores.

A job is stuck when all three of these are true:

1. It ended. `pN.rc` is not empty, the pid in `pN.pid` is gone, or its files are gone.
2. A problem it was sent to fix is still there. Read that live.
3. The PR's own change is the same now as before the job started.

The head SHA cannot answer the third test, because a rebase makes a new SHA with the same
change. Compare the change itself. Run this from the main checkout. `<pre SHA>` is the head from
before the job, which Step 6 saves in `pN.pre-sha`. When that file is missing, use the head in the
newest `pr-burndown fix round` comment. With neither, treat the job as stuck. A short SHA works:

```bash
git fetch -q origin master || exit 1
f="$(mktemp)" || exit 1
for s in <pre SHA> <live head SHA>; do
  full="$(gh api "repos/a-jay85/IBL5/commits/$s" --jq .sha)" || exit 1
  git fetch -q origin "$full" || exit 1
  git diff -U0 --full-index "origin/master...$full" > "$f" || exit 1
  git patch-id --verbatim < "$f" | cut -d' ' -f1
done
rm -f "$f"
```

Two equal ids mean the change is the same. Two different ids mean someone changed the PR, so
the job is not stuck. Fewer than two ids means a read failed or a PR has an empty diff, so
look at the diff before you decide. Use `origin/master` for a stacked PR too, because the fix job
always rebases onto it. Against the PR's own base branch, a rebase alone gives two different
ids. When the base PR merged during the job, the ids also differ. That costs one extra round.
Keep `-U0` and `--verbatim`. Without them an edit on master near the PR's lines looks like a
change to the PR, and a fix that only changes spaces looks like no change.

After a stuck job, do not launch the same chores again, because the next job would stop at the
same place. Find what stopped it, which is the blocker. Launch a new round only when one of these
is true:

- The blocker cleared. For example, master is fixed, or the live post-plan run ended.
- The new chores deal with the blocker itself, and no earlier round sent to deal with it ended
  stuck on it.
- The PR has another problem that the job was not sent to fix.

So each blocker gets one round of its own. When that round also ends stuck on it, no job can clear
it, and you tell the owner as below. Rounds that change the PR have no limit. Name the blocker in
`--covers`. The job's fix-round comment then tells a later run that the blocker had its round.

- **Rebase conflict.** The job stops in the rebase, before it reads any chore. Pass `--conflicts`
  with each conflicted file and how to resolve it. The `.result` names the files. When the next
  job stops on one of those files again, that is the same blocker. A conflict only in other files
  is a new one, so pass the old notes and the new ones together.
- **No blocker named.** The job crashed, ran out of time, or ended `pass:` with the problem still
  there. Look before you launch, because a launch into the same `$D` overwrites the log. Read
  `pN.log` and `pN.rc` (142 means the job ran out of time). When they say nothing or are gone, read
  the PR's newest comments and the worktree's `git status` and `git log` to see how far the job got.
  For a job that ran out of time, split the chores and start from the work it left. When nothing
  shows what stopped it, make finding that out the first chore. Two jobs in a row that stop with
  nothing to show why have the same blocker.

When no new round can start, tell the owner once per blocker:

- The blocker is a decision the Rules section gives to the owner, or the job could not carry
  out an answer the owner already gave. Send the card. When the owner already answered a card
  for this same change, set `ask_again` and put the blocker in `ask_again_why`. A rebase since
  that answer does not matter. When the owner already answered a card that showed this blocker,
  carry out that answer.
- Any other blocker. Make no card. Name the PR in the reply with the blocker and what would
  clear it.

A PR that is NOT READY or still has an out-of-date verdict never gets a card, so name it in the
reply with its blocker in both cases.

Each fix job posts a `pr-burndown fix round` comment when it starts. Count them before you
write the chores:
`gh pr view N --json comments --jq '[.comments[] | select(.authorAssociation == "OWNER") | .body | select(startswith("pr-burndown fix round"))] | length'`.
From the third round on, list what each earlier round fixed and what came back in the chores,
and tell the job to fix the shared cause of those findings.

### Fix a shared CI failure once

One master change can turn the same required check red on several PRs at once. On
2026-12-06 one change to `bin/run-shell-harnesses` failed the plan-check mutation rows on 6
open PRs, and six fix jobs would each have found the same cause. Group the red PRs first.

Read a grouping key for each PR in the fix pile that has a failed check. Run this from the
main checkout in one block. Write the run's `D` path in place of `<D>` and the PR numbers in place of `<PR numbers>`:

```bash
D="<D>"
: > "$D/jobs/ci-keys.tsv"
for n in <PR numbers>; do
  k=$(bin/pr-ci-key "$n") && printf '%s\t%s\n' "$n" "$k" >> "$D/jobs/ci-keys.tsv"
done
cut -f2- "$D/jobs/ci-keys.tsv" | sort | uniq -c | sort -rn
```

`bin/pr-ci-key --help` says how it builds the key. A PR whose call exits 1 has no key and
gets its own job.

A key taken from the line before the error can be a line that passed. Before you group on a
key that names no failure, read one red log in the group. When the line is not the failure,
treat each PR in it as a group of 1.

- **Group of 1.** Its own fix job, as above.
- **Group of 2 or more.** Launch one job, on the group's highest-ranked PR (the lead). Its
  chores name the shared cause and the sibling PRs and say: "Fix the cause in one commit
  that changes only what the cause needs, with nothing specific to this PR. Add the line
  `fix-commit: <full sha as pushed>` to the .result." Queue each sibling in
  `$D/jobs/queue.txt` as `<sibling> after p<lead>`. The lead job never touches a sibling's
  worktree, so it starts one stack at most.
- **Lead fixed it.** Its `.result` landed with a `fix-commit:` line and names no blocker.
  Launch one job per sibling under the Docker cap. After the rebase, its chores say: "Run
  `git cherry-pick <fix-commit sha>`. If it conflicts, run `git cherry-pick --abort`, write
  `blocked: cherry-pick conflict on <sha>` to the .result, and stop. Then run the check that
  was red. If it still fails, this PR has its own cause: find and fix it. When the picked
  commit has nothing to do with that cause, drop it with `git revert --no-edit <picked sha>`
  before you push." Two causes can print one key, so this re-run is what proves the shared
  fix applies. Each sibling job is an ordinary fix job and still arms its own PR, with the same exceptions as step 6 of the job.
- **Lead did not fix it.** It ended with no `.result`, or its `.result` has no `fix-commit:`
  line or names a blocker. If it says the check also fails on master, hold the siblings and
  report the lead as § When a round ends says. Say that the fix belongs on master and name the siblings that wait on it.
  Launch the lead and the siblings again once master is fixed. Otherwise launch each
  sibling's own fix job. § When a round ends decides whether the lead gets a new round.

Each job is a headless session (Sonnet with one Opus retry for a `--simple` job, otherwise
Opus) with its own worktree stack, and too many stacks starve
Docker of memory. Read the Docker memory cap first:
`docker info --format '{{.MemTotal}}' | awk '{print int($1/1e9)}'` prints it in GB.
Under 9 GB, run at most 4 jobs at once. From 9 GB, run at most 6. From 13 GB, run at
most 8. Docker reports a little less than its setting, so a 14 GB setting prints 14 and
a 6 GB setting prints 6. A busy stack (PHPUnit or a browser check) uses about 1 to 2
GB, and the main stack holds about 1 GB. Queue the rest in `$D/jobs/queue.txt` and start
the next when a job ends, with or without a `.result`.

Run a read-only chore yourself when it is one command, such as a replay script or a query
the review asks for. Post its output as a PR comment. A job costs a whole session.

Never invent an owner pick for a fix job. If a chore needs a judgment the plan does not
settle, the job stops and comments, and the PR becomes a design-fork card.

## Step 5: Help the owner look

When the decision needs eyes:

- **Files only a helper needs:** when a helper will take the pictures or run the flow, give
  it the file paths and let it read them. Don't open a test, a fixture or a helper script
  here first. Find the path with `git diff --name-only` or `grep -l`.
- **Live page:** bring up the PR worktree stack with `bin/wt-stack start <slug> --seed`, take the screenshot, then run `bin/wt-stack stop <slug>` before the next step. Drop
  `--seed` for prod data only when `.env` has the `REMOTE_*` credentials. Open
  `http://<slug>.localhost/ibl5/...` with the `preview_*` tools and embed the screenshot.
  For before and after, swap the old CSS value in with `preview_evaluate` and shoot again.
  If the page 502s while php returns 200, restart `ibl5-traefik`. If the DB is behind,
  run the migrations in the worktree.
- **Design choices:** have a background agent build a self-contained HTML gallery of
  options using real data (for example team colors from `ibl_team_info`). Save it under
  `~/claude-plans/_reports/` and show it with `html_render`. Name a pick and a runner-up.
- **Slow previews:** many worktree stacks starve Docker of memory and freeze the preview.
  Count running stacks with `docker ps`. Offer to stop stacks no job is using.
- **Try the flow yourself first.** Before you send the owner to try a flow, run it on that
  stack. If it can't work there, because the stack lacks credentials (Google OAuth keys, a
  mail or payment provider) or prod-only data, say so on the card. Name where it can run
  and what the owner must set up first.

## Step 6: Carry out the pick

Sub-agents cannot push. Run each fix job, and each owner pick that changes code, as a
headless session. You write only the chores. `bin/pr-fix-job-prompt` adds every fixed
rule (the live-run check, the rebase, the checks, the result grammar) from
`.claude/skills/pr-burndown/fix-job-template.txt`.

Write the chores to `$D/jobs/pN.chores.txt` with the Write tool, with `$D` and `pN` as
literal values. Name each finding, CI failure and snapshot to regenerate. Give each
missing test its matrix row and the mutation it must catch. A bug fix gets a test that
fails without it. A chore states the file, the exact change and the check that proves it
when you know them. Then build the prompt from the main checkout (`<main checkout>` is
defined below):

```bash
<main checkout>/bin/pr-fix-job-prompt N --dir <D>/jobs --covers "<plain words>" \
  --chores <D>/jobs/pN.chores.txt --end arm|not-ready|look \
  [--conflicts "<file>: <how to resolve it>; ..."] [--tests "<extra tests>"] [--plan <file>] [--simple]
```

`--end` picks step 7. `arm` resolves the fixed threads and runs the merge line from
"Unarmed PRs". `not-ready` resolves them and does not arm. Use it for a NOT READY PR and for an "Owner decides" PR (Step 4 § Hold and ask-first rules). `look` saves before and after
screenshots at 1280 and 390 to `$D/jobs/pN-*.png` and does not arm. The script reads the
branch, worktree and plan itself. Pass `--plan` when the plan's name differs from the
branch. It writes `$D/jobs/pN.txt` and prints its size. Exit 2 means it refused and wrote
nothing (a closed PR, bad chores or arguments). Exit 7 means `pN.pid` names a live job.

### Which tier: `--simple` or Opus

Pass `--simple` only when all of these hold:

- The cause is known and each chore names the exact change.
- A check run in the worktree proves each chore. No failure is CI-only.
- No design choice or owner call is open.
- No merge conflict is expected beyond a keep-both.

Everything else runs on Opus: round 2 or later of any PR, a failure with an unknown cause, and
jsb-native engine work. A `--simple` job runs Sonnet first and does not wait on CI. When
Sonnet's `.result` does not start `pass:`, the same job reruns once on Opus in the same
round. The waiter sees only the final result. Two blocks get no retry: `blocked: post-plan
run live` and `blocked: rebase conflict with master`, each followed by the
head SHA. Each simple job appends its outcome to
`~/Library/Logs/com.ibl5.pr-refire/prep-outcomes.tsv`.

Launch it detached from the PR's worktree. The first call reads the head SHA, starts the job,
and prints the SHA. It saves the SHA in `pN.pre-sha` only after the launch worked, because a
refused launch leaves the last job's files in place. When it cannot read the SHA, it launches
nothing:

```bash
(
  cd <abs worktree path> || exit 1
  pre=<D>/jobs/pN.pre-sha
  gh pr view N --json headRefOid --jq .headRefOid > "$pre.new"
  if ! grep -qxE '[0-9a-f]{40}' "$pre.new"; then
    rm -f "$pre.new"; echo "cannot read the head of #N; nothing launched" >&2; exit 1
  fi
  <main checkout>/bin/pr-refire-after-job N --launch <D>/jobs/pN.txt
  rc=$?
  if [ "$rc" -ne 0 ]; then rm -f "$pre.new"; exit "$rc"; fi
  mv -f "$pre.new" "$pre" && cat "$pre"
)
```

Exit 7 means a job or another run's launch lock already holds #N. Start nothing, skip #N this run, and copy the holder line from stderr into the status line. After exit 0, start the waiter with the pid the job wrote to `pN.pid`:

```bash
(cd <abs worktree path> && <main checkout>/bin/pr-refire-after-job N --pid <pid in pN.pid> \
  --result <D>/jobs/pN.result --pre-sha <SHA in pN.pre-sha> \
  --wt <abs worktree path>)
```

Skip the second call when Step 4 says to launch without a waiter, and on a "Come back"
job: the waiter's re-fire could arm a PR the owner asked to see again first.

`<main checkout>` is the first path `git worktree list` prints. Call its copy of the
script: a PR branch cut before the launcher returned has no copy of its own.

Both run as launchd jobs, so closing this session or leaving it idle does not stop them.
The job logs to `pN.log` and writes its exit code to `pN.rc`. The waiter prints its own
log path. When the job ends with a result that starts `pass:`, the waiter runs
`bin/post-plan-now --auto --allow-test-only` on the PR for a fresh verdict. On any other
result, or none, it DMs the owner and fires nothing. It does the same when the head did not
move, or when the owner decides the merge: the plan says `auto_merge: false`, or the PR's Merge danger line says
`Door: one-way` or `Self-governing: yes`. A plan or PR body it cannot read counts as a
skip. Two live states override each of those skips and fire: the PR has auto-merge on, or
`human-signoff` ends `failure` on the new head after the waiter waits up to 30 minutes for
it to settle. A failed read counts as neither. It fires nothing and sends no DM when a
post-plan run is already live, because that run DMs at its end. The waiter never arms or
labels a PR. When it fires nothing, or the run it fired dies, Step 4 § When a round ends gives
the next step. Exit 7 means a job or waiter for the PR is still live. Exit 8 means one
started or ended in the last five minutes. Retry neither at once.

Then:

- Call `link_pull_request` with the PR URL.
- Record every answer before you act on it, so the next run sees it. Take the SHA of the card the owner answered on. `bin/pr-burndown-gadget` writes it to `heads.json` beside the page, in the gadget block's dir. The Step 1 dump can be older, because the gadget fetches each card again, and a fix-pile PR gets its card only after its fix job pushed. A live read can be newer, because a fix job may push after the page was built. Either one would record a commit the owner never saw. For a pick, set `PR`, `K` (the option number) and `J` (the gadget block's dir), with `MAIN` as the main checkout:

```bash
n="${PR:?set PR to the PR number}"; k="${K:?set K to the option number}"
j="${J:?set J to the gadget block dir}"
. "${MAIN:?set MAIN to the main checkout}/bin/lib/burndown-memory.sh"
short=$(jq -r --arg n "$n" '.[$n] // empty' "$j/heads.json")
sha=""
if [ -n "$short" ]; then sha=$(gh api "repos/a-jay85/IBL5/commits/$short" --jq .sha) || sha=""; fi
text=$(jq -r --argjson n "$n" --argjson k "$k" '.prs[] | select(.number == $n) | .options[$k - 1] // empty | "\(.label): \(.does)"' "$j/judgment.json")
if [ -z "$sha" ] || [ "${sha:0:${#short}}" != "$short" ]; then echo "no card head for #$n in $j/heads.json; nothing recorded" >&2
elif [ -z "$text" ]; then echo "no option $k for #$n in $j/judgment.json; nothing recorded" >&2
else bm_post "$n" pick "$sha" "$text"; fi
```

- For a complaint or a hold reason, record the owner's own words. Set `J` the same way:

```bash
n="${PR:?set PR to the PR number}"; j="${J:?set J to the gadget block dir}"
. "${MAIN:?set MAIN to the main checkout}/bin/lib/burndown-memory.sh"
short=$(jq -r --arg n "$n" '.[$n] // empty' "$j/heads.json")
sha=""
if [ -n "$short" ]; then sha=$(gh api "repos/a-jay85/IBL5/commits/$short" --jq .sha) || sha=""; fi
text=$(cat <<'OWNER'
the owner's words, as typed
OWNER
)
if [ -z "$sha" ] || [ "${sha:0:${#short}}" != "$short" ]; then echo "no card head for #$n in $j/heads.json; nothing recorded" >&2
else bm_post "$n" complaint "$sha" "$text"; fi
```

- The finished `.result` file is the completion signal. A job that ended without one still
  writes `pN.rc` or leaves a dead pid in `pN.pid`. Never poll on the main thread.
- Bring up the next card right away.
- Before any git operation in a PR's worktree, check for a live run:
  `launchctl list | grep -E 'com\.ibl5\.(postplan-now-<branch>-[0-9]{8}-[0-9]{6}-|post-plan-fleet-<N>$)'`.
  Use the flattened branch slug for `<branch>`: `printf '%s' "<branch>" | tr -cs 'A-Za-z0-9._-' '-'`.
  If one is listed, don't touch the worktree. Wait for it to end.

When a `.result` lands, read it and report it in one line at the top of the next reply. If
the owner's request changes a PR that other PRs copy (for example a shared style used by
four hub PRs), make the change once in its own commit and copy that commit to the others.

### Follow-ups: keep this session asleep

A Monitor here wakes this session with its whole context: every PR dump, the plan
excerpts, this skill. Inside the one-hour cache window a wake is cheap. After it, a wake
pays full price for everything. So hand each job's follow-up to the cheapest carrier that
can do it, and stop any watcher this session started (`TaskStop`).

- A NOT READY PR, or a READY one this run pushed to: its waiter re-fires post-plan when the job passes (Step 4). After a job without a waiter, Step 4 § When a round ends gives the next step.
- **No follow-up.** The default once the `.result` has landed. The fix job arms the PR
  itself, with the exceptions Step 4 names, and the required checks decide the merge. A job with no `.result` yet needs nothing from
  this session when its waiter runs and `~/claude-plans/<branch>.md` exists: the waiter re-fires
  post-plan when the job passes. With no plan file the waiter DMs the owner and fires nothing,
  unless the PR has auto-merge on or `human-signoff` ends `failure`. After that DM,
  Step 4 § When a round ends gives the next step.
- **A step after another PR merges.** Schedule a one-shot CronCreate (or `schedule_task`)
  task that checks the merge and acts once. `~/.claude/hooks/wait-guard.py` blocks a
  Monitor or background Bash wait on a `$D/jobs/` file. The Bash guard hook
  (`~/.claude/hooks/bash-guard.sh`) denies a typed `launchctl submit` unless the submitted
  program is a repo `bin/` helper. Never launch a new T3 thread for a follow-up. The owner
  turned that off on 2026-11-23.
- **This session.** Use it only while the owner is still answering cards and the job will
  land inside the hour.
- **A check that comes back to this session.** Run `date` and set the check for at most 50
  minutes from now. The cache lasts one hour from this session's last request, so 50 minutes
  leaves room for a late start. When the work needs longer than that, still book 50 minutes.
  If it is not done at that check, move the same task another 50 minutes out and end the
  turn. Put this limit in the task's prompt, because the prompt may be all a later wake
  reads. Book one task that covers every PR still waiting.

### Adding the human-approved label

Before you offer "add the human-approved label" for a failing `human-signoff`,
check that the label would stick. The workflow removes the label when the PR diff
changes, when it finds no recorded approval fingerprint, or when it cannot compute
or read one. Each time it posts a bot comment that starts
`<!-- hs-approved-diff: revoked -->`. List the PR's fingerprint comments, oldest first:

```bash
gh api repos/a-jay85/IBL5/issues/N/comments --paginate \
  --jq '.[] | select(.user.login == "github-actions[bot]")
    | select(.body | startswith("<!-- hs-approved-diff"))
    | .created_at + " " + (.body | split("\n")[0:2] | join(" "))'
```

A revoke line says why the workflow removed the label. Route on the last line:

- A record line, or an empty list: offer the label.
- A revoke that says `the PR diff changed after the label was applied`: offer the
  label. The owner reviews the new diff before you add it again.
- A revoke with any other reason, such as `no recorded approval fingerprint`: the
  label did not stick. Leave it out of the options, make the PR a design-fork or hold
  card, and quote the revoke line.

After the owner has you add it, run the list again. The label stuck only when the
newest line is a record.

## Step 7: Wrap up

When the owner stops or the list ends, list:

- PRs merged, and armed PRs that will merge. Run `gh pr checks N --required` on
  each armed PR. It will merge only when every required check passes or is pending and no review thread is open.
- Armed PRs that are blocked. Name each failing required check in plain words,
  for example "the owner sign-off check (`human-signoff`) failed". An armed PR with
  an open review thread is blocked too, so list it with its open threads. Re-run
  the `stalled.txt` line from Step 1 and list every PR it prints, including ones
  this run never touched.
- PRs fixed and armed with no owner call
- PRs still running, with their `.result` and waiter log paths. They run under launchd,
  so closing this session does not stop them. The owner gets a DM for each one that
  ends without a re-fire.
- PRs whose last job got stuck, each with its blocker and what would clear it
- PRs waiting on the owner, and the decision each needs
- PRs held, and why
