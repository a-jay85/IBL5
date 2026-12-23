---
description: Trading module naming convention — Trading* prefix vs Trade* prefix rule.
last_verified: 2026-12-23
---

# Trading Module Naming Convention

Within `Trading/`, the `Trading*` prefix is reserved for **module-level entry points** — the orchestration Service that composes repositories, the View that renders the user-facing pages, and any future TradingController. Domain objects (Repositories, Validators, Processors, Entity-like classes) use `Trade*` when they are scoped to a single trade or asset, or a concept-bearing prefix (e.g., `BuyoutLedger*`, `CashTransaction*`) when they cross trades.

## Current inventory

| Prefix | Files | Rationale |
|--------|-------|-----------|
| `Trading*` | `TradingService`, `TradingView`, `TradingController` | Module-level orchestration and rendering |
| `Trade*` | `TradeAssetRepository`, `TradeAutoRejectService`, `TradeCashRepository`, `TradeDiscordText`, `TradeExecutionRepository`, `TradeFormRepository`, `TradeItemType`, `TradeNoteRepository`, `TradeNoteView`, `TradeOffer`, `TradeOfferRepository`, `TradePlayerContract`, `TradeProcessor`, `TradeRosterPreviewApiHandler`, `TradeValidator` | Single-trade-scoped domain objects |
| Concept-bearing | `BuyoutLedgerRepository`, `CashTransactionHandler` | Cross-trade cash obligations and transaction handling |

## Enforcement

`TradingPrefixConventionRule` (PHPStan, advisory severity) flags new classes under `Trading\` that use the `Trading*` prefix unless they implement one of `TradingServiceInterface`, `TradingViewInterface`, or `TradingControllerInterface`. Interfaces under `Trading\Contracts\` are exempt.

## Auto-rejected offers

A pending offer is dead when one of its sending teams can no longer deliver a player or pick in it. A player is gone when they have left the league, have retired, are a free agent, are on another team, are on waivers or their contract is up. Contract years advance in the Playoffs, Draft and Free Agency phases, so the check uses the year the trade counts in. A pick is gone when it no longer exists or another team owns it. An offer is also dead when the team sending a player or pick is one the league does not have. An unknown receiving team does not make it dead, and neither does an unknown team on a cash row. `DeadTradeOfferFinder` is the only place that decides this.

Cash, cap space and roster size never cause an auto-reject.

The review page only reads. These events write: a waiver drop, an accepted trade, the post-sim step, an Accept press, a Reject press, the bot's decline and a Dismiss press.

Each team has its own row in `ibl_trade_notes`, so one team's Dismiss leaves the other team's note in place. Notes also show, with Dismiss, while trades are closed. The audit entry holds the offer's rows and its cash. A returning player does not bring the offer back.

Code that moves a player or pick in a new way should call `TradeAutoRejectService::sweep()` afterwards.
