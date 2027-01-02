---
description: Trading module naming convention — Trading* prefix vs Trade* prefix rule.
last_verified: 2027-01-01
---

# Trading Module Naming Convention

Within `Trading/`, the `Trading*` prefix is reserved for **module-level entry points** — the orchestration Service that composes repositories, the View that renders the user-facing pages, and any future TradingController. Domain objects (Repositories, Validators, Processors, Entity-like classes) use `Trade*` when they are scoped to a single trade or asset, or a concept-bearing prefix (e.g., `BuyoutLedger*`, `CashTransaction*`) when they cross trades.

## Current inventory

| Prefix | Files | Rationale |
|--------|-------|-----------|
| `Trading*` | `TradingService`, `TradingView`, `TradingController` | Module-level orchestration and rendering |
| `Trade*` | `TradeAssetRepository`, `TradeAutoRejectService`, `TradeCashRepository`, `TradeDiscordText`, `TradeExecutionRepository`, `TradeFormRepository`, `TradeItemType`, `TradeNoteRepository`, `TradeNoteView`, `TradeOffer`, `TradeOfferCardView`, `TradeOfferRepository`, `TradeProcessor`, `TradeRosterPreviewApiHandler`, `TradeValidator` | Single-trade-scoped domain objects |
| Concept-bearing | `BuyoutLedgerRepository`, `CashTransactionHandler` | Cross-trade cash obligations and transaction handling |

## Enforcement

`TradingPrefixConventionRule` (PHPStan, advisory severity) flags new classes under `Trading\` that use the `Trading*` prefix unless they implement one of `TradingServiceInterface`, `TradingViewInterface`, or `TradingControllerInterface`. Interfaces under `Trading\Contracts\` are exempt.

## Auto-rejected offers

A pending offer is dead when one of its sending teams can no longer deliver a player or pick in it. A player is gone when they have left the league, have retired, are a free agent, are on another team or are on waivers. A pick is gone when it no longer exists or another team owns it. An offer is also dead when the team sending a player or pick is one the league does not have. An unknown receiving team does not make it dead, and neither does an unknown team on a cash row. `DeadTradeOfferFinder` is the only place that decides this.

Two more causes count only after an accept has failed and rolled back: cash with no saved amount, and an item type the site does not know. `findUnprocessable()` checks them with the offer's rows locked, so two requests at once call an offer off one time. The review page and the sweep never look for them.

Cap space and roster size never cause an auto-reject. Neither does a thrown fault, such as a deadlock or a lost connection. The offer stays open and the GM is told to try again.

The review page only reads. These events write: an accepted trade, an Accept press, a Reject press and a Dismiss press.

Each team has its own row in `ibl_trade_notes`, so one team's Dismiss leaves the other team's note in place. The `items` column holds the offer's item lines as JSON. Live offers and called-off offers share `TradeOfferCardView`. A note from before migration 251 has no items and shows its text only. The audit entry holds the offer's rows and its cash. Once a write has removed an offer, a returning player does not bring it back. Until then the review page only shows the offer as called off, and the offer is live again if the player returns.

The card of a called-off offer reads top to bottom. It shows the heading "Trade Offer #<id>", then "This trade is no longer valid:", one line for each reason, "The offer was:", the item lines and the Dismiss button. The Discord message begins with "Trade Offer #<id>" and then uses the same words. The reply to an Accept or Decline request says "This trade is no longer valid:" and then every reason, one per line.
