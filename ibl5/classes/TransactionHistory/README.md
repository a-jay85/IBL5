---
description: Classes of the retired TransactionHistory module; the Search module's transactions preset now serves the league transaction log.
last_verified: 2026-12-02
---

# TransactionHistory

The TransactionHistory module is retired. `ibl5/modules/TransactionHistory/index.php` redirects to `modules.php?name=Search&preset=transactions`, which now serves the transaction stories. The classes below remain in the codebase, and a grep of `ibl5/classes` and `ibl5/modules` on 2026-12-02 found no caller outside this directory. `TransactionHistoryService` assembles the transaction feed from `TransactionHistoryRepository` and `TransactionHistoryView` renders the list. For a season-over-season view of which players changed teams, without the individual transactions, see [SeasonRosterChanges](../SeasonRosterChanges/README.md).

| Class | Role |
|---|---|
| `TransactionHistoryRepository` | Queries the league transaction log |
| `TransactionHistoryService` | Assembles transaction feed data |
| `TransactionHistoryView` | Renders the transaction history list |
