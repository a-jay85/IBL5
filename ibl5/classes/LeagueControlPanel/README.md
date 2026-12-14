---
description: Admin control panel for managing season phases, league toggles, and system-wide settings via the `modules/LeagueControlPanel/index.php` entry point.
last_verified: 2026-12-14
---

# LeagueControlPanel Module

Admin control panel for managing league settings, season phases, and system-wide toggles.

## Architecture

| Class | Role |
|-------|------|
| `LeagueControlPanelRepository` | All database operations via `BaseMysqliRepository`; `upsertAward()` delegates to `JsbParser\Repositories\AwaRepository`, the single `ibl_awards` upsert site |
| `LeagueControlPanelService` | Read-only panel data assembly for GET requests |
| `LeagueControlPanelProcessor` | POST mutation dispatch with input validation |
| `LeagueControlPanelView` | XSS-safe HTML rendering |
| `LeagueControlPanelAwardGenerationService` | Generates end-of-season awards |
| `ActivePlayersCsvExporter` | Exports active player roster as CSV |

## Entry Point

`ibl5/modules/LeagueControlPanel/index.php`: thin bootstrapper with admin auth guard and PRG pattern.

## Actions

| Action Key | Description |
|---|---|
| `set_season_phase` | Set current season phase (Preseason, HEAT, Regular Season, Playoffs, Draft, Free Agency) |
| `set_sim_length` | Set sim length in days (1-180) |
| `set_allow_trades` | Toggle trade window (Yes/No) |
| `set_allow_waivers` | Toggle waiver moves (Yes/No) |
| `set_show_draft_link` | Toggle draft link visibility and module (On/Off) |
| `toggle_fa_notifications` | Toggle free agency Discord notifications (On/Off) |
| `set_sim_recap_posting` | Toggle sim recap Discord posting (On/Off) |
| `activate_trivia` | Hide Player and Season Leaders modules for trivia |
| `deactivate_trivia` | Restore Player and Season Leaders modules |
| `delete_draft_placeholders` | Delete draft placeholder rows from `ibl_plr` |
| `delete_outdated_buyouts_cash` | Delete outdated buyout and cash consideration rows from `ibl_cash_considerations` |
| `reset_contract_extensions` | Reset all teams' extension flags |
| `reset_mles_lles` | Reset all teams' MLE and LLE flags |
| `reset_asg_voting` | Clear All-Star voting and re-enable |
| `reset_eoy_voting` | Clear End of Year voting and re-enable |
| `set_waivers_to_free_agents` | Move waived players to Free Agents, reset Bird years |
| `set_fa_factors_pfw` | Update Play For Winner demand factors from standings |
| `update_tradition` | Recompute each team's free agency tradition factors from the last 5 complete seasons |
| `generate_awards` | Generate season awards from end-of-year votes and `Leaders.htm` (Playoffs or Draft phase only) |
| `set_finals_mvp` | Set the IBL Finals MVP for the current season |

## Tests

158 unit tests in `ibl5/tests/LeagueControlPanel/`.
