---
description: The fourteen site actions the league owner says matter most, each with the E2E test that proves it works. A unit test fails when a named test disappears.
last_verified: 2027-01-02
---

# Critical Site Actions

The league owner owns this list. Agents must not add or drop an action without asking the owner.

Each row names one E2E test that proves part of an action. An action may have several rows. `tests/ts-unit/critical-site-actions.test.ts` reads this table. It fails when a spec file is missing, or when a title is missing, skipped or commented out in its spec.

Spec paths are relative to `tests/e2e/`. If you rename or remove a listed test, update its row in the same change.

| Action | What must work | Spec | Test title |
|---|---|---|---|
| Site updater (updateAllTheThings) | A Preseason press saves a preseason player snapshot and no season line. | flows/updater-preseason-heat-snapshot.spec.ts | `Preseason press saves a preseason row and no season line` |
| Site updater (updateAllTheThings) | A Regular Season press saves a mid-season player snapshot. | flows/updater-preseason-heat-snapshot.spec.ts | `Regular Season press saves a mid-season row` |
| Site updater (updateAllTheThings) | The stat leader import saves each full player name once, also on a second press. | flows/updater-stat-leaders.spec.ts | `saves the full player name once per spot, also on a second press` |
| Site updater (updateAllTheThings) | A next-season save advances the season and phase, and the next press finds the same save. | flows/updater-season-rollover.spec.ts | `a next-season save in the current folder starts the new season` |
| Site updater (updateAllTheThings) | An update press starts the detached engine run and it reaches a finished outcome with saved rows. | flows/engine-shadow-spawn-on-update.spec.ts | `hitting updateAllTheThings spawns the detached run and it reaches a terminal outcome` |
| League Control Panel | The commissioner changes the season phase and saves the Finals MVP. Both are saved and still there on a fresh page. | flows/league-control-panel.spec.ts | `submits Finals MVP and hides input on reload` |
| League Control Panel | The commissioner switches sim recap posting on and off, and the setting persists. | flows/lcp-sim-recap-posting.spec.ts | `commissioner turns sim recap posting on and off` |
| League Control Panel | The Update Tradition button saves new average wins and losses for each team with finished seasons. | flows/league-control-panel.spec.ts | `update_tradition button submits and shows success flash` |
| Depth chart entry | A GM changes a position and a fresh page shows the new value. | flows/depth-chart-entry-submission.spec.ts | `submit redirects back to module URL with a fresh form and persisted change` |
| Trading | A GM sends a player-for-player offer and it appears in the review list. | flows/trading-submission.spec.ts | `submit a player-for-player trade via the form` |
| Trading | A GM accepts an offer and it leaves the review list. | flows/trading-submission.spec.ts | `accept offer via UI` |
| Trading | A GM rejects an offer and it leaves the review list. | flows/trading-submission.spec.ts | `reject offer via UI` |
| Draft | The team on the clock picks a player. The pick, the new player and the used draft class row are saved. | flows/draft.spec.ts | `successful draft selection` |
| Free agency | A GM who had no offer saves one, and the saved row holds the amount they typed. | flows/free-agency-submission.spec.ts | `submit valid 1-year custom offer` |
| Free agency | The admin assigns free agents. The day is marked processed and one news story is added. | flows/free-agency-submission.spec.ts | `assign_free_agents reaches completed state` |
| Free agency | A second assign for the same day is refused and adds no second news story. | flows/free-agency-submission.spec.ts | `duplicate assign blocked - already processed, no second news story` |
| Waivers | A GM signs a player who had no team, and the player is saved on the GM's team. | flows/waivers-submission.spec.ts | `submit add: sign free agent` |
| Waivers | A GM waives a player and the player leaves the waive list. | flows/waivers-submission.spec.ts | `submit waive: drop player to waivers` |
| Rookie and contract extensions | A GM takes a rookie option on an eligible round-1 player. | flows/player-subpages.spec.ts | `POST to processrookieoption with eligible round-1 player succeeds` |
| Rookie and contract extensions | A GM offers a contract extension and sees the accepted or rejected result on the team page. | flows/contract-extension-submission.spec.ts | `valid offer redirects to Team contracts with extension result` |
| Sim results | The game boxscore shows the real score and the team totals. | smoke/game-boxscore.spec.ts | `route renders, header + no PHP errors` |
| Sim results | The boxscore totals row shows the real team points. | smoke/game-boxscore.spec.ts | `totals row (tfoot)` |
| Sim results | The next sim page lists opponent starters with team colors. | flows/next-sim.spec.ts | `opponent starters listed with team colors` |
| Sim results | A sim run loads a new game from a save and the results pages show it. | flows/engine-shadow-spawn-on-update.spec.ts | `the updater loads a new game from a save and the results pages show it` |
| Standings | The standings page shows the record columns for every team. | flows/standings.spec.ts | `standings tables have expected columns` |
| Standings | Clinch markers show only valid values. | flows/standings.spec.ts | `clinch indicators are valid` |
| Standings | The updater saves each team's record, win percentage and games behind, worked out from the played games. The load test before this one sets every saved record to 0-99 and runs the updater, so run the whole file. The page then lists the saved records, best first. | flows/engine-shadow-spawn-on-update.spec.ts | `standings show the records the updater saved, best record first` |
| Voting | A GM sends a full All-Star ballot and the vote is recorded. | flows/voting-submission.spec.ts | `submit valid ASG votes` |
| Voting | A GM sends a full end-of-year ballot and the vote is recorded. | flows/voting-submission.spec.ts | `submit valid EOY votes` |
| Signing in, signing up and password reset | A GM signs in with the right password. | flows/auth.spec.ts | `successful login redirects away from login page` |
| Signing in, signing up and password reset | A wrong password is refused. | flows/auth.spec.ts | `invalid credentials show error` |
| Signing in, signing up and password reset | A new user signs up and the account is saved. | flows/your-account.spec.ts | `valid registration creates an auth_users row and shows activation page` |
| Signing in, signing up and password reset | The link in the activation email turns an inactive account on. | flows/your-account.spec.ts | `confirm_email with valid token activates the account` |
| Signing in, signing up and password reset | A user sets a new password from a reset link and can sign in with it. | flows/password-reset.spec.ts | `do_reset_password with valid token sets the new password` |
| Signing in, signing up and password reset | The new password signs the user in. | flows/password-reset.spec.ts | `new password logs in successfully` |
| Team and player pages | The team page opens with its roster table. | flows/team.spec.ts | `default view loads with roster table` |
| Team and player pages | The contracts view of the team page shows salaries. | flows/team.spec.ts | `switching to contracts shows salary columns` |
| Team and player pages | A player link on the team page opens that player's page. | flows/player.spec.ts | `player links from team page resolve correctly` |
| Team and player pages | The player page shows season totals. | flows/player.spec.ts | `RS Totals view has at least one data row with stats` |
| Offseason files | The commissioner uploads a draft class and the players are imported. | flows/draft-class-upload.spec.ts | `importing a class queues each blank-college row on the review page` |
| Offseason files | The commissioner uploads free agent demands and they replace the old ones. | flows/import-demands-submission.spec.ts | `uploading a 2-row CSV truncates and reloads ibl_demands` |
| Offseason files | The JSB export saves an undrafted player as a free agent. | flows/jsb-offseason-export.spec.ts | `Run Offseason Export button: an undrafted player is saved as a free agent` |

## Known gaps

No gaps are known today. Add a new one here as a bullet.
