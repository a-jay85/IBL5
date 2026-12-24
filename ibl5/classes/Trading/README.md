---
description: Trading module notes on the Trading* vs Trade* naming rule and on automatic offer declines.
last_verified: 2026-12-23
---

# Trading Module Naming Convention

Within `Trading/`, the `Trading*` prefix is reserved for **module-level entry points** — the orchestration Service that composes repositories, the View that renders the user-facing pages, and any future TradingController. Domain objects (Repositories, Validators, Processors, Entity-like classes) use `Trade*` when they are scoped to a single trade or asset, or a concept-bearing prefix (e.g., `BuyoutLedger*`, `CashTransaction*`) when they cross trades.

## Current inventory

| Prefix | Files | Rationale |
|--------|-------|-----------|
| `Trading*` | `TradingService`, `TradingView`, `TradingController` | Module-level orchestration and rendering |
| `Trade*` | `TradeAssetRepository`, `TradeCashRepository`, `TradeExecutionRepository`, `TradeFormRepository`, `TradeItemType`, `TradeOffer`, `TradeOfferRepository`, `TradeProcessor`, `TradeRosterPreviewApiHandler`, `TradeValidator` | Single-trade-scoped domain objects |
| Concept-bearing | `BuyoutLedgerRepository`, `CashTransactionHandler` | Cross-trade cash obligations and transaction handling |

## Enforcement

`TradingPrefixConventionRule` (PHPStan, advisory severity) flags new classes under `Trading\` that use the `Trading*` prefix unless they implement one of `TradingServiceInterface`, `TradingViewInterface`, or `TradingControllerInterface`. Interfaces under `Trading\Contracts\` are exempt.

## Automatic declines

`UnsendableTradeOfferSweeper` declines a pending offer when its sender can no longer send it. It then messages every team in the offer on Discord.

An offer is dead when any of these is true for a sending team:

- A player in the offer is no longer on that team.
- A player in the offer is on waivers. Accept refuses a waived player too.
- The record for a player in the offer no longer exists.
- A draft pick in the offer has a new owner, or no longer exists.
- The league has no team with the sender's name.

Cash never makes an offer dead, because the site keeps no cash balance. Completed offers are skipped.

`UnsendableTradeOfferFinder` follows the same ownership rule as `TradeProcessor`, which runs Accept. `UnsendableTradeOfferAgreementTest` fails when the two disagree.

The decline runs the same clean-up as Reject. If the player or pick comes back later, the offer stays gone.

The sweep runs in two places:

- `scripts/declineUnsendableTrades.php`, a cron worker that runs every five minutes.
- A step in Update All The Things, after the sim files are imported.
